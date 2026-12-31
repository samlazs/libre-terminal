/* Securities: lookup by ticker or company name, recent securities, watchlists and peer lists (saved in state). */
(function (T) {
  "use strict";
  var el = T.el;
  var found = {};          // query -> Promise<rows>
  var names = {};          // symbol -> name, from searches and boards (labels only)
  function st() { return T.privateState(); }
  function save() { if (T.saveState) T.saveState(); }

  // ---------- lookup ----------
  T.sec = {};
  var here = null;         // the list on this computer, ready to be searched
  /** Reads the list on this computer ahead of the first letter. */
  T.sec.ready = function () {
    return here = here || T.search.load().then(function (text) {
      if (!text) { here = null; return null; }
      return T.sec.index = T.search.index(null, T.search.companies(text));
    });
  };
  T.sec.index = null;      // the same once it has been read
  /** Securities anywhere in the world, from Yahoo Finance. Only for a reader who asked for it: the words leave this computer. */
  T.sec.search = function (q) {
    q = String(q || "").trim();
    if (!q) return Promise.resolve([]);
    if (T.starting && T.starting()) return new Promise(function (go) { setTimeout(go, 1500); }).then(function () { return T.sec.search(q); });      // the data service answers this one
    return worldwide(q);
  };
  function worldwide(q) {
    var k = q.toLowerCase();
    if (!found[k]) {
      found[k] = T.request("/x/search?query=" + encodeURIComponent(q), { timeout: 20000 })
        .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
        .then(function (j) {
          var rows = (j && j.results) || [], up = q.toUpperCase();
          rows.forEach(function (r) { if (r.name) names[r.symbol] = r.name; });
          // an exact ticker goes first
          return rows.filter(function (r) { return r.symbol === up; }).concat(rows.filter(function (r) { return r.symbol !== up; }));
        })
        .catch(function (e) { delete found[k]; throw e; });
    }
    return found[k];
  }
  /** FRED series matching an ID or words, for a box that takes a series ID. Rows are shaped as T.sec.search gives them. */
  T.sec.searchSeries = function (q) {
    var k = "series:" + String(q || "").trim().toLowerCase();
    if (!found[k]) {
      found[k] = T.requestJSON("/x/series_search?query=" + encodeURIComponent(k.slice(7)), { timeout: 20000 })
        .then(function (j) { return (j && j.results) || []; }).catch(function (e) { delete found[k]; throw e; });
    }
    return found[k];
  };
  // Cards whose "symbol" is not a security: a statistical series, or a code only that exchange knows. A company search on
  // such a box offered DGS2B.NX for the two-year yield, and Enter took it.
  var SERIES = /^(economy_|fred_|ecb_|imf_|oecd_|bls_|eia_|commodity_short_term_)/, CODES = /_deribit_obb$|^(deribit_|tmx_derivatives_futures_|tmx_fixedincome_|tmx_index_|cboe_index_|index_)/;
  /** What a dashboard's symbol box takes, from the cards it drives: "fred", "code" (typed as is) or "" (a security). */
  T.sec.boxKind = function (widgetIds) {
    if (!widgetIds.length || !widgetIds.every(function (w) { return SERIES.test(w) || CODES.test(w); })) return "";
    return widgetIds.some(function (w) { return /^(economy_)?fred_/.test(w); }) ? "fred" : "code";
  };
  T.sec.nameOf = function (sym) { return names[sym] || ""; };
  T.sec.learn = function (sym, name) { if (sym && name && name !== sym) names[sym] = name; };
  // Government yields the Compare chart can draw (the years of TENORS in terminal/composite/rates/sovereign.py).
  T.sec.YIELDS = {
    US: ["United States", "1 2 3 5 7 10 20 30"], DE: ["Germany", "1 2 3 4 5 6 7 8 9 10 12 15 20 25 29 30"],
    UK: ["United Kingdom", "1 2 3 4 5 7 9 10 15 20 25 29 30 40"], CA: ["Canada", "2 3 5 7 10 30"],
    JP: ["Japan", "1 2 3 4 5 6 7 8 9 10 15 20 25 30 40"], SE: ["Sweden", "2 5 7 10"],
    FR: ["France", "1 2 3 5 7 10 15 20 25 30"], NO: ["Norway", "2 3 5 7 10"], AU: ["Australia", "2 3 5 10"],
    ES: ["Spain", "1 2 3 5 10 15 30"], CH: ["Switzerland", "2 10"], CN: ["China", "1 2 3 5 7 10 30"],
    SG: ["Singapore", "2 5 10 15 20 30 50"], IT: ["Italy", "2 5 10 30"], NZ: ["New Zealand", "2 5 10"],
    BR: ["Brazil", "2 10"], NL: ["Netherlands", "2 10"], KR: ["South Korea", "5 10"]
  };
  /** "de10y" or "YIELD:DE10Y" -> { symbol, label, name }; null for anything else, and for a maturity no feed has. */
  T.sec.yieldOf = function (text) {
    var m = /^(?:YIELD:)?([A-Z]{2})(\d{1,2})Y$/.exec(String(text == null ? "" : text).trim().toUpperCase());
    var c = m && Object.prototype.hasOwnProperty.call(T.sec.YIELDS, m[1]) ? T.sec.YIELDS[m[1]] : null;
    if (!c || c[1].split(" ").indexOf(m[2]) < 0) return null;
    return { symbol: "YIELD:" + m[1] + m[2] + "Y", label: m[1] + m[2] + "Y", name: c[0] + " " + m[2] + "-year government yield" };
  };
  /** Where a symbol opens: "company" (a stock), "fund" (ETF, mutual fund) or "market" (index, FX, future, crypto, FRED series, yield). */
  T.sec.kind = function (sym, type) {
    if (type) return type === "equity" ? "company" : type === "etf" || type === "mutualfund" ? "fund" : "market";
    return /^\^|=X$|=F$|-(USD|EUR|USDT|BTC)$|^(FRED|YIELD):/i.test(String(sym)) ? "market" : "company";
  };
  T.sec.where = function (sym, type) { var k = T.sec.kind(sym, type); return k === "company" ? "Company" : k === "fund" ? "ETFs & Funds" : "Markets chart"; };
  T.sec.recent = function () { return (st().recent || []).slice(); };
  T.sec.remember = function (sym, name, type) {
    var list = st().recent || [], old = list.filter(function (r) { return r.s === sym; })[0] || {};
    list = list.filter(function (r) { return r.s !== sym; });
    list.unshift({ s: sym, n: name || old.n || names[sym] || "", t: type || old.t || "" });
    st().recent = list.slice(0, 12);
    save();
  };

  /** Rows of the securities opened last, for a box with nothing in it. */
  T.sec.recentRows = function () {
    return T.sec.recent().map(function (r) {
      return { key: "sym:" + r.s, kind: "Recent", label: r.s, name: r.n || "", where: "→ " + T.sec.where(r.s, r.t), open: { symbol: r.s, type: r.t, name: r.n || "" } };
    });
  };
  /**
   * The list under a box that takes a security. opts: onPick({symbol, name, type}), onList(list) (several tickers at once), onCancel() (Escape),
   * recents, yields (DE10Y is a government yield), width.
   * ids: true (a box of IDs, not of securities): an ID typed in full stands first and Enter takes it as typed; `search`(words)
   * finds others when the reader asks for it, at `from`. Typing alone is answered on this computer and sends nothing.
   */
  T.sec.suggest = function (input, opts) {
    var from = opts.from || "Yahoo Finance";
    function typed(q) {
      var ids = q.toUpperCase().replace(/\s*,\s*/g, ",").replace(/,$/, "");
      return !q || opts.search && /\s/.test(ids) ? null : { key: "sym:" + ids, guess: true, kind: "ID", label: ids.replace(/\s+/g, ""), name: "as typed", where: "", open: { symbol: ids.replace(/\s+/g, "") } };
    }
    function find(text) {
      var q = String(text).replace(/\s+/g, " ").trim(), row;
      if (opts.ids) {
        row = typed(q);
        var ask = opts.search && q.length > 1 && q.indexOf(",") < 0 ? { key: "ask:wide", kind: from, label: "Search " + from + " for “" + q + "”", name: "", where: "sends these words to " + from, open: { wide: q, from: from } } : null;
        return { rows: row ? [row] : [], first: row ? row.key : ask ? ask.key : null, hint: "", ask: ask };
      }
      if (!q) return { rows: opts.recents ? T.sec.recentRows() : [], first: null, hint: "", ask: null };
      if (!T.sec.index) return { rows: [], first: null, hint: "Reading the company list…", ask: null };
      return T.search.securities(T.sec.index, text, { yields: opts.yields, list: !!opts.onList, recent: T.sec.recent().map(function (r) { return r.s; }), offer: !T.DEMO });
    }
    var M = T.picker(input, {
      find: find, name: opts.ids ? "IDs" : "Securities", width: opts.width, leave: opts.onCancel, focus: !!opts.recents,
      wide: function (q) { return (opts.search || T.sec.search)(q); },
      line: function (m) { return T.pickFoot(m, "takes"); },
      run: function (r) {
        var o = r.open;
        if (o.list) return opts.onList(o.list);
        opts.onPick(o.yield ? { symbol: T.sec.yieldOf(o.yield).symbol, name: r.name } : { symbol: o.symbol, name: o.name || "", type: o.type || "" });
      }
    });
    input.addEventListener("focus", function () { if (!opts.ids && !T.sec.index) T.sec.ready().then(function () { M.refresh(); }); });
    return { close: M.end };
  };
  /** The security a text names by itself: a ticker in full, or in capitals. Null for words, which name nothing for sure. */
  T.sec.named = function (text) {
    text = String(text || "").trim();
    var y = T.sec.yieldOf(text), k = y ? { sym: y.symbol } : T.sec.index && T.search.symbol(T.sec.index.companies, text);
    return k ? k.sym : /^[A-Z0-9^][A-Z0-9.:^=-]{0,14}$/.test(text) ? text : null;
  };

  // ---------- watchlists and peer lists ----------
  // Starter list for a fresh install (same symbols as STARTER_WATCHLIST in terminal/composite/markets/boards.py).
  var DEFAULT_LISTS = [{ id: "main", name: "My watchlist", symbols: ["AAPL", "MSFT", "NVDA", "ASML", "7203.T", "SHEL.L", "RHM.DE", "^GSPC", "EURUSD=X", "GC=F", "BTC-USD"] }];
  T.lists = {};
  T.lists.all = function () { var w = st().watchlists; return w && w.length ? w : DEFAULT_LISTS; };
  function own() {           // the first edit turns the starter list into the user's own saved list
    if (!st().watchlists || !st().watchlists.length) st().watchlists = JSON.parse(JSON.stringify(DEFAULT_LISTS));
    return st().watchlists;
  }
  T.lists.get = function (id) { var all = T.lists.all(); return all.filter(function (l) { return l.id === id; })[0] || all[0]; };
  T.lists.options = function () { return T.lists.all().map(function (l) { return { label: l.name + " (" + l.symbols.length + ")", value: l.id }; }); };
  // Which list a card shows is remembered per card without turning the tab into a private copy (like library picks).
  function selKey(item) { return (T.S.cur ? T.S.cur.id : "") + ":" + item.uid; }
  T.research = {
    shortlist: function (symbol, target) {
      var id = target || st().watchlist || T.research.active().id;
      if (!T.lists.all().some(function (l) { return l.id === id; })) return T.toast(T.stateWords.stale);
      var list = own().find(function (l) { return l.id === id; });
      if (list.symbols.indexOf(symbol) >= 0) return T.toast(symbol + " · " + list.name);
      list.symbols.push(symbol); save(); T.lists.changed();
      T.whenSaved(symbol + " · " + list.name);
    },
    active: function () { return T.lists.get(st().watchlist); },
    activate: function (id) {
      if (!T.lists.all().some(function (l) { return l.id === id; })) return;
      st().watchlist = id; save(); T.lists.changed();
    }
  };
  T.lists.pin = function (item) {
    var picks = st().wlsel || {}, key = selKey(item);
    var id = Object.prototype.hasOwnProperty.call(picks, key) ? picks[key] : (item.params || {}).list;
    return T.lists.all().find(function (l) { return l.id === id; });
  };
  T.lists.current = function (item) { return T.lists.pin(item) || T.research.active(); };
  T.lists.select = function (item, id) { st().wlsel = st().wlsel || {}; st().wlsel[selKey(item)] = id || ""; save(); };
  /** Only the local list-view POST sees the symbols. Never inject a list into reusable card parameters. */
  T.lists.request = function (def, item, params) {
    if (def.symbolList === "watchlist") {
      return { url: "/api/list-view/watchlist", body: { symbols: T.lists.current(item).symbols.join(",") } };
    }
    if (def.symbolList !== "peers") return null;
    var sym = String(params.symbol || "").toUpperCase(), peers = (st().peers || {})[sym];
    if (!peers || !peers.length) return null;
    var risk = def.widgetId === "x_peer_risk", body = { symbol: sym, peers: peers.join(",") };
    if (risk && params.range) body.range = String(params.range);
    if (risk && params.benchmark) body.benchmark = String(params.benchmark);
    return { url: "/api/list-view/" + (risk ? "risk_stats" : "comps"), body: body };
  };
  T.lists.changed = function () {};      // set by the app: refresh the cards that show lists

  /** Shared editor body: an add box with name search, and the list with remove / move buttons. */
  function listEditor(get, set, hint) {
    var input = el("input", { type: "text", placeholder: "Add: type a ticker or a company name, Enter (several: AAPL, MSFT, 7203.T)", spellcheck: "false", autocomplete: "off", class: "le-add", "aria-label": "Add symbols" });
    var rows = el("div", { class: "le-rows" });
    function add(list) {
      if (input.disabled || !input.isConnected) return;
      var cur = get().slice(), n = 0;
      list.forEach(function (s) { if (s && cur.indexOf(s) < 0) { cur.push(s); n++; } });
      if (n) set(cur);
      input.value = "";
      paint();
      input.focus();
    }
    var suggestions = T.sec.suggest(input, {
      width: 520,
      onPick: function (r) { T.sec.learn(r.symbol, r.name); add([r.symbol]); },
      onList: several
    });
    /** A pasted list: added at once when every ticker is known, else looked through first. */
    function several(list) {
      list.symbols.forEach(function (s, i) { T.sec.learn(s, list.names[i]); });
      if (!list.unknown.length && !list.over) return add(list.symbols);
      T.lists.review(list, add);
    }
    input.addEventListener("paste", function (e) {       // the box would run the lines of a pasted column together
      var text = e.clipboardData && e.clipboardData.getData("text"), list = text && /[\t\r\n]/.test(text.trim()) && T.sec.index && T.search.list(T.sec.index.companies, text);
      if (list) { e.preventDefault(); suggestions.close(); several(list); }
    });
    function move(i, d) { var cur = get().slice(), j = i + d; if (j < 0 || j >= cur.length) return; var t = cur[i]; cur[i] = cur[j]; cur[j] = t; set(cur); paint(); }
    // moving or removing keeps the place: the same button of the same symbol, else its nearest neighbour, else the add box
    var acts = ["up", "down", "remove"];
    function paint() {
      var at = document.activeElement, row = at && rows.contains(at) && at.closest(".le-row"), top = rows.scrollTop;
      var was = row && { sym: row.dataset.symbol, i: [].indexOf.call(rows.children, row), act: at.dataset.act };
      drawRows();
      rows.scrollTop = top;
      if (!was) return;
      var left = rows.querySelectorAll(".le-row"), same = [].filter.call(left, function (r) { return r.dataset.symbol === was.sym; })[0] || left[Math.min(was.i, left.length - 1)];
      var to = same && same.querySelector('[data-act="' + was.act + '"]');
      if (to) { to.focus({ preventScroll: true }); same.scrollIntoView({ block: "nearest" }); } else input.focus();
    }
    function drawRows() {
      rows.textContent = "";
      var cur = get();
      if (!cur.length) rows.appendChild(el("div", { class: "muted", style: { padding: "14px 4px" } }, hint || "Empty. Add symbols above."));
      cur.forEach(function (s, i) {
        var act = function (n, says, glyph, fn) { return el("button", { class: "icon-btn", type: "button", "data-act": acts[n], title: says, "aria-label": says, icon: glyph, onclick: fn }); };
        rows.appendChild(el("div", { class: "le-row", "data-symbol": s }, [
          el("span", { class: "mono le-sym" }, s), el("span", { class: "le-nm" }, T.sec.nameOf(s)),
          act(0, "Move " + s + " up", "arrow-up", function () { move(i, -1); }),
          act(1, "Move " + s + " down", "arrow-down", function () { move(i, 1); }),
          act(2, "Remove " + s, "close", function () { set(get().filter(function (x) { return x !== s; })); paint(); })
        ]));
      });
    }
    paint();
    function again() { if (rows.isConnected) paint(); else document.removeEventListener("saved-work", again); }
    document.addEventListener("saved-work", again);          // another window changed the list while this one is open
    return { input: input, rows: rows, paint: paint, pause: function (on) {
      suggestions.close(); input.disabled = rows.inert = on;
    } };
  }
  function dialog(title, parts, foot, onClose) {
    var box = el("div", { class: "modal le", style: { width: "min(560px, 94vw)" } }, [T.modalTitle(title, function () { m.close(); }), el("div", { class: "modal-head" }, parts.head), parts.body, el("div", { class: "le-foot" }, foot)]);
    var m = T.modal(box, onClose);
    return m;
  }
  function ask(label, value, ok) {
    if (T.ask) return T.ask(label, value, ok);
    var v = window.prompt(label, value || "");
    return Promise.resolve(v == null ? null : v.trim() || null);
  }
  function confirmBox(text, ok) { return T.confirm ? T.confirm(text, ok) : Promise.resolve(window.confirm(text)); }

  // Compare instants only with an explicit offset. Keep ambiguous dates across the
  // UTC / New York boundary visible instead of silently dropping a late filing.
  T.research.filingStatus = function (row, symbol, checkpoint) {
    if (!checkpoint) return "First review";
    if (checkpoint.reviewed_symbols.indexOf(symbol) < 0) return "Added since review";
    var stamp = String(row.accepted_date || "").replace(" ", "T"), since = Date.parse(checkpoint.reviewed_at_utc);
    if (/T.*(Z|[+-]\d\d:?\d\d)$/.test(stamp) && Number.isFinite(Date.parse(stamp))) {
      return Date.parse(stamp) >= since ? "Since review" : "";
    }
    var day = (stamp || row.filing_date).slice(0, 10);
    return day >= new Date(since - 5 * 3600000).toISOString().slice(0, 10) ? "Check date · time uncertain" : "";
  };
  T.research.exhibit = function (row) {
    var btn = el("button", { class: "btn", onclick: async function () {
      btn.disabled = true;
      try {
        var res = await T.requestJSON("/api/list-view/exhibit", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ url: row.primary_url }) });
        if (!res.url || !/^https:\/\/www\.sec\.gov\/Archives\/edgar\/data\//.test(res.url)) {
          btn.textContent = "No verified EX-99.1 / EX-99"; return;
        }
        btn.replaceWith(el("a", { href: res.url, target: "_blank", rel: "noopener noreferrer" }, res.type + " ↗"));
      } catch (e) { btn.textContent = "Retry exhibit 99"; }
      finally { btn.disabled = false; }
    } }, row.exhibit);
    return btn;
  };
  T.research.review = async function (item) {
    function current() { return item ? T.lists.current(item) : T.research.active(); }
    var list = current(), id = list.id, symbols = list.symbols.slice(), state = st();
    var checked = new Set(), previous = (state.checkpoints || {})[id], started = new Date().toISOString();
    var controller = new AbortController(), next = 0, done = 0, issues = [], skipped = [], rows = [];
    var sinceDay = previous && typeof previous.reviewed_at_utc === "string" ? previous.reviewed_at_utc.slice(0, 10) : null;
    var status = el("span", { class: "muted small", role: "status" }, "Reading SEC filings…");
    var body = el("div", { class: "le-rows" });
    var mark = el("button", { class: "btn primary", type: "button", disabled: true, onclick: function () {
      // Check again after the user has read the results. An old tab, a concurrent
      // review or a changed list must never mark a different set of tickers read.
      if (mark.disabled || controller.signal.aborted || !unchanged()) {
        mark.disabled = true; status.textContent = "List or saved state changed. Reopen the review."; return;
      }
      state.checkpoints = state.checkpoints || {};
      state.checkpoints[id] = { reviewed_at_utc: started, reviewed_symbols: symbols.filter(function (s) { return checked.has(s); }) };
      save(); modal.close();
    } }, "Mark reviewed");
    var modal = dialog("SEC 8-K review · " + list.name, {
      head: [el("div", { class: "muted small" }, previous ? "Last reviewed " + previous.reviewed_at_utc : "No previous review")],
      body: body
    }, [status, mark, el("button", { class: "btn", type: "button", onclick: function () { modal.close(); } }, "Close")],
    function () { controller.abort(); });
    function unchanged() {
      return !T.S.stateBroken && state === st() && current().id === id &&
        JSON.stringify(current().symbols) === JSON.stringify(symbols) && (state.checkpoints || {})[id] === previous &&
        (!previous || started > previous.reviewed_at_utc);
    }
    async function read() {
      while (!controller.signal.aborted && next < symbols.length) {
        var symbol = symbols[next++];
        if (T.marketOf && T.marketOf(symbol) !== "us") {
          skipped.push(symbol + " · non-U.S. listing (SEC 8-K not applicable)");
          status.textContent = ++done + "/" + symbols.length + " issuers read";
          continue;
        }
        try {
          var payload = { symbol: symbol };
          if (sinceDay && previous && previous.reviewed_symbols.indexOf(symbol) >= 0) payload.since = sinceDay;
          var data = await T.requestJSON("/api/list-view/filings", { method: "POST", signal: controller.signal,
            headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
          if (!data || data.symbol !== symbol.trim().toUpperCase() || !Array.isArray(data.results) ||
              (!data.results.length && !payload.since)) throw Error();
          if (data.complete !== true || data.truncated || data.capped || data.error || data.total !== data.results.length) {
            issues.push(symbol + " · incomplete or capped");
          }
          checked.add(symbol);
          data.results.forEach(function (row) {
            if (!row || !row.filing_date || !row.event) throw Error();
            var label = T.research.filingStatus(row, symbol, previous);
            if (label) rows.push({ symbol: symbol, row: row, label: label });
          });
        } catch (e) {
          if (e && e.status === 404) skipped.push(symbol + " · not SEC 8-K covered");
          else issues.push(symbol + " · unavailable");
        }
        status.textContent = ++done + "/" + symbols.length + " issuers read";
      }
    }
    await Promise.all([read(), read()]);
    if (controller.signal.aborted) return;
    issues.concat(skipped).forEach(function (msg) { body.appendChild(el("div", { class: "le-row muted small" }, msg)); });
    rows.sort(function (a, b) { return b.row.filing_date.localeCompare(a.row.filing_date); });
    rows.forEach(function (entry) {
      var r = entry.row, url = T.safeUrl(r.document_url);
      var line = el("div", { class: "le-row" }, [el("b", null, entry.symbol),
        el("div", null, [el("div", null, r.event), el("div", { class: "muted small" },
          entry.label + " · " + (r.accepted_date ? "Accepted " + r.accepted_date : "Filed " + r.filing_date))])]);
      if (url && /^https:\/\/(?:www\.)?sec\.gov\//i.test(url)) {
        line.appendChild(el("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, r.form || "8-K"));
      }
      if (r.exhibit) line.appendChild(T.research.exhibit(r));
      body.appendChild(line);
    });
    mark.disabled = !symbols.length || skipped.length === symbols.length || !!issues.length || !unchanged();
    status.textContent = (!symbols.length || skipped.length === symbols.length) ? "Add U.S. SEC tickers to this list first." : issues.length ?
      "Incomplete SEC coverage. Review unchanged." : mark.disabled ? "List or saved state changed. Review unchanged." :
      "Checked " + checked.size + " of " + symbols.length + " · " + rows.length + " filings";
  };

  /** Watchlist editor: pick, create, rename, delete lists; add and remove symbols. onDone(listId) when closed. */
  T.lists.editWatchlist = function (listId, onDone) {
    var cur = listId || T.research.active().id, m, dirty = false, owner = st(), drafts = new Map();
    function valid() {
      if (owner === st() && T.lists.all().some(function (l) { return l.id === cur; })) return true;
      T.toast(T.stateWords.stale); return false;
    }
    if (!valid()) return;
    var pickBox = el("div", { class: "le-bar" });
    function list() { return T.lists.all().find(function (l) { return l.id === cur; }) || { symbols: [] }; }
    function commit() { save(); dirty = true; }
    var ed = listEditor(function () { return list().symbols; }, function (syms) {
      if (!ed.input.disabled && valid()) { own(); list().symbols = syms; commit(); paintBar(); }
    });
    function select(id) {
      drafts.set(cur, ed.input.value); cur = id; ed.pause(false); ed.input.value = drafts.get(id) || "";
      paintBar(); ed.paint(); ed.input.focus();
    }
    function paintBar() { T.keepFocus(pickBox, drawBar); }
    function drawBar() {
      pickBox.textContent = "";
      var dd = T.dropdown({ value: cur, options: T.lists.options(), width: 300, onChange: function (v) { if (v && valid()) select(v); } });
      dd.classList.add("le-dd");
      pickBox.appendChild(el("label", { class: "muted small" }, "List"));
      pickBox.appendChild(dd);
      if (cur === T.research.active().id) pickBox.appendChild(el("span", { class: "muted small" }, "Active"));
      else pickBox.appendChild(el("button", { class: "btn", type: "button", onclick: function () {
        T.research.activate(cur); paintBar();
      } }, "Make active"));
      // a new list is named in place, in this window (no second dialog on top of it)
      pickBox.appendChild(el("button", { class: "btn", type: "button", onclick: function () {
        if (!valid()) return;
        ed.pause(true); pickBox.textContent = "";
        var nameIn = el("input", { type: "text", class: "le-new", "data-own-esc": "1", value: "Watchlist " + (T.lists.all().length + 1), "aria-label": "Name of the new watchlist" });
        function cancel() { if (!nameIn.disabled) { ed.pause(false); paintBar(); ed.input.focus(); } }
        async function create() {
          if (nameIn.disabled || !valid()) return;
          var n = nameIn.value.trim();
          if (!n) return nameIn.focus();
          nameIn.disabled = true; // lt-allow: prevent duplicate Enter until the save receipt replaces or closes this form
          var id = "l" + T.newStateId();
          own().push({ id: id, name: n, symbols: [] });
          commit();
          var saved = await T.writer.settled();
          if (saved && valid() && m.el.isConnected) select(id);
          else if (m.el.isConnected) { m.close(); T.toast(T.stateWords.finish); }
        }
        nameIn.addEventListener("keydown", function (e) {
          if (e.key === "Enter") { e.preventDefault(); create(); }
          else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); cancel(); }      // cancels the name, not the window
        });
        pickBox.appendChild(el("label", { class: "muted small" }, "New list"));
        pickBox.appendChild(nameIn);
        pickBox.appendChild(el("button", { class: "btn primary", type: "button", onclick: create }, "Create"));
        pickBox.appendChild(el("button", { class: "btn", type: "button", onclick: cancel }, "Cancel"));
        nameIn.focus(); nameIn.select();
      } }, "New list"));
      pickBox.appendChild(el("button", { class: "btn", type: "button", onclick: function () {
        ask("Rename watchlist", list().name, "Rename").then(function (n) {
          if (!n || !valid()) return;
          own(); list().name = n; commit(); paintBar();
        });
      } }, "Rename"));
      if (T.lists.all().length > 1) pickBox.appendChild(el("button", { class: "btn danger", type: "button", onclick: function () {
        confirmBox('Delete the watchlist "' + list().name + '" and its ' + list().symbols.length + " symbols?").then(function (ok) {
          if (ok && valid()) { going = cur; T.deleteOwned(cur, true).then(function (done) {
            going = null;
            if (!done) return;
            dirty = true;
            if (m.el.isConnected) { cur = T.research.active().id; ed.pause(false); ed.input.value = drafts.get(cur) || ""; paintBar(); ed.paint(); }
          }); }
        });
      } }, "Delete"));
    }
    var going = null;                                        // the list being deleted in this window
    /** Another window renamed, added or deleted a list. A name being typed for a new list stays as it is. */
    function again() {
      if (T.lists.all().some(function (l) { return l.id === cur; })) { if (!ed.input.disabled) paintBar(); return; }
      if (going !== cur) T.toast(T.stateWords.away);                       // not for the list deleted right here
      cur = T.research.active().id; if (!ed.input.disabled) { paintBar(); ed.paint(); }
    }
    document.addEventListener("saved-work", again);
    paintBar();
    m = dialog("Watchlists", { head: [pickBox, ed.input], body: ed.rows },
      [el("span", { class: "muted small" }, "Click a name to chart it, a ticker to open it."), el("button", { class: "btn primary", type: "button", onclick: async function () {
        if (!ed.input.disabled && await T.writer.settled()) m.close();
      } }, "Done")],
      function () { document.removeEventListener("saved-work", again); ed.pause(true); if (dirty) T.lists.changed(); if (onDone && owner === st() && valid()) onDone(cur); });
    ed.input.focus();
  };

  /**
   * A pasted list (T.search.list) before it is added: every ticker with its name, ticked; one this computer does not know is there without a tick.
   * into(symbols): where they go; without it the reader chooses one of their lists.
   */
  T.lists.review = function (list, into) {
    var target = T.research.active().id, m, owner = st(), body = el("div", { class: "le-rows" }), head = el("div", { class: "le-bar" });
    var rows = list.symbols.map(function (s, i) { return { sym: s, name: list.names[i], on: i < list.symbols.length - list.over }; });
    var odd = list.unknown.filter(function (w) { return /^[A-Za-z0-9.^=-]{1,12}$/.test(w); });
    rows = rows.concat(odd.map(function (w) { return { sym: w.toUpperCase(), name: "Not in the list on this computer", on: false }; }));
    var rest = list.unknown.filter(function (w) { return odd.indexOf(w) < 0; });
    var go = el("button", { class: "btn primary", type: "button", onclick: function () {
      var add = rows.filter(ticked).map(function (r) { return r.sym; });
      if (into) { m.close(); return into(add); }
      if (owner !== st() || target && !T.lists.all().some(function (l) { return l.id === target; })) return T.toast(T.stateWords.stale);
      var all = own(), to = all.filter(function (l) { return l.id === target; })[0];
      if (!to) all.push(to = { id: "l" + T.newStateId(), name: "Watchlist " + (all.length + 1), symbols: [] });
      rows.forEach(function (r) { if (r.on) T.sec.learn(r.sym, r.on && r.name); });
      to.symbols = to.symbols.concat(add); save(); T.lists.changed(); m.close();
      T.whenSaved(add.length + " added to “" + to.name + "”");
    } });
    function has(r) { var to = !into && T.lists.all().filter(function (l) { return l.id === target; })[0]; return !!to && to.symbols.indexOf(r.sym) >= 0; }
    function ticked(r) { return r.on && !has(r); }
    function name() { var to = T.lists.all().filter(function (l) { return l.id === target; })[0]; return to ? "“" + to.name + "”" : "a new list"; }
    function count() { var n = rows.filter(ticked).length; go.disabled = !n; go.textContent = n ? "Add " + n + (into ? "" : " to " + name()) : "Nothing to add"; }
    function paint() {
      body.textContent = "";
      rows.forEach(function (r) {
        var box = el("input", { type: "checkbox", disabled: has(r), onchange: function () { r.on = box.checked; count(); } });
        box.checked = r.on || has(r);
        body.appendChild(el("label", { class: "le-row", "data-symbol": r.sym }, [box, el("span", { class: "le-sym" }, r.sym), el("span", { class: "le-nm" }, has(r) ? "Already in the list" : r.name)]));
      });
      count();
    }
    if (!into) {
      var dd = T.dropdown({ value: target, options: T.lists.options().concat([{ label: "A new list", value: "" }]), width: 300, onChange: function (v) { target = v || ""; paint(); } });
      dd.classList.add("le-dd"); dd.setAttribute("aria-label", "List");
      head.append(el("label", { class: "muted small" }, "Add to"), dd);
    }
    var notes = [list.repeated ? list.repeated + " repeated, taken once" : "", list.over ? "More than 80: the rest has no tick" : "", list.columns > 1 ? "Read from column " + (list.column + 1) + " of " + list.columns + ", the others were not kept" : "", rest.length ? "Left out: " + rest.slice(0, 6).join(", ") + (rest.length > 6 ? " and " + (rest.length - 6) + " more" : "") : ""].filter(Boolean).join(". ");
    paint();
    m = dialog(list.symbols.length + (list.symbols.length === 1 ? " ticker" : " tickers"), { head: [into ? null : head, notes ? el("div", { class: "muted small" }, notes + ".") : null].filter(Boolean), body: body },
      [el("span", { class: "muted small" }, "Read on this computer. Nothing was looked up."), go]);
    go.focus();
  };

  /** Peer-list editor for one company. auto: the peers found automatically (shown until the user changes them). */
  T.lists.editPeers = function (sym, auto, onDone) {
    sym = String(sym || "").toUpperCase();
    var PEERS_MAX = 25, owner = st(), m, dirty = false;
    function mine() { var l = (st().peers || {})[sym]; return l && l.length ? l : null; }          // an empty list of an older version means automatic
    var note = el("div", { class: "muted small" });
    function paintNote() { note.textContent = mine() ? "Your own peer list for " + sym + "." : "Found automatically: same industry, similar size, stocks investors also watch. Any change makes it your list for " + sym + "."; }
    var ed = listEditor(function () { return mine() || auto || []; }, function (syms) {
      if (st() !== owner) return T.toast(T.stateWords.stale);
      syms = syms.filter(function (s) { return s !== sym; });
      if (!syms.length) {
        T.confirm("Use automatic peers?", "Use automatic").then(function (yes) {
          if (yes && st() === owner && st().peers) { delete st().peers[sym]; save(); dirty = true; paintNote(); ed.paint(); }
        });
        return;
      }
      if (syms.length > PEERS_MAX) { T.toast("A comparison takes up to " + PEERS_MAX + " companies: " + syms.slice(PEERS_MAX).join(", ") + " left out."); syms = syms.slice(0, PEERS_MAX); }
      st().peers = st().peers || {};
      st().peers[sym] = syms;
      save(); dirty = true; paintNote();
    }, "No peers. Add some above.");
    paintNote();
    m = dialog("Peers of " + sym, { head: [note, ed.input], body: ed.rows },
      [el("button", { class: "btn", type: "button", onclick: function () { if (st() !== owner) return T.toast(T.stateWords.stale); if (st().peers) delete st().peers[sym]; save(); dirty = true; paintNote(); ed.paint(); } }, "Reset to automatic"),
       el("button", { class: "btn primary", type: "button", onclick: function () { m.close(); } }, "Done")],
      function () { if (dirty) T.lists.changed(); if (onDone) onDone(); });
    ed.input.focus();
  };
})(window.T);
