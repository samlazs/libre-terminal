/* Terminal UI: sections, dashboards, tabs, parameter groups, widget library, persistence. */
(function (T) {
  "use strict";
  var el = T.el, $ = function (id) { return document.getElementById(id); };
  var HOME = "d:markets";
  var STATUS = ["d:explorers", "data-status"];          // where "what is down / which keys are missing" lives
  // The product name is set in one place, PRODUCT_NAME in terminal/server.py, and arrives with /api/config.
  T.product = "Libre Terminal";
  T.version = "";
  function paintProduct() {
    if (!S.cur) document.title = T.product;
    $("brand-name").textContent = T.product;
    if (T.version) $("brand-name").title = "v" + T.version;
  }

  var S = {
    backends: [], byId: {}, widgets: {},
    sections: [], generated: [], sourceApps: [], concepts: {}, conceptIx: null,
    state: { v: 4, dashboards: {}, last: null, ui: { collapsed: {} } },
    cur: null, tabId: null, cards: [], grid: null, lib: null, epIndex: null, areaOf: null, placeOf: null
  };
  T.S = S;

  // ---------- small dialogs ----------
  function dialog(title, body, okLabel, danger, getValue) {
    return new Promise(function (resolve) {
      var done = false, m;
      function finish(v) { if (done) return; done = true; m.close(); resolve(v); }
      var box = el("div", { class: "modal", style: { width: "min(420px, 92vw)" } }, [
        el("div", { class: "modal-head" }, [typeof title === "string" ? el("b", null, title) : title, body]),
        el("div", { class: "modal-acts" }, [
          el("button", { class: "btn", type: "button", onclick: function () { finish(null); } }, "Cancel"),
          el("button", { class: "btn " + (danger ? "danger" : "primary"), type: "button", onclick: function () { finish(getValue()); } }, okLabel)
        ])
      ]);
      m = T.modal(box, function () { if (!done) { done = true; resolve(null); } }, typeof title === "string" ? title : "");
      if (body && body.tagName === "INPUT") {
        if (typeof title === "string" && !body.hasAttribute("aria-label")) body.setAttribute("aria-label", title);
        body.addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); finish(getValue()); } });
        body.focus(); body.select();
      }
    });
  }
  function ask(title, value, okLabel) {
    var input = el("input", { type: "text", value: value || "", class: "ask" });
    return dialog(title, input, okLabel || "OK", false, function () { return input.value.trim() || null; });
  }
  function confirmBox(text, okLabel) {
    return dialog(el("span", null, text), null, okLabel || "Delete", true, function () { return true; }).then(function (v) { return !!v; });
  }
  T.ask = ask; T.confirm = confirmBox;

  // The writer asks for the current window's picks after both factories have returned.
  var layouts = T.savedLayouts({
    S, groupValue: function (id, group) { return desk.groupValue(id, group); },
    lastSeen: function () { return lastSeen(); }
  });
  var { cloneVal, markLegacy, mergeDashboard, diffDashboard, hasOwn, userTab,
    applyPrefs, setPref, UID_PREFS, cardSig, migrateSaved, plainObj } = layouts;
  var { rememberGroup, forgetGroup, lastSeen, touch, desk, remember,
    writer, importLayouts, restore, RESERVED, heldAtStart, stateUnusable,
    sets, scopeLastKey } = T.layoutWorkspace({
    S, paintStatus, notice, $, el, findDashboard,
    curTab, openDashboard, openTab, openDefault, paintTitle, paintTabs,
    paintGroups, paintSidebar, paintFold, paintEmpty, checkAll, showItem,
    routeItem, replaceCard, currentFrame, dialog, loadBackend, again: function () { routes.again(); }, forgetPicks: function () { routes.forget(); }
  }, layouts);
  T.addressHistory = function () { return !S.stateBroken && !!(S.state.ui && S.state.ui.addr === true); };
  T.setAddressHistory = function (on) {
    if (typeof on !== "boolean" || S.stateBroken || S.state.ui.addr === on) return;
    S.state.ui.addr = on;
    T.saveState();
    routes.mark();
  };
  /** Chart PNG exports carry a small "Libre Terminal" footer unless turned off: a look preference (state.ui), never a layout edit. */
  T.pngAttribution = function () { return !(S.state.ui && S.state.ui.pngAttribution === false); };
  T.setPngAttribution = function (on) { S.state.ui = S.state.ui || {}; S.state.ui.pngAttribution = !!on; if (T.saveState) T.saveState(); };

  // ---------- backends ----------
  function fetchT(url, ms) { return T.request(url, { timeout: ms }); }
  /** A dashboard shipped by an OpenBB extension (grouped by data provider). */
  function normalizeApp(app, bid) {
    var groups = (app.groups || []).filter(function (g) { return g && g.paramName; }).map(function (g) {
      return { name: g.name, paramName: g.paramName, value: g.defaultValue == null ? null : g.defaultValue, widgetIds: g.widgetIds || null };
    });
    var tabs = Object.keys(app.tabs || {}).map(function (k) {
      var t = app.tabs[k];
      return {
        id: t.id || k, name: t.name || t.id || k,
        items: (t.layout || []).map(function (it, i) {
          var gs = Array.isArray(it.groups) ? it.groups.slice() : typeof it.groups === "string" ? [it.groups] : [];
          groups.forEach(function (g) { if (g.widgetIds && g.widgetIds.indexOf(it.i) >= 0 && gs.indexOf(g.name) < 0) gs.push(g.name); });
          return { uid: (t.id || k) + "-" + i, widgetId: it.i, backend: bid, x: it.x || 0, y: it.y || 0, w: it.w || 20, h: it.h || 12, params: Object.assign({}, it.state && it.state.params), groups: gs };
        })
      };
    });
    groups.forEach(function (g) { delete g.widgetIds; });
    return { id: "app:" + bid + ":" + app.name, name: app.name, description: app.description || "", source: "app", section: "sources", backend: bid, groups: groups, tabs: tabs };
  }
  /**
   * Column formats the backend gets wrong. Yahoo now reports the dividend yield of a stock in percent (2.5 = 2.5%)
   * while the OpenBB widget still formats it as a fraction (x100), which showed NVDA at 61%. ETF yields are still fractions.
   */
  var PCT_ALREADY = { dividend_yield: /^equity_(profile|fundamental_metrics)_yfinance/ };
  var REQ_PARAMS = {
    sec_filing_viewer_sec_obb: ["document_url"],
    sec_filing_headers_sec_obb: ["url"],
    regulators_sec_filing_headers_sec_obb: ["url"],
    sec_htm_file_sec_obb: ["url"],
    regulators_sec_htm_file_sec_obb: ["url"]
  };
  var CLICK_FILING_URL = { equity_fundamental_filings_tmx_obb: true, equity_fundamental_filings_yfinance_obb: true };
  function fixDefs(defs) {
    Object.keys(defs).forEach(function (id) {
      var d = defs[id], cols = d && d.data && d.data.table && d.data.table.columnsDefs;
      (cols || []).forEach(function (c) { if (/^(Crd|Rfq|Rssd|Dte)\b/.test(c.headerName || "")) c.headerName = c.headerName.replace(/^\w+/, function (w) { return w.toUpperCase(); }); var rx = PCT_ALREADY[c.field]; if (rx && rx.test(id) && c.formatterFn === "normalizedPercent") c.formatterFn = "percent"; });
      if (d && Array.isArray(d.params)) d.params.forEach(function (p) { T.sayOptions(p); if (/^(Crd|Rfq|Rssd|Dte)\b/.test(p.label || "")) p.label = p.label.replace(/^\w+/, function (w) { return w.toUpperCase(); }); });
      var req = REQ_PARAMS[id];
      if (req && d && Array.isArray(d.params)) d.params.forEach(function (p) { if (req.indexOf(p.paramName) >= 0) p.optional = false; });
      if (id === "equity_fundamental_filings_tmx_obb" && d && Array.isArray(d.params) && !d.params.some(function (p) { return p.paramName === "symbol"; })) {
        d.params.unshift({ paramName: "symbol", type: "text", label: "Symbol", optional: true, show: true });
      }
      // USDA PSD circulars (review B3): the widget ships without its required "urls" picker, so the card could only
      // fail (HTTP 500 "urls Field required"). The list comes from /usda/psd_report_urls (latest circular per commodity);
      // as a file selector the card opens the first circular and POSTs the pick, like the Weather & Crop Bulletin.
      if (id === "commodity_psd_report_usda_obb" && d && Array.isArray(d.params) && !d.params.some(function (p) { return p.paramName === "urls"; })) {
        d.params.unshift({ paramName: "urls", type: "endpoint", label: "Circular", optionsEndpoint: "/api/v1/usda/psd_report_urls", show: false, multiSelect: true, roles: ["fileSelector"] });
      }
      if (CLICK_FILING_URL[id] && Array.isArray(cols)) {
        cols.forEach(function (c) {
          if (c.field === "report_url" && !c.renderFn) {
            c.renderFn = "cellOnClick";
            c.renderFnParams = { actionType: "groupBy", groupBy: { paramName: "url", valueField: "report_url" } };
          }
        });
      }
    });
    return defs;
  }
  T.fixDefs = fixDefs;
  async function loadBackend(b) {
    try {
      if (b.service === "blocked") throw new Error(b.serviceWhy);        // another program answers there
      var r = await fetchT(b.url + "/widgets.json", 60000);
      if (!r.ok) throw new Error("HTTP " + r.status);
      S.widgets[b.id] = fixDefs(await r.json());
      b.count = Object.keys(S.widgets[b.id]).length;
      b.up = true;
      S.sourceApps = S.sourceApps.filter(function (t) { return t.backend !== b.id; });
      if (b.url) {
        try {
          var a = await fetchT(b.url + "/apps.json", 30000);
          if (a.ok) { var apps = await a.json(); (Array.isArray(apps) ? apps : []).forEach(function (app) { if (app && app.name && app.tabs) S.sourceApps.push(normalizeApp(app, b.id)); }); }
        } catch (e) { /* apps are optional */ }
      }
      S.lib = S.epIndex = S.areaOf = S.placeOf = S.conceptIx = S.conceptIxSrc = null;
      aliasCache = {};
    } catch (e) {
      b.up = false;
      watchBackend(b);
    }
    if (b.up) b.asking = b.starting = false;
    paintStatus();
    if (b.up) backendArrived(b);
  }
  /**
   * A backend answered after the page was drawn: repaint the sidebar (its source dashboards) and redraw the open
   * dashboard if any of its cards waited for this backend (sources and dataset picks are applied again then).
   */
  var arrivedTimer = null;
  function applyBackendArrival(b) {
    paintSidebar();
    if (!S.cur) return S.view ? routes.again() : openDefault();
    var ss = S.state.srcsel && S.state.srcsel[S.cur.id];
    var replaced = false;
    S.cards.slice().forEach(function (c) {
      var uid = c.item && c.item.uid;
      var savedSrc = uid && ss && typeof ss[uid] === "string" && ss[uid].indexOf(b.id + ":") === 0 &&
        ss[uid] !== c.item.backend + ":" + c.item.widgetId && validSource(c.item, ss[uid]);
      if (savedSrc) {
        applySource(c.item, ss[uid]);
        routeItem(c.item, false);
        replaceCard(c.item);
        replaced = true;
      } else if (c.missing && c.backend === b.id) {
        var had = held && held.get(uid);                       // the row pick and the place it was opened with
        routeItem(c.item, false);
        if (had && had.widgetId !== c.item.widgetId) had = null;
        replaceCard(c.item, had && had.params, had && had.place);
        replaced = true;
      } else if (c.item && routeItem(c.item, false)) {
        replaceCard(c.item);
        replaced = true;
      } else if (c.backend === b.id || (c.item && c.item.backend === b.id)) {
        if (b.id !== "x" && (c.isFrame || (c.def && (c.def.type === "iframe" || c.def.type === "html")))) c.refresh(true);
        else c.retryIfFailed();
      } else if (c.backend === "x" || b.id === "x") c.retryIfFailed();              // the terminal's own views read the data service too
    });
    if (replaced) { paintGroups(); paintEmpty(); }
  }
  function backendArrived(b) {
    if (!S.booted) return;
    clearTimeout(arrivedTimer);
    arrivedTimer = setTimeout(function () { applyBackendArrival(b); }, 250);
  }
  T.backendArrived = backendArrived;
  T.applyBackendArrival = applyBackendArrival;
  function stopWatchBackend(b) {
    if (!b) return;
    b._watchGen = (b._watchGen || 0) + 1;
    if (b._watchTimer) { clearTimeout(b._watchTimer); b._watchTimer = null; }
    b.watching = b.asking = b.starting = false;
  }
  /**
   * A backend stopped answering (crash, restart, not started yet): say so once in the banner, poll it, and when it
   * answers again reload what it serves (cards that failed retry; cards it never described are rebuilt).
   */
  function takeService(b, s) {
    b.service = s ? s.state : "running"; b.serviceWhy = s && s.why || "";
    b.blocked = b.service === "blocked" ? s : null;
    if (s && s.port && b.url && String(s.port) !== String(new URL(b.url).port)) b.service = "moved";
    b.starting = !!(s && s.starting) && b.service === "running";
  }
  function watchBackend(b) {
    if (!b || b.watching || S.restarting) return;
    b.watching = b.asking = true;                                       // asking: why it is away is not known yet, so nothing is said
    var gen = (b._watchGen = (b._watchGen || 0) + 1);
    var tries = 0;
    /** Its port belongs to another program, or it was started on a port this page does not know: only a new start changes that. */
    function apart() { return b.service === "blocked" || b.service === "moved"; }
    /** Is the launcher still restarting this backend? "stopped" = its supervisor gave up: stop polling and say so. */
    function supervised() {
      if (tries % 4 !== 0 && !apart()) return Promise.resolve(b.service || "running");
      return fetchT("/api/services", 4000).then(function (r) { return r.ok ? r.json() : {}; }).then(function (j) {
        if (!b.watching || b._watchGen !== gen || S.restarting) return b.service || "running";
        takeService(b, j && j[b.id]);
        return b.service;
      }, function () { return b.service || "running"; });
    }
    /** What the launcher says about it, on screen. False: it gave up, and so does this page. */
    function told() {
      var before = b.service;
      return supervised().then(function (state) {
        if (!b.watching || b._watchGen !== gen || S.restarting) return false;
        b.asking = false;
        var waits = S.cur && S.cards.some(function (c) { return c.missing && c.backend === b.id; });
        if (state === "stopped") b.watching = false;
        if (before !== state && waits && (/^(not started|moved|blocked|stopped)$/.test(state) || before === "blocked")) openTab(S.tabId);
        paintStatus();
        return state !== "stopped";
      });
    }
    function poll() {
      b._watchTimer = setTimeout(function () {
        b._watchTimer = null;
        if (!b.watching || b._watchGen !== gen || S.restarting) return;
        tries++;
        (apart() ? Promise.resolve(false) : fetchT(b.url + "/", 4000).then(function (r) { return r.ok || r.status < 500; }, function () { return false; })).then(function (ok) {
          if (!b.watching || b._watchGen !== gen || S.restarting) return;
          if (!ok) return told().then(function (on) { if (on) poll(); });
          b.service = "running"; b.asking = b.starting = false;
          var hadDefs = !!(S.widgets[b.id] && Object.keys(S.widgets[b.id]).length);
          (hadDefs ? Promise.resolve() : loadBackend(b)).then(function () {
            if (b._watchGen !== gen || S.restarting) return;
            b.watching = false;
            if (hadDefs) { b.up = true; paintStatus(); backendArrived(b); }      // loadBackend repaints and redraws itself
            else if (!b.up) watchBackend(b);
          });
        });
      }, b.service === "not started" ? 60000 : b.starting ? 2000 : tries < 12 ? 5000 : 15000);
    }
    told().then(function (on) { if (on) poll(); });
  }
  /** A service is away: the data service, or "x", the page server itself. */
  function backendDown(bid) {
    var b = S.byId[bid];
    if (!b || T.DEMO) return;
    if (b.up !== false) b.up = false;
    watchBackend(b);
    paintStatus();
  }
  /** An answer of the page server says that a service it needs is away: look, because this page may not know it yet. */
  function backendDoubt(bid) {
    var b = S.byId[bid];
    if (!b || !b.url || b.up === false || b.doubted) return;
    b.doubted = true;
    fetchT(b.url + "/", 4000).then(null, function () { backendDown(bid); }).then(function () { b.doubted = false; });
  }
  /** Change what stands above the cards without moving what is being read further down. */
  function steady(change) {
    var wrap = $("canvas-wrap"), top = wrap.getBoundingClientRect().top;
    change();
    if (wrap.scrollTop > 0) wrap.scrollTop += wrap.getBoundingClientRect().top - top;
  }
  // ---------- one fault, one message: a source that fails several cards is named once, above them ----------
  var faults = new Map(), faultsSaid = {}, faultTimer = null;            // card -> {source, limited, kept, retry(), say(said)}
  function sourceFault(card, fault) {
    if (fault) { faults.set(card, fault); fault.say(hasOwn(faultsSaid, fault.source)); }
    else if (!faults.delete(card)) return;
    clearTimeout(faultTimer);
    faultTimer = setTimeout(paintStatus, 400);                          // the cards of one source fail within moments
  }
  function faultLines() {
    var by = new Map(), was = faultsSaid, lines = [];
    faults.forEach(function (f) { by.set(f.source, (by.get(f.source) || []).concat(f)); });
    faultsSaid = {};
    by.forEach(function (list, source) {
      if (list.length < 2) return;
      faultsSaid[source] = 1;
      var kept = list.some(function (f) { return f.kept; }), limited = list.some(function (f) { return f.limited; });
      lines.push(el("div", null, [source + (limited ? " is limiting requests" : " is not answering") + ": " + list.length + " cards wait for it." +
        (kept ? " Answers already on screen stay, with their own time. " : " "),
        limited ? null : el("button", { class: "btn", type: "button", onclick: function (e) { e.target.disabled = true; e.target.textContent = "Trying again…"; list.forEach(function (f) { f.retry(); }); } }, "Try again")]));      // lt-allow: pressed once; the next answer draws or removes this line
    });
    faults.forEach(function (f) { var on = hasOwn(faultsSaid, f.source); if (on !== hasOwn(was, f.source)) f.say(on); });
    return lines;
  }
  function paintStatus() {
    var box = $("backend-status"); box.textContent = "";
    box.className = "be-wrap"; box.title = "Data status: sources that are down upstream and API keys that are not set";
    box.onclick = function () { openDashboard(STATUS[0], STATUS[1]); };
    var down = [], stopped = [], absent = [], blocked = [], moved = [], away = false;
    S.backends.forEach(function (b) {
      var st = b.up ? b.count + " widgets" : b.up === false ? (b.service === "restarting" ? "restarting…" : b.service === "stopped" ? "stopped" : b.service === "not started" ? "not started" : b.service === "blocked" ? "port in use" : b.service === "moved" ? "reload the page" : b.starting ? "starting…" : b.asking ? "connecting…" : "offline") : "connecting…";
      box.appendChild(el("div", { class: "be " + (b.up ? "up" : startsNow(b) ? "wait" : b.up === false && !b.asking ? "down" : ""), title: (b.url || "this server") + (b.serviceWhy ? " · " + b.serviceWhy : "") }, [el("i"), b.name, el("span", { class: "n" }, st)]));
      if (b.up !== false || b.asking || startsNow(b)) return;             // a start is no warning: paintWarm says it
      if (!b.url) { away = true; return; }
      (b.service === "stopped" ? stopped : b.service === "not started" ? absent : b.service === "blocked" ? blocked : b.service === "moved" ? moved : down).push(b.service === "blocked" ? b : b.name);
    });
    var ban = $("banner"), parts = (S.notices || []).map(function (t) { return el("div", null, t); });
    if (S.recovery) parts.unshift(S.recovery);
    if (S.saveProblem) parts.push(el("div", null, S.saveProblem));
    function are(list) { return list.join(" and ") + (list.length > 1 ? " are" : " is"); }
    if (away) parts.push(el("div", null, ["The terminal itself is not answering. What is on screen stays and goes on by itself when it is back. If it stays away, double-click ", el("code", null, "Start.cmd"), " (or start.sh)."]));
    blocked.forEach(function (b) {
      parts.push(el("div", null, [b.name + " cannot start: " + b.serviceWhy + ". Close that program and start the terminal again, or use another port: open a command prompt in the terminal's folder and run ",
        el("code", null, b.blocked && b.blocked.command || "Start.cmd"), ". Until then the cards that need it stay empty."]));
    });
    if (moved.length) parts.push(el("div", null, are(moved) + " on another port since this page was opened. Reload the page to use it."));
    if (down.length) parts.push(el("div", null, [are(down) + " not answering. Its cards load by themselves when it is back; if it stays down for minutes, double-click ", el("code", null, "Start.cmd"), " (or start.sh). Logs: local/logs."]));
    if (stopped.length) parts.push(el("div", null, [are(stopped) + " stopped: it crashed repeatedly and the launcher no longer restarts it, so this page has stopped waiting for it. Look at local/logs, then start the terminal again with ", el("code", null, "Start.cmd"), " (or start.sh) and reload this page."]));
    if (absent.length) parts.push(el("div", null, [are(absent) + " not running (not started by the launcher). Its cards stay empty; start the terminal with ", el("code", null, "Start.cmd"), " (or start.sh)."]));
    parts = parts.concat(faultLines());
    steady(function () {
      ban.classList.toggle("hidden", !parts.length);
      if (S.recovery || ban.contains(document.activeElement) || parts.map(function (p) { return p.textContent; }).join() !== [].map.call(ban.children, function (p) { return p.textContent; }).join()) {
        ban.textContent = "";                                            // the same words are not read out again
        parts.forEach(function (p) { ban.appendChild(p); });
      }
      paintWarm(S.warm);
    });
  }
  function startsNow(b) { return b.up === false && (b.starting || b.service === "restarting"); }
  /** "starting" or "restarting" while the data service does, for the cards that wait meanwhile; else "". */
  T.starting = function () {
    var b = (S.backends || []).filter(startsNow)[0];
    return !b ? "" : b.service === "restarting" ? "restarting" : "starting";
  };
  /** A message that stays in the banner for this page (unreadable layout file, restored copy, dashboards missing). */
  function notice(text) {
    S.notices = (S.notices || []).concat([text]);
    paintStatus();
  }
  /** The start in one calm line: the services that are starting, above the cards; then how far the data is, in the sidebar. */
  function paintWarm(w) {
    S.warm = w || null;
    var ban = $("warm-banner"), st = $("warm-status");
    if (!ban || !st) return;
    function say(box, text) {
      if (box.textContent === text && box.classList.contains("hidden") === !text) return;
      box.classList.toggle("hidden", !text); box.textContent = "";
      if (text) box.append(el("div", { class: "spin sm" }), el("span", null, text));
    }
    var starts = S.backends.filter(startsNow), again = starts.some(function (b) { return b.service === "restarting"; });
    say(ban, starts.length ? "The data service is " + (again ? "restarting" : "starting") + ", which takes about a minute. Cards fill by themselves as soon as it is ready." : "");
    var away = S.backends.some(function (b) { return b.up === false; });       // then nothing is loaded ahead either
    say(st, away || !w ? "" : w.phase === "landing" ? "Loading first data (" + (w.done || 0) + "/" + (w.total || 0) + ")…"
      : w.phase === "background" ? "Loading more data (" + (w.bg_done || 0) + "/" + (w.bg_total || 0) + ")…" : "");
  }
  T.paintWarm = paintWarm;
  var warmTimer = null;
  /** Until the first data is there. One answer that does not come does not end it, and a hidden page does not ask. */
  function pollWarmStatus(misses) {
    clearTimeout(warmTimer);
    if (document.hidden) return;                                        // comeBack goes on
    fetchT("/api/warm", 4000).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; }).then(function (w) {
      clearTimeout(warmTimer);
      misses = w ? 0 : (misses || 0) + 1;
      if (w) paintWarm(w);
      if (w ? w.phase === "landing" || w.phase === "background" : misses < 6) warmTimer = setTimeout(function () { pollWarmStatus(misses); }, w ? 2000 : 5000);
      else if (!w) paintWarm(null);
    });
  }

  // ---------- coming back ----------
  /**
   * The page is seen again: another window or tab was in front, the computer slept, the network was away. What became due meanwhile
   * is asked once and only where it is seen (check() of a card); woken: also what failed, because the network was away with it.
   */
  function comeBack(woken) {
    if (document.hidden || !S.booted || navigator.onLine === false) return;
    if (woken) S.cards.slice().forEach(function (c) { c.retryIfFailed(); });
    checkAll();
    pollWarmStatus();
    T.newerDashboards();
  }
  var WAKE_EVERY = 30000;
  function watchReturn() {
    var last = Date.now(), woken = false, back = T.debounce(function () { var w = woken; woken = false; comeBack(w); }, 250);
    document.addEventListener("visibilitychange", function () { if (!document.hidden) back(); });
    window.addEventListener("online", function () { woken = true; back(); });
    setInterval(function () {                                           // asleep with the page in front: nothing tells it, but the clock jumped
      var gap = Date.now() - last;
      last += gap;
      if (gap > WAKE_EVERY + 45000 && !document.hidden) { woken = true; back(); }
    }, WAKE_EVERY);
  }

  // ---------- widget index (same data function across providers / backends) ----------
  function isChartVariant(d) { return d.type === "chart" && d.params.some(function (p) { return p.paramName === "chart"; }); }
  function epKey(bid, d) { return (bid === "x" ? "x:" + d.endpoint : String(d.endpoint).replace("/api/v1/", "")) + (isChartVariant(d) ? "#chart" : ""); }
  function providerLabel(bid, d) {
    return T.providerName(d) || "Default";
  }
  /** A table and its chart are one widget to a reader. */
  function tableId(bid, id) { return bid + ":" + String(id).replace(/_chart$/, ""); }
  function buildIndex() {
    S.epIndex = {};
    S.backends.forEach(function (b) {
      var defs = S.widgets[b.id] || {};
      Object.keys(defs).forEach(function (id) { var k = epKey(b.id, defs[id]); (S.epIndex[k] = S.epIndex[k] || []).push({ backend: b.id, widgetId: id }); });
    });
    S.areaOf = {}; S.placeOf = {};                   // of the function, and of the widget itself: the same function serves the euro and the dollar curve
    var n = 0;
    function put(id, k, where) {
      if (!S.areaOf[k]) S.areaOf[k] = where;
      if (!S.placeOf[id]) S.placeOf[id] = { area: where, n: ++n };
    }
    S.generated.forEach(function (d) {
      var sec = S.sections.filter(function (s) { return s.id === d.section; })[0];
      d.tabs.forEach(function (t) {
        t.items.forEach(function (it) {
          var def = resolveDef(it.backend, it.widgetId);
          if (!def) return;
          var k = epKey(it.backend, def).replace("#chart", "");
          var where = { section: d.section, text: (sec ? sec.name : "") + " › " + d.name + " › " + t.name };
          put(tableId(it.backend, it.widgetId), k, where);
          (it.choices || []).forEach(function (c) {
            var cd = resolveDef(c.b, c.w);
            if (!cd) return;
            var ck = epKey(c.b, cd).replace("#chart", "");
            put(tableId(c.b, c.w), ck, { section: d.section, text: where.text + (it.title ? " › " + it.title : "") });
          });
        });
      });
    });
  }
  function siblings(item, def) {
    if (!S.epIndex) buildIndex();
    var all = (S.epIndex[epKey(item.backend, def)] || []).map(function (s) {
      var d = S.widgets[s.backend][s.widgetId];
      return { label: providerLabel(s.backend, d), value: s.backend + ":" + s.widgetId, backend: s.backend, widgetId: s.widgetId, current: d === def };
    });
    // a card built for some sources only (a commodity curve: Yahoo, not Cboe's VX or Deribit's crypto curves; review C3)
    if (item.srcOnly && item.srcOnly.length) all = all.filter(function (s) { return s.current || item.srcOnly.some(function (p) { return s.widgetId.indexOf("_" + p + "_") >= 0; }); });
    // the same provider in both data services is one choice (the main one), unless the legacy copy is the one shown
    return all.filter(function (s) { return s.current || s.backend !== "v4" || !all.some(function (o) { return o.backend === "v5" && o.label === s.label; }); });
  }

  // ---------- one card, several sources ("concept siblings", built by build_dashboards.py) ----------
  function conceptIndex() {
    if (S.conceptIx && S.conceptIxSrc === S.concepts) return S.conceptIx;
    S.conceptIxSrc = S.concepts;
    S.conceptIx = {};
    Object.keys(S.concepts || {}).forEach(function (id) {
      (S.concepts[id].members || []).forEach(function (m) {
        if (m.alt) return;
        var k = m.b + ":" + m.w;
        (S.conceptIx[k] = S.conceptIx[k] || []).push({ id: id, member: m });
      });
    });
    return S.conceptIx;
  }
  function paramScore(params, p) {
    var score = 0;
    Object.keys(p || {}).forEach(function (k) {
      if (!params || params[k] == null) return;
      score += String(params[k]) === String(p[k]) ? 1 : -1;
    });
    return score;
  }
  function bestByParam(list, params, getP) {
    var best = list[0], bs = paramScore(params, getP(best));
    for (var i = 1; i < list.length; i++) {
      var s = paramScore(params, getP(list[i]));
      if (s > bs) { best = list[i]; bs = s; }
    }
    return best;
  }
  function findMember(cid, item) {
    var ms = (S.concepts[cid] && S.concepts[cid].members) || [], k = item.backend + ":" + item.widgetId;
    var hits = ms.filter(function (m) { return m.b + ":" + m.w === k; });
    return hits.length <= 1 ? (hits[0] || null) : bestByParam(hits, item.params, function (m) { return m.p; });
  }
  function memberOf(item) {
    if (item._concept && S.concepts && S.concepts[item._concept]) {
      return { id: item._concept, member: findMember(item._concept, item) };
    }
    var base = item._orig || item;
    var cands = conceptIndex()[(base.backend || item.backend) + ":" + (base.widgetId || item.widgetId)] || [];
    if (!cands.length) return null;
    var hit = cands.length === 1 ? cands[0] : bestByParam(cands, base.params, function (e) { return e.member.p; });
    return { id: hit.id, member: base === item ? hit.member : findMember(hit.id, item) };
  }
  function selOf(key, item) { var d = S.cur && S.state[key] && S.state[key][S.cur.id]; return d ? d[item.uid] : undefined; }
  function symbolOf(item, def) {
    var g = groupOf(item, "symbol");
    if (g && g.value) return Array.isArray(g.value) ? g.value[0] : g.value;
    if (item.params && item.params.symbol) return item.params.symbol;
    var p = def && def.params.filter(function (x) { return x.paramName === "symbol"; })[0];
    return p ? p.value : "";
  }
  /** Every source a card can switch to: its parameter-driven sources, its concept siblings, and same-route providers. */
  function alternatives(item, def, cur) {
    var out = [], seen = {};
    var only = def.sourceParam && def.sourceParam.onlyFor;                // a choice that matters for some symbols only
    if (def.sourceParam && (!only || ("," + (cur.symbol || "") + "," + (cur.compare || "")).replace(/\s/g, "").toUpperCase().indexOf("," + only) >= 0)) {
      def.sourceParam.options.forEach(function (o) { out.push({ label: o.label, value: "param:" + o.value, current: String(cur.source || "auto") === String(o.value), note: def.sourceParam.note || "" }); });
      return out;
    }
    var mo = memberOf(item), mkt = T.marketOf(cur.symbol || "");
    if (mo) {
      S.concepts[mo.id].members.forEach(function (m) {
        if (!resolveDef(m.b, m.w)) return;
        var k = m.b + ":" + m.w;
        seen[k] = 1;
        out.push({ label: m.l + (m.k ? " (needs a key)" : ""), value: k, current: mo.member ? m === mo.member : k === item.backend + ":" + item.widgetId,
          note: m.mk ? m.mk.map(function (x) { return T.MARKET_NAMES[x] || x; }).join(", ") : "", dim: !!(m.mk && mkt && m.mk.indexOf(mkt) < 0) });
      });
    }
    // a same-route provider that a concept member already offers under a fuller label ("TMX" next to "TMX (Toronto)") is not listed twice
    var named = out.map(function (o) { return o.label; });
    siblings(item, def).forEach(function (s) {
      if (seen[s.value] || (!s.current && named.some(function (l) { return l === s.label || l.indexOf(s.label + " (") === 0; }))) return;
      seen[s.value] = 1; out.push({ label: s.label, value: s.value, current: s.current });
    });
    return out.length > 1 ? out : [];
  }
  /** Whether a saved source selection belongs to this card's concept or same data route (guards against cross-concept picks). */
  function validSource(item, value) {
    var i = value.indexOf(":"), b = value.slice(0, i), w = value.slice(i + 1);
    if (i <= 0) return false;
    if (item.srcOnly && !item.srcOnly.some(function (p) { return w.includes("_" + p + "_"); })) return false;
    var mo = memberOf(item);
    if (mo && (S.concepts[mo.id].members || []).some(function (m) { return m.b + ":" + m.w === value; })) return true;
    var od = resolveDef(item.backend, item.widgetId), nd = resolveDef(b, w);
    if (!nd) return true;
    if (od) {
      var ok = epKey(item.backend, od), nk = epKey(b, nd);
      if (ok === nk) return true;
      return !!(mo && (S.concepts[mo.id].members || []).some(function (m) {
        var md = resolveDef(m.b, m.w);
        return md && epKey(m.b, md) === nk;
      }));
    }
    var hits = conceptIndex()[value] || [];
    return !hits.length || !!(mo && hits.some(function (h) { return h.id === mo.id; }));
  }
  /** Point a card at another source: shared settings carried over (renamed where the source names them differently). */
  function applySource(item, value, dashGroups) {
    var i = value.indexOf(":"), b = value.slice(0, i), w = value.slice(i + 1), nd = resolveDef(b, w);
    if (!nd) return false;
    var cur = memberOf(item), cid = cur && cur.id, m = null;
    if (cid && S.concepts[cid]) {
      m = (S.concepts[cid].members || []).filter(function (x) { return x.b + ":" + x.w === value; })[0] || null;
    } else {
      var hits = conceptIndex()[value] || [];
      if (hits.length === 1) { cid = hits[0].id; m = hits[0].member; }
    }
    var names = nd.params.map(function (x) { return x.paramName; }), keep = {};
    if (!item._orig) {           // the layout's own card, which savedItem() writes back: a source pick is a preference (srcsel)
      item._orig = { widgetId: item.widgetId, backend: item.backend, params: Object.assign({}, item.params), needsKey: item.needsKey };
      if (Object.prototype.hasOwnProperty.call(item, "chart")) item._orig.chart = cloneVal(item.chart); else item._orig._noChart = true;
      if (Array.isArray(item.groups)) item._orig.groups = item.groups.slice(); else item._orig._noGroups = true;
    }
    if (cid) item._concept = cid;
    Object.keys(item.params || {}).forEach(function (k) {
      if (k === "provider" || (m && m.dp && m.dp.indexOf(k) >= 0)) return;
      var nk = (m && m.rn && m.rn[k]) || k;
      if (names.indexOf(nk) >= 0) keep[nk] = item.params[k];
    });
    if (m && m.p) Object.keys(m.p).forEach(function (k) { keep[k] = m.p[k]; });
    item.widgetId = w; item.backend = b; item.params = keep;
    if (cid && S.concepts[cid] && S.concepts[cid].members.some(function (x) { return x.mk; })) {
      var gs = dashGroups || (S.cur && S.cur.groups) || [];
      item.groups = item.groups || [];
      var hasSymGrp = item.groups.some(function (n) { return gs.some(function (o) { return o.name === n && o.paramName === "symbol"; }); });
      if (!hasSymGrp && names.indexOf("symbol") >= 0 && !("symbol" in keep)) {
        var sg = gs.filter(function (g) { return g.paramName === "symbol"; })[0];
        if (sg) item.groups.push(sg.name);
      }
    }
    delete item.chart; delete item.view; delete item.flip; delete item._nocover;
    if (m && m.k) item.needsKey = m.k; else delete item.needsKey;
    return true;
  }
  /** Ticker-driven cards take the source that covers the ticker's market (Cboe for AAPL, TMX for SU.TO, Deribit for BTC). */
  function routeItem(item, onGroupChange) {
    var mo = memberOf(item), had = !!item._nocover;
    delete item._nocover;
    if (!mo || T.pinnedCurve(item)) return had;
    var c = S.concepts[mo.id];
    if (!c.members.some(function (m) { return m.mk; })) return had;
    var sym = symbolOf(item, resolveDef(item.backend, item.widgetId));
    if (!sym && !groupOf(item, "symbol") && S.cur && Array.isArray(S.cur.groups)) {
      var sg = S.cur.groups.filter(function (g) { return g.paramName === "symbol"; })[0];
      if (sg && sg.value) sym = Array.isArray(sg.value) ? sg.value[0] : sg.value;
    }
    var mkt = T.marketOf(sym);
    function covers(m) { return !!(m && (!m.mk || !mkt || m.mk.indexOf(mkt) >= 0)); }
    var pick = selOf("srcsel", item), pm = pick && c.members.filter(function (m) { return m.b + ":" + m.w === pick; })[0];
    // On tab open, a user's explicit source pick stands even if they chose another market's source for a U.S. ticker
    // (TMX for dual-listed ENB). A listing abroad (SU.TO, SHEL.L, BTC-USD) is routed to a source that covers it, for
    // display only: the saved pick is kept and comes back with a U.S. ticker.
    var pickStands = pm && (covers(pm) || mkt === "us" || !mkt);
    if (!onGroupChange && pick === item.backend + ":" + item.widgetId && pickStands && resolveDef(pm.b, pm.w)) return had;
    var target = c.members.filter(function (m) { return covers(m) && !m.paid && resolveDef(m.b, m.w); })[0];
    if (covers(mo.member) && (!(mo.member && mo.member.paid) || pick === item.backend + ":" + item.widgetId)
        && (!item._orig || pick === item.backend + ":" + item.widgetId || !target || mo.member === target)) return had;
    // automatic routing never lands on a paid plan; the user can still pick it
    if (pm && (covers(pm) || (!onGroupChange && pickStands)) && resolveDef(pm.b, pm.w)) { applySource(item, pm.b + ":" + pm.w); return true; }
    if (onGroupChange && pick && S.cur && S.state.srcsel && S.state.srcsel[S.cur.id]) {
      delete S.state.srcsel[S.cur.id][item.uid];
      T.saveState();
    }
    if (target) { applySource(item, target.b + ":" + target.w); return true; }
    item._nocover = { text: (c.none || "No source on this card covers {sym}.").replace("{sym}", String(sym).toUpperCase()),
      hint: c.members.filter(function (m) { return m.mk; }).map(function (m) { return m.l + ": " + m.mk.map(function (x) { return T.MARKET_NAMES[x] || x; }).join(", "); }).join(" · ") + (c.hint ? ". " + c.hint : ".") };
    return true;
  }
  /** A source picked on the card: remembered per card (state.srcsel), not a layout edit. */
  function pickSource(item, a) {
    S.state.srcsel = S.state.srcsel || {};
    (S.state.srcsel[S.cur.id] = S.state.srcsel[S.cur.id] || {})[item.uid] = a.value;
    T.saveState();
    if (a.value.indexOf("param:") === 0) {
      S.cards.forEach(function (c) { if (c.item === item) { c.redrawParams(); c.refresh(false); } });
    } else {
      applySource(item, a.value);
      replaceCard(item);
      paintGroups();
    }
    T.toast("Source: " + a.label.replace(/ \(needs a key\)$/, ""));
  }
  /** Chart strip choices and parameter-driven source picks, applied on top of the card's settings. */
  function overrides(item) {
    var out = Object.assign({}, selOf("viewsel", item) || {}), s = selOf("srcsel", item);
    if (typeof s === "string" && s.indexOf("param:") === 0) out.source = s.slice(6);
    return out;
  }
  function setView(item, param, value, also) {
    S.state.viewsel = S.state.viewsel || {};
    var d = S.state.viewsel[S.cur.id] = S.state.viewsel[S.cur.id] || {}, v = d[item.uid] = d[item.uid] || {};
    if (value == null) delete v[param]; else v[param] = value;
    // other view choices changed in the same pick ({day: null} when a Days chip replaces a picked day): one refresh
    Object.keys(also || {}).forEach(function (k) { if (also[k] == null) delete v[k]; else v[k] = also[k]; });
    if (!Object.keys(v).length) delete d[item.uid];
    T.saveState();
    S.cards.forEach(function (c) {
      if (c.item !== item) return;
      if (param.charAt(0) === "_" && param !== "_yield" && c.rerender) c.rerender();
      else { c.redrawParams(); c.refresh(false); }
    });
  }
  /** Columns the user picked for a list (state.colsel[dashboard][card]); like source and view picks, not a layout edit. */
  function colsel(item) {
    var d = S.cur && S.state.colsel && S.state.colsel[S.cur.id];
    return d && Array.isArray(d[item.uid]) ? d[item.uid] : null;
  }
  function setCols(item, fields) {
    if (!S.cur) return;
    S.state.colsel = S.state.colsel || {};
    var d = S.state.colsel[S.cur.id] = S.state.colsel[S.cur.id] || {};
    if (fields && fields.length) d[item.uid] = fields; else delete d[item.uid];
    if (!Object.keys(d).length) delete S.state.colsel[S.cur.id];
    if (!Object.keys(S.state.colsel).length) delete S.state.colsel;
    T.saveState();
  }
  /** Which dashboard groups (ticker, country...) a widget should follow. */
  function assignGroups(item, def, groups) {
    item.groups = [];
    var pnames = (def.params || []).filter(function (p) { return p.show !== false; }).map(function (p) { return p.paramName; });
    (groups || []).forEach(function (g) {
      if (item.groups.some(function (n) { return groups.some(function (o) { return o.name === n && o.paramName === g.paramName; }); })) return;
      if (g.syncFrom) {
        var parent = groups.filter(function (o) { return o.name === g.syncFrom; })[0];
        if (parent && pnames.indexOf(parent.paramName) >= 0) return;
      }
      if (pnames.indexOf(g.paramName) >= 0) item.groups.push(g.name);
    });
  }
  T.assignGroups = assignGroups;
  function replaceCard(item, live, place) {
    for (var i = 0; i < S.cards.length; i++) {
      if (S.cards[i].item !== item) continue;
      S.cards[i].destroy();
      var card = makeCard(item, live, place);
      if (S.solo) S.cards[i].node.replaceWith(card.node); else S.grid.replace(item, card.node, card.head, card.resize);
      S.cards[i] = card;
      card.check();
      return card;
    }
    return null;
  }
  /** Library card: show another dataset of its family. The choice is remembered without making the tab a private copy. */
  function swapChoice(item, idx, transient) {
    var c = item.choices && item.choices[idx], nd = c && resolveDef(c.b, c.w);
    if (!nd) return null;
    applyChoice(item, c, nd, S.cur.groups);
    if (!transient) {                       // "Go to" a dataset shows it without changing the remembered pick
      S.state.libsel = S.state.libsel || {};
      (S.state.libsel[S.cur.id] = S.state.libsel[S.cur.id] || {})[item.uid] = c.w;
      if (S.state.srcsel && S.state.srcsel[S.cur.id]) delete S.state.srcsel[S.cur.id][item.uid];      // a new dataset starts on its own source
      T.saveState();
    }
    var card = replaceCard(item);
    paintGroups();
    return card;
  }
  /** Point a library card at one of its datasets, with that dataset's working defaults (built by build_dashboards.py). */
  function applyChoice(item, c, nd, groups) {
    if (!item._origLib) item._origLib = {
      widgetId: item.widgetId, backend: item.backend,
      params: cloneVal(item.params || {}),
      chart: item.chart === undefined ? undefined : cloneVal(item.chart)
    };
    item._choiceBase = {
      params: Object.assign({}, c.p || {}),
      chart: c.c ? Object.assign({}, c.c) : undefined
    };
    item.widgetId = c.w; item.backend = c.b; item.params = Object.assign({}, c.p || {}); delete item._orig; delete item._concept; delete item._nocover;
    delete item.chart; delete item.view; delete item.flip; delete item._guessedChart; delete item._vbase;
    if (c.c) { item.chart = Object.assign({}, c.c); item.view = "chart"; }      // a dataset that reads best plotted (Beveridge curve)
    if (c.r) item.require = c.r; else delete item.require;
    if (c.k) item.needsKey = c.k; else delete item.needsKey;
    assignGroups(item, nd, groups);
  }
  // ---------- sidebar ----------
  function templates() { return S.generated.concat(S.sourceApps); }
  function userDashboards() {
    return Object.keys(S.state.dashboards).map(function (k) { return S.state.dashboards[k]; }).filter(function (d) { return d.source === "user"; })
      .sort(function (a, b) { return a.name.localeCompare(b.name); });
  }
  function collapsed(id) {
    var c = S.state.ui.collapsed[id];
    return c == null ? id === "sources" : c;
  }
  function paintSidebar() {
    var box = $("dash-list");
    if (desks && desks.sidebar(box)) return;
    var q = $("dash-filter").value.trim().toLowerCase();
    box.textContent = "";
    function row(dash) {
      var modified = dash.source === "app" && S.state.dashboards[dash.id];
      var here = !!S.cur && S.cur.id === dash.id;
      box.appendChild(el("button", { class: "dash-item" + (here ? " active" : "") + (shown(dash) ? "" : " off"), type: "button", "aria-current": here ? "page" : null, title: (shown(dash) ? "" : "Not in your list. ") + (dash.description || dash.name), onclick: function (e) { if (!beside(e, dash.id)) openDashboard(dash.id); }, onauxclick: function (e) { beside(e, dash.id); } },
        [el("span", { class: "nm" }, dash.name), modified ? el("span", { class: "dot", title: "You customised this dashboard" }) : null]));
    }
    function shown(d) { return !pages || d.source === "user" || (d.id.indexOf("app:") === 0 ? pages.shows(d.id, "") : pages.tabsOf(d).length > 0); }
    function match(d) { return !q || d.name.toLowerCase().indexOf(q) >= 0 || (d.description || "").toLowerCase().indexOf(q) >= 0; }

    var mine = userDashboards().filter(match);
    box.appendChild(el("div", { class: "dash-sec" }, [el("span", null, "My dashboards"), el("button", { class: "icon-btn", type: "button", icon: "plus", title: "New dashboard", onclick: newDashboard })]));
    mine.forEach(row);
    if (!mine.length && !q) box.appendChild(el("div", { class: "muted small", style: { padding: "2px 8px 6px" } }, "None yet. Press + to build one."));

    var all = templates().filter(match), chosen = all.filter(function (d) { return shown(d) || S.cur && S.cur.id === d.id; }), order = pages ? pages.ordered(chosen) : chosen;
    var rest = q ? all.filter(function (d) { return chosen.indexOf(d) < 0; }) : [];
    S.sections.slice().sort(function (a, b) { return place(a) - place(b); }).forEach(function (sec) {
      var list = order.filter(function (d) { return d.section === sec.id; });
      if (sec.id === "sources") list.sort(function (a, b) { return a.name.localeCompare(b.name); });
      if (!list.length) return;
      var open = q ? true : !collapsed(sec.id) || (S.cur && S.cur.section === sec.id && S.state.ui.collapsed[sec.id] == null && sec.id !== "sources");
      var head = el("button", { class: "dash-sec click", type: "button", icon: open ? "down" : "right", "aria-expanded": String(open), "data-sec": sec.id }, [el("span", null, sec.name), open ? null : el("em", null, String(list.length))]);
      head.addEventListener("click", function () { S.state.ui.collapsed[sec.id] = open; T.saveState(); paintSidebar();
        var now = box.querySelector('[data-sec="' + sec.id + '"]'); if (now) now.focus({ preventScroll: true });      // drawn again: the keyboard goes on from here
      });
      box.appendChild(head);
      if (open) list.forEach(row);
    });
    /** Sections in the order of what is in them; one with nothing in it is not drawn. */
    function place(sec) { var i = order.findIndex(function (d) { return d.section === sec.id; }); return i < 0 || sec.id === "sources" ? 1e6 : i; }
    if (rest.length) { box.appendChild(el("div", { class: "dash-sec" }, el("span", null, "Not in your list"))); rest.forEach(row); }
    var foot = $("page-choice");
    if (foot && pages) T.keepFocus(foot, function () { foot.textContent = ""; foot.append.apply(foot, pages.row()); });
  }

  // ---------- dashboards ----------
  function findDashboard(id) {
    if (desks && desks.isId(id)) return desks.find(id);
    var t = templates().filter(function (x) { return x.id === id; })[0];
    var saved = S.state.dashboards[id];
    // Copies made only because a ticker or country was typed (older versions did that) would hide
    // layout updates: keep the choices, drop the copy.
    if (saved && t && saved.mode !== "overrides" && !saved.edited) {
      S.state.groups = S.state.groups || {};
      var keep = S.state.groups[id] = S.state.groups[id] || {};
      (saved.groups || []).forEach(function (g) { if (!(g.name in keep) && g.value != null) keep[g.name] = g.value; });
      if (id.indexOf("d:") === 0) {
        markLegacy(t, saved);                    // a copy from before per-tab marks may still hold real edits
        if (!(saved.tabs || []).some(function (x) { return x.edited; }) && !(saved.hiddenTabs || []).length) saved = null;
      } else if (!(saved.tabs || []).some(function (x) { return x.edited; }) && !(saved.hiddenTabs || []).length) {
        saved = null;
        delete S.state.dashboards[id];
      }
    }
    var d;
    if (saved && t && id.indexOf("d:") === 0) {
      d = mergeDashboard(t, saved);
      if (saved.mode !== "overrides") {
        var ov = diffDashboard(t, d);
        if (ov) S.state.dashboards[id] = ov; else delete S.state.dashboards[id];
      } else if (!d.edited) {
        delete S.state.dashboards[id];
      }
    } else {
      if (!saved && t && S.state.dashboards[id]) delete S.state.dashboards[id];
      d = saved || (t ? JSON.parse(JSON.stringify(t)) : null);
    }
    // a remembered pick that is empty (null, "", []) means "no pick": the dashboard's default ticker or country stays
    if (d && S.state.groups && S.state.groups[id]) d.groups.forEach(function (g) {
      var v = S.state.groups[id][g.name];
      if (g.name in S.state.groups[id] && (g.syncFrom || g.resetWith || (v != null && v !== "" && !(Array.isArray(v) && !v.length)))) g.value = v;
    });
    var sel = d && S.state.libsel && S.state.libsel[id];
    if (sel) d.tabs.forEach(function (t) {
      t.items.forEach(function (it) {
        var c = it.choices && sel[it.uid] && it.choices.filter(function (x) { return x.w === sel[it.uid]; })[0];
        var cd = c && resolveDef(c.b, c.w);
        if (cd && it.widgetId !== c.w) applyChoice(it, c, cd, d.groups);
      });
    });
    var ss = d && S.state.srcsel && S.state.srcsel[id];
    if (ss) d.tabs.forEach(function (t) {
      t.items.forEach(function (it) {
        var v = ss[it.uid];
        if (typeof v !== "string" || v.indexOf("param:") === 0 || v === it.backend + ":" + it.widgetId) return;
        if (validSource(it, v)) applySource(it, v, d.groups);
        else if (resolveDef(it.backend, it.widgetId)) delete ss[it.uid];
      });
    });
    // edited tabs are the user's saved copies: give their cards the source hint the current layout has for them
    var tpl = t && id.indexOf("d:") === 0 ? t : null;
    if (tpl && d) {
      var hint = {};
      tpl.tabs.forEach(function (tt) { tt.items.forEach(function (it) { if (it.src) hint[it.uid + "|" + it.widgetId] = it.src; }); });
      d.tabs.forEach(function (tt) { tt.items.forEach(function (it) { if (!it.src && hint[it.uid + "|" + it.widgetId]) it.src = hint[it.uid + "|" + it.widgetId]; }); });
    }
    return d;
  }
  T.memberOf = memberOf; T.alternatives = alternatives; T.applySource = applySource; T.routeItem = routeItem; T.pickSource = pickSource; T.findDashboard = findDashboard;
  // Only navigation state belongs in a ReturnFrame. Reopen the current layout,
  // including any edits made since the jump, and restore transient row picks.
  var held = null, syncing = new Map(), groupRefs = new WeakMap(), started = new WeakMap();       // started: what a picker opened on, not a pick
  function groupRef(g) {
    return groupRefs.get(g) || T.entities.resolve(g.paramName, g.value);
  }
  function currentFrame(bare) {                   // bare: without where the reader is in each card
    var tab = curTab();
    if (!tab) return;
    var groups = Object.create(null), refs = Object.create(null), starts = [], live = new Map(), label = S.cur.name + " › " + tab.name;
    S.cur.groups.forEach(function (g) {
      groups[g.name] = g.value;
      refs[g.name] = groupRef(g);
      if (g.value && started.get(g) === g.value) starts.push(g.name);
      var named = g.value && T.selection.entity(g.paramName) && (refs[g.name] && g.paramName !== "bill_id" ? refs[g.name].id : T.idLabel(g.paramName, g.value));
      if (named && (!g.startUrl || g.paramName === "bill_id")) label += " · " + named;
    });
    if (onDesk()) label = S.cur.name;
    S.cards.forEach(function (c) {
      if (c.liveParams) live.set(c.item.uid, { widgetId: c.item.widgetId, params: c.liveParams(), place: bare ? null : c.place && c.place() });
      else if (held && held.has(c.item.uid)) live.set(c.item.uid, held.get(c.item.uid));      // still waiting for its service
    });
    return { dash: S.cur.id, tab: tab.id, label: label, groups: groups, live: live, refs: refs, starts: starts, scroll: $("canvas-wrap").scrollTop, solo: S.solo || undefined };
  }
  // The pages left in this window, latest first: only here, never saved
  var seen = [];
  function leaving() {
    writer.rest();
    var frame = !S.previewing && currentFrame();
    if (!frame) return;
    delete frame.live; delete frame.scroll;
    var who = S.cur.groups.map(function (g) { return g.value && T.selection.entity(g.paramName) && !g.startUrl && frame.starts.indexOf(g.name) < 0 ? frame.refs[g.name] ? frame.refs[g.name].id : T.idLabel(g.paramName, g.value) : ""; }).filter(Boolean)[0] || "";
    Object.assign(frame, { who: who, page: S.cur.name + " › " + curTab().name, key: [frame.dash, frame.tab, who].join("/") });
    seen = [frame].concat(seen.filter(function (f) { return f.key !== frame.key; })).slice(0, 8);
  }
  function visited() {
    var now = currentFrame();
    return seen.filter(function (f) { return !(now && f.dash === now.dash && f.tab === now.tab && Object.keys(f.groups).every(function (g) { return String(f.groups[g]) === String(now.groups[g]); }))
      && userDashboards().concat(templates()).some(function (d) { return d.id === f.dash && d.tabs.some(function (t) { return t.id === f.tab; }); }); });
  }
  /** The way back, in the bar: the same step as the browser's own Back. */
  function paintBack(last) {
    var b = $("session-back");
    b.classList.toggle("hidden", !last);
    b.textContent = "";
    b.title = last ? "Back to " + last.label + " (Alt+Left)" : "";
    if (last) { b.append(el("span", { class: "tb-lbl" }, "Back to "), el("span", { class: "nm" }, last.label)); T.setIcon(b, "back"); }
    if (T.fitTopbar) T.fitTopbar();
    b.onclick = function (e) { if (e.detail) b.blur(); routes.back(); };       // by the pointer: the keyboard goes back to the row too; by a key it stays, to go on back
  }
  function shipped(id) { return templates().find(function (d) { return d.id === id; }) || null; }
  /** Without saving anything of it: the reader did not ask for this place here (a link, a reload, a window opened from another one). */
  function onlyShow(act) {
    var original = S.state;
    S.state = cloneVal(original); S.previewing = true;
    try { return act(); } finally { S.state = original; S.previewing = false; }
  }
  /** The dashboard or the tab of this place, as it is now. */
  function placeOf(f) {
    var d = shipped(f.dash) || S.state.dashboards[f.dash] || desks && desks.has(f.dash) ? onlyShow(function () { return findDashboard(f.dash); }) : null, tab = d && d.tabs.find(function (t) { return t.id === f.tab; });
    return { d: d, tab: tab, card: tab && f.solo ? tab.items.find(function (it) { return it.uid === f.solo; }) : tab };
  }
  /** Is this page still to come: its service or the set of dashboards is being prepared? */
  function toCome(id) {
    if (desks && desks.isId(id)) return desks.wait(id);
    return String(id).indexOf("app:") === 0 ? S.backends.some(function (b) { return b.url && !b.up; }) : String(id).indexOf("d:") === 0 && S.dashboardsShown !== "built";
  }
  /** Say what is not there, in the place of the page. o: {title, text, dash, tab, unknown, own, frame, address}. */
  function showGone(o) {
    var id = o.unknown || o.frame && o.frame.dash, acts = [], d = o.dash && shipped(o.dash), tab = d && d.tabs.find(function (t) { return t.id === o.tab; });
    if (o.waits = !!id && !shipped(id) && !S.state.dashboards[id] && toCome(id)) { o.title = "Not there yet"; o.text = desks && desks.isId(id) ? "The desk opens in a moment." : "This page needs a part of the terminal that is still starting. It opens by itself."; }
    else if (o.hidden) acts.push(["Put it back", function () { putBack(o.dash, o.tab); }]);
    if (d && !o.hidden) acts.push(["Open " + d.name + (tab ? " › " + tab.name : ""), function () { openDashboard(d.id, tab ? tab.id : null); }]);
    if (o.hidden) acts.push(["Open " + d.name, function () { openDashboard(d.id); }]);
    if (!acts.length && !o.waits) acts.push(["Open " + (shipped(HOME) || {}).name, function () { openDashboard(HOME); }]);
    leave();
    S.view = Object.assign(o, { kind: "gone", acts: acts });
    paintView();
  }
  function goneText(f) {
    var p = placeOf(f), name = String(f.label || "").split(" · ")[0];
    return p.tab && !p.card ? "The card is no longer on " + p.d.name + " › " + p.tab.name + "." : (name || "The page") + " was removed since.";
  }
  /** A tab the reader took off a shipped dashboard, there again. */
  function putBack(id, tabId, stay) {
    var saved = S.state.dashboards[id];
    if (saved) {
      saved.hiddenTabs = (saved.hiddenTabs || []).filter(function (t) { return t !== tabId; });
      T.saveState();
    }
    if (stay) { paintSidebar(); pages.again(); } else openDashboard(id, tabId);
  }
  /** Take the page off the screen: something that is no dashboard comes. */
  function leave() {
    if (S.cur) leaving();
    if (pages) pages.hide();
    syncing.forEach(function (ctl) { ctl.abort(); });
    syncing.clear();
    S.cards.forEach(function (c) { c.destroy(); });
    S.cards = []; S.cur = S.tabId = S.solo = held = null;
    S.grid.clear();
  }
  function paintView() {
    document.body.classList.toggle("solo", !!S.solo);
    paintTitle(); paintSidebar(); paintTabs(); paintGroups(); paintFold(); paintAIBlocks(); paintEmpty();
    if (T.ai && T.ai.onScreenChange) T.ai.onScreenChange();
  }
  /** Which pages a person sees (pages.js). The preview on the web does not load it and shows every page. */
  var pages = T.choosePages ? T.choosePages({
    S: S, generated: function () { return S.generated; }, renamed: function (id, tab) { var d = shipped(id); return d && d.renamed && hasOwn(d.renamed, tab) ? d.renamed[tab] : ""; },
    hand: function (id, tab) {
      var mine = S.state.dashboards[id];
      return !!mine && (hasOwn(mine.overrides || {}, tab) || (mine.tabs || []).some(function (t) { return t.id === tab && t.edited; }));
    },
    gone: function (id) { return (S.state.dashboards[id] || {}).hiddenTabs || []; }, sources: function () { return S.sourceApps.length > 0; },
    open: function (id, tab) { openDashboard(id, tab); }, show: function () { showPages(); }, worked: function () { return !untouched(); },
    changed: function () { paintSidebar(); paintTabs(); }, putBack: function (id, tab) { putBack(id, tab, true); }
  }) : null;
  /** Pages that an answer builds (desks.js). The preview on the web has none. */
  var desks = T.deskPages ? T.deskPages({
    S: S, tab: curTab, show: function (item) { showItem(item); }, redraw: function (item) { routeItem(item); applyPrefs(item); replaceCard(item); }, openDashboard: function (id) { return openDashboard(id); }, beside: beside,
    human: function (prior) { if (!prior || !openDashboard(prior.id, prior.tab)) openDefault(); },
    paintSidebar: function () { paintSidebar(); }, paintGroups: function () { paintGroups(); },
    paint: function () { paintTitle(); paintSidebar(); paintTabs(); paintGroups(); paintEmpty(); checkAll(); if (T.ai && T.ai.onScreenChange) T.ai.onScreenChange(); },
    relayout: function () { S.grid.layout(false); checkAll(); }, offer: function (text, label, act) { T.offer(text, label, act, T.byKeyboard); }, leave: function () { S.cur = null; openDefault(); },
    gone: function (key) { showGone({ dashless: true, title: "This desk is gone", text: "It was deleted in another window.", address: "#/desk/" + key }); },
    again: function () {
      var v = S.view;
      if (!v || !v.waits || !v.frame || !desks.isId(v.frame.dash)) return;
      if (desks.has(v.frame.dash)) routes.again(); else showGone({ frame: v.frame, title: "This desk is gone", text: "It was deleted since, or it belongs to another terminal.", address: v.address });
    }
  }) : null;
  function onDesk() { return !!S.cur && S.cur.source === "desk"; }
  document.addEventListener("saved-work", function () { if (pages) pages.again(); });      // another window chose
  function onPages() { return !!S.view && S.view.kind === "pages"; }
  /** The tabs of a dashboard that are among the reader's pages, all of them when none is. */
  function listed(d) { var on = pages ? pages.tabsOf(d) : d.tabs; return on.length ? on : d.tabs; }
  /** f: a step to come back to. */
  function showPages(f, begin) {
    if (!f && !onPages()) routes.step();
    leave();
    S.view = { kind: "pages", address: "#/pages", again: pages.again };
    paintView();
    $("canvas-wrap").scrollTop = 0;
    pages.show($("canvas-wrap"), begin);
    if (f && f.scroll) $("canvas-wrap").scrollTop = f.scroll;
    routes.mark();
  }
  /** Nothing of one's own is here yet: no page seen, no dashboard, choice, company or list. */
  function untouched() {
    var p = T.privateState(), some = function (o) { return !!o && Object.keys(o).length > 0; };
    return !lastSeen() && !some(S.state.dashboards) && !some(S.state.groups) && !some(p.recent) && !some(p.watchlists) && !some(p.notes);
  }
  /** What the terminal opens with: "last" (where the reader left off) or one page {dash, tab}. */
  T.opening = function () {
    if (T.DEMO || S.stateBroken) return null;
    var now = S.state.ui.open, kept = plainObj(now) ? now : null, here = S.cur && !onDesk() && { dash: S.cur.id, tab: S.tabId }, all = [{ label: "Where I left off", value: "last" }];
    [kept, here].forEach(function (at) {
      var p = at && placeOf(at), v = at && JSON.stringify({ dash: at.dash, tab: at.tab });
      if (at && !all.some(function (o) { return o.value === v; })) all.push({ label: p.tab ? "Always " + p.d.name + " › " + p.tab.name : "A page that was removed since", value: v });
    });
    return { value: kept ? JSON.stringify({ dash: kept.dash, tab: kept.tab }) : "last", options: all };
  };
  T.setOpening = function (v) {
    if (S.stateBroken) return;
    S.state.ui.open = v.charAt(0) === "{" ? JSON.parse(v) : "last";
    T.saveState();
  };
  T.openPages = pages && function () { showPages(); };
  T.showEveryPage = pages && function () { pages.everything(); };
  var routes = T.routes({
    S: S, shipped: shipped, addressed: T.addressHistory, paintBack: paintBack, gone: showGone, goneText: goneText,
    frame: function (bare) { return onPages() ? { pages: true, label: "My pages", scroll: $("canvas-wrap").scrollTop } : currentFrame(bare); },
    shows: function (f) { return f.pages ? !!pages : !!placeOf(f).card; },
    show: function (f, quiet) {
      if (f.pages) return showPages(f);
      if (desks && desks.isId(f.dash) && !desks.has(f.dash)) return showGone({ frame: f, title: "This desk is gone", text: "It was deleted since, or it belongs to another terminal.", address: f.address || T.address.write(f, shipped) });
      var go = function () { return openDashboard(f.dash, f.tab, quiet, f.groups, f, f.refs); }, p = f.asked && placeOf(f);
      if (p && !p.card) return showGone(p.tab ? { title: "You removed this card", text: "It is on " + p.d.name + " › " + p.tab.name + " as shipped, but not on yours.", dash: f.dash, tab: f.tab, address: f.address }
        : { title: "You removed this page", text: "It belongs to " + p.d.name + " as shipped, but you took it off yours.", hidden: true, dash: f.dash, tab: f.tab, address: f.address });
      return quiet ? onlyShow(go) : go();
    },
    start: function (named) {
      if (!named) openDefault(true);
      else if (pages) showPages();
      else showGone({ title: "No such page", text: "This preview shows every page.", address: "#/pages" });
    },
    passed: function (f) { T.toast((f.label || "That page").split(" · ")[0] + " was removed since. This is the page beside it.", true, 6000); },
    /** The name of the browser's tab: the page, and what was chosen on it when the address says so too. */
    title: function (address) {
      var d = S.cur && address !== "#/own" && shipped(S.cur.id), tab = d && d.tabs.find(function (t) { return t.id === S.tabId; }), card = tab && S.solo && tab.items.find(function (it) { return it.uid === S.solo; });
      var who = tab && T.addressHistory() && S.cur.groups.map(function (g) { return g.value && address.indexOf(g.name + "=") > 0 && T.selection.entity(g.paramName) ? T.idLabel(g.paramName, String(g.value)) : ""; }).filter(Boolean)[0];
      if (onPages() || onDesk()) return document.title = (onDesk() ? S.cur.name : "My pages") + " · " + T.product;
      document.title = [who, card && T.names.item(card), tab && tab.name, d && d.name, T.product].filter(Boolean).join(" · ");
    },
    /** Where the keyboard goes on after a jump: what it was on, if that is still there, else the open tab. */
    focus: function () {
      var at = document.activeElement;
      if (at && at !== document.body && at.isConnected) return;
      var to = document.querySelector("#tabs .tab.active .tab-go") || pages && pages.focus() || document.querySelector("#empty:not(.hidden) button") || $("canvas-wrap");
      if (to && !document.querySelector(".modal-bg")) { T.parked = to; to.focus({ preventScroll: true }); }      // parked: a card that finds its old row may take it from there
    }
  });
  /** The page, or one card of it (uid), in a second window that goes its own way from here. tab: as a tab beside this one. */
  T.popOut = function (uid, tab) {
    var f = currentFrame(), card = uid && S.cards.find(function (c) { return c.item.uid === uid; }), box = card && card.node.getBoundingClientRect();
    if (!f || uid && !card) return;
    if (uid) { f.solo = uid; f.scroll = 0; }
    showIn(f, tab ? null : card ? [Math.max(560, Math.round(box.width) + 16), Math.max(420, Math.round(box.height) + 90)] : [window.outerWidth || 1280, window.outerHeight || 800]);
  };
  function showIn(f, size) {
    if (!routes.open(f, size)) T.toast("The browser did not open a new window. Allow pop-ups for this address, then try again.", true, 8000);
  }
  function apart(e) { return e.ctrlKey || e.metaKey || e.button === 1; }
  /** Another dashboard or tab beside this one: Ctrl and a click, or the middle button. True when the click asked for that. */
  function beside(e, id, tabId) {
    if (!apart(e)) return false;
    var d = desks && desks.isId(id) ? { name: "" } : onlyShow(function () { return findDashboard(id); });
    if (d) showIn({ dash: id, tab: tabId || listed(d)[0].id, label: d.name, groups: Object.assign({}, routes.chosen(id)), live: new Map(), starts: [], scroll: 0 }, null);
    return true;
  }
  T.where = routes;
  function pushOrigin() { routes.step(); }
  function openDashboard(id, tabId, preserveLast, picks, returning, refs) {
    var d = findDashboard(id);
    if (!d) return false;
    if (!d.tabs.length) d.tabs.push({ id: "main", name: "Main", items: [] });
    if (d.renamed && hasOwn(d.renamed, tabId)) tabId = d.renamed[tabId];
    var target = d.tabs.find(function (t) { return t.id === tabId; });
    if (returning && !target) return false;
    tabId = (target || listed(d)[0]).id;
    var mine = routes.chosen(id);                  // this window's own choices, whatever another window has saved since
    if (mine) d.groups.forEach(function (g) {
      desk.docHeld(g);
      if (hasOwn(mine, g.name) && (g.syncFrom || g.resetWith || !blank(mine[g.name]))) g.value = mine[g.name];
    });
    var changes = T.selection.changes(d.groups, picks || {});
    if (!returning && onPages()) pushOrigin();
    else if (!returning && S.cur && (S.cur.id !== id || S.tabId !== tabId ||
        Array.from(changes.keys()).some(function (g) { return T.selection.entity(g.paramName); }))) pushOrigin();
    if (S.cur) leaving();
    syncing.forEach(function (ctl) { ctl.abort(); });
    syncing.clear();
    if (pages) pages.hide();
    S.cur = d; S.tabId = tabId; S.view = null; S.solo = returning && returning.solo || null; held = returning && returning.live || null;
    changes.forEach(function (value, g) { desk.docHeld(g); g.value = value; started.delete(g); if (!returning || returning.starts.indexOf(g.name) < 0) rememberGroup(g); });
    if (returning) d.groups.forEach(function (g) { if (returning.starts.indexOf(g.name) >= 0) { started.set(g, g.value); forgetGroup(g); } });
    d.groups.forEach(function (g) {
      if (refs && Object.prototype.hasOwnProperty.call(refs, g.name)) groupRefs.set(g, refs[g.name]);
      else if (changes.has(g)) groupRefs.delete(g);
    });
    if (!returning && picks && Object.keys(picks).length) keepPicks();      // asked for by name: saved, also when this window shows it already
    routes.chose(d, started);
    paintTitle();
    paintSidebar();
    openTab(tabId, preserveLast, true, returning && returning.live, returning && returning.scroll);
    d.groups.forEach(function (g) {
      if (changes.has(g) || d.groups.some(function (o) { return o.syncFrom === g.name && !o.value; })) syncDependentGroups(g, picks);
    });
    startGroups();
    return true;
  }
  /** From one card with a window to itself to its page, with the card in sight as it was. */
  function wholePage() {
    var f = currentFrame(), uid = S.solo;
    pushOrigin();
    f.solo = null;
    openDashboard(f.dash, f.tab, true, f.groups, f, f.refs);
    var card = S.cards.find(function (c) { return c.item.uid === uid; });
    if (card) card.node.scrollIntoView({ block: "nearest" });
  }
  function blank(v) { return v == null || v === "" || Array.isArray(v) && !v.length; }
  /** What this window shows and the saved work does not have (a link, the other window's choice) is saved with the reader's next choice here,
   *  all of it: half of a pair, a report without its company, would open something nobody chose. */
  function keepPicks() {
    S.cur.groups.forEach(function (g) {
      var kept = desk.groupValue(S.cur.id, g), none = blank(g.value);
      if (none ? (g.syncFrom || g.resetWith) && !blank(kept) : started.get(g) !== g.value && String(kept) !== String(g.value)) rememberGroup(g);
    });
  }
  function paintTitle() {
    var d = S.cur, sec = d && S.sections.filter(function (s) { return s.id === d.section; })[0], title = $("dash-title");
    title.textContent = "";
    if (!d) { title.title = ""; title.textContent = onPages() ? "My pages" : ""; return; }
    if (sec && d.source !== "user") title.appendChild(el("span", { class: "crumb" }, sec.name + " › "));
    title.appendChild(document.createTextNode(d.name));
    title.title = d.description || d.name;
    if (S.solo) {                                   // one card has this window: where it is from, and the way there
      var tab = curTab() || d.tabs[0];
      title.textContent = "";
      title.append(el("button", { class: "btn", type: "button", id: "whole-page", title: "Show the whole page in this window", onclick: wholePage }, [T.icon("back"), el("span", null, d.name + " › " + tab.name)]));
    }
  }
  function openDefault(preserveLast) {
    var set = (S.state.ui || {}).open, last = set && set.dash ? { id: set.dash, tab: set.tab } : lastSeen();
    if (pages && !plainObj(set) && !S.stateBroken && untouched()) return showPages(null, true);
    if (last && openDashboard(last.id, last.tab, preserveLast)) return;
    if (openDashboard(HOME, null, preserveLast)) return;
    var first = templates()[0] || userDashboards()[0];
    if (first) openDashboard(first.id, null, preserveLast); else paintEmpty();
  }
  function curTab() { return S.cur ? S.cur.tabs.filter(function (t) { return t.id === S.tabId; })[0] : null; }

  function renameTab(t) {
    ask("Rename tab", t.name, "Rename").then(function (v) {
      if (!v) return;
      if (!S.cur || S.cur.tabs.indexOf(t) < 0) return T.toast(T.stateWords.away);
      t.name = v; touch(); paintTabs();
    });
  }
  function deleteTab(t) {
    (t.items.length ? confirmBox('Delete tab "' + t.name + '" and its ' + t.items.length + " widgets?") : Promise.resolve(true)).then(function (ok) {
      if (!ok) return;
      if (!S.cur || S.cur.tabs.indexOf(t) < 0) return T.toast(T.stateWords.away);
      desk.remove("the tab " + T.quote(t.name), null, function () { removeTab(t); });
    });
  }
  function removeTab(t) {
    S.cur.tabs = S.cur.tabs.filter(function (o) { return o !== t; });
    var tpl = S.cur.id.indexOf("d:") === 0 && S.generated.filter(function (g) { return g.id === S.cur.id; })[0];
    var builtIn = tpl ? (tpl.tabs || []).some(function (bt) { return bt.id === t.id; }) : !userTab(t, null);
    if (builtIn) (S.cur.hiddenTabs = S.cur.hiddenTabs || []).push(t.id);      // a removed built-in tab stays removed
    touch();
    openTab(S.cur.tabs.some(function (o) { return o.id === S.tabId; }) ? S.tabId : listed(S.cur)[0].id);
  }
  /** What can be done with one tab: its right-click menu, and part of the dashboard menu for the open one. */
  function tabItems(t) {
    return [{ label: "Rename tab…", onClick: function () { renameTab(t); } }]
      .concat(pages && S.cur.id.indexOf("d:") === 0 && listed(S.cur).length > 1 && pages.shows(S.cur.id, t.id) && shipped(S.cur.id).tabs.some(function (o) { return o.id === t.id; }) ? [{ label: "Take off my list", onClick: function () { pages.tick(S.cur.id, t.id, false); if (t.id === S.tabId) openTab(listed(S.cur)[0].id); } }] : [])
      .concat(S.cur.tabs.length > 1 ? [{ label: "Delete tab…", danger: true, onClick: function () { deleteTab(t); } }] : []);
  }
  function paintTabs() {
    var nav = $("tabs"); nav.textContent = "";
    paintLine();
    if (!S.cur || onDesk()) return;
    var on = pages ? pages.tabsOf(S.cur) : S.cur.tabs, off = S.cur.tabs.filter(function (t) { return on.indexOf(t) < 0 && t.id !== S.tabId; });
    S.cur.tabs.forEach(function (t) {
      if (off.indexOf(t) >= 0) return;
      var here = t.id === S.tabId, tab = el("div", { class: "tab" + (here ? " active" : ""), title: "Double-click to rename, right-click for more" },
        el("button", { class: "tab-go", type: "button", "aria-current": here ? "page" : null }, t.name));
      // only the open tab has the cross: it keeps its own place there, and no tab is lost by a slip of the hand on the way
      if (here && S.cur.tabs.length > 1) tab.appendChild(el("button", { class: "icon-btn x", type: "button", icon: "close", title: "Delete tab", "aria-label": "Delete tab " + t.name, onclick: function () { deleteTab(t); } }));
      tab.addEventListener("click", function (e) { if (!e.target.closest(".x") && !beside(e, S.cur.id, t.id)) openTab(t.id); });
      tab.addEventListener("auxclick", function (e) { if (!e.target.closest(".x")) beside(e, S.cur.id, t.id); });
      tab.addEventListener("dblclick", function (e) { if (!e.target.closest(".x")) renameTab(t); });
      tab.addEventListener("contextmenu", function (e) { e.preventDefault(); T.menu(tab, tabItems(t)); });
      nav.appendChild(tab);
    });
    if (off.length) {                                             // tabs that are not among one's pages: one step away
      var more = el("button", { class: "tab-more", type: "button", "aria-haspopup": "menu", title: "Tabs of this dashboard that are not in your list" }, off.length + " more");
      more.addEventListener("click", function () { T.menu(more, off.map(function (t) { return { label: t.name, onClick: function () { openTab(t.id); } }; }).concat(["sep", { label: "Choose pages…", onClick: function () { showPages(); } }])); });
      nav.appendChild(more);
    }
    nav.appendChild(el("button", { class: "icon-btn tab-add", type: "button", icon: "plus", title: "Add tab", onclick: addTab }));
    // tabs wider than the window (Company at 1440 px clipped "Sho…"; review G2): arrows at both ends, the wheel scrolls
    // sideways; the arrows show only while there is more to see on their side
    var step = function (d) { nav.scrollLeft += d * Math.max(120, nav.clientWidth * 0.6); tabArrows(nav); };
    nav.insertBefore(el("button", { class: "tab-arrow l", type: "button", icon: "left", title: "Earlier tabs", onclick: function () { step(-1); } }), nav.firstChild);
    nav.appendChild(el("button", { class: "tab-arrow r", type: "button", icon: "right", title: "More tabs", onclick: function () { step(1); } }));
    if (!nav._scrollWired) {
      nav._scrollWired = true;
      nav.addEventListener("wheel", function (e) {
        if (nav.scrollWidth <= nav.clientWidth || Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
        nav.scrollLeft += e.deltaY; e.preventDefault();
      }, { passive: false });
      nav.addEventListener("scroll", function () { tabArrows(nav); });
      new ResizeObserver(function () { showTab(nav); tabArrows(nav); }).observe(nav);       // the window, the sidebar or a drawer: whatever changes its room
    }
    showTab(nav);
    tabArrows(nav);
  }
  /** Above the cards: what this page is for, and that it is not in the list. */
  function paintLine() {
    var box = $("page-line"), tab = curTab(), says = box && !S.solo && tab ? desks && desks.line() || pages && pages.line(S.cur, tab) : null;
    if (!box) return;
    box.textContent = "";
    box.classList.toggle("hidden", !says);
    if (says) box.append.apply(box, says.filter(Boolean));
  }
  /** The open tab is in sight, clear of the arrows, also after the window or a drawer changed its room. */
  function showTab(nav) {
    var tab = nav.querySelector(".tab.active");
    if (!tab || nav.scrollWidth <= nav.clientWidth) return;
    var box = nav.getBoundingClientRect(), r = tab.getBoundingClientRect(), edge = Math.min(40, Math.max(0, (box.width - r.width) / 2));
    if (r.left < box.left + edge) nav.scrollLeft += r.left - box.left - edge;
    else if (r.right > box.right - edge) nav.scrollLeft += r.right - box.right + edge;
  }
  function tabArrows(nav) {
    nav.classList.toggle("more-l", nav.scrollLeft > 2);
    nav.classList.toggle("more-r", nav.scrollLeft + nav.clientWidth < nav.scrollWidth - 2);
  }
  function addTab() {
    var d = S.cur;
    ask("New tab name", "New tab", "Add").then(function (v) {
      if (!v) return;
      if (!S.cur || S.cur !== d) return T.toast(T.stateWords.away);
      var id = "u-" + T.newStateId();
      S.cur.tabs.push({ id: id, name: v, items: [], edited: true });
      touch();
      openTab(id);
    });
  }

  function groupOf(item, paramName) {
    if (!S.cur || !item.groups || !item.groups.length) return null;
    for (var i = 0; i < S.cur.groups.length; i++) { var g = S.cur.groups[i]; if (g.paramName === paramName && item.groups.indexOf(g.name) >= 0) return g; }
    return null;
  }
  function groupsOf(item) {
    return S.cur ? S.cur.groups.filter(function (g) { return (item.groups || []).indexOf(g.name) >= 0; }) : [];
  }
  /** The widget IDs of the cards a group drives, on every tab of the dashboard. */
  function drivenBy(g) {
    var out = [];
    ((S.cur && S.cur.tabs) || []).forEach(function (t) { (t.items || []).forEach(function (it) { if ((it.groups || []).indexOf(g.name) >= 0) out.push(it.widgetId); }); });
    return out;
  }
  function syncDependentGroups(g, skip) {
    if (!S.cur || g.value == null || g.value === "") return;
    S.cur.groups.forEach(function (o) {
      if (o === g || o.syncFrom !== g.name || !o.syncUrl || (skip && skip[o.name] != null)) return;
      var ctl = new AbortController();
      syncing.set(o, ctl);
      T.request(o.syncUrl + "?" + encodeURIComponent(g.paramName) + "=" + encodeURIComponent(g.value), { signal: ctl.signal })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (j) {
          if (syncing.get(o) !== ctl) return;
          if (j && j[o.paramName] != null && String(j[o.paramName]) !== String(o.value || "")) setGroup(o, String(j[o.paramName]), null, true);
        })
        .catch(function () {})
        .finally(function () { if (syncing.get(o) === ctl) syncing.delete(o); });
    });
  }
  /** True when the choices of `child` depend on `parent` (an award on its recipient). */
  function belongs(child, parent) {
    return child !== parent && T.selection.anchors(child.paramName, child.optionsParams, function (n) { return n === parent.paramName; }).indexOf(parent.paramName) >= 0;
  }
  /** An empty picker with a startUrl opens on what the terminal names (the bill that moved last). Shown like a pick, never saved as one.
      A choice that belongs to another picker (an award to its recipient) is taken only when that one stands on the same start,
      and a picker stays empty beside a kept choice that belongs to it: filling it would clear that choice.
      One request serves all pickers; one the answer left out (its source was slow) is asked again twice. */
  function startGroups(tries) {
    var dash = S.cur, open = dash.groups.filter(function (g) { return g.startUrl && (g.value == null || g.value === ""); });
    Array.from(new Set(open.map(function (g) { return g.startUrl; }))).forEach(function (url) {
      T.request(url).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; }).then(function (j) {
        var missing = open.filter(function (g) {
          if (g.startUrl !== url || S.cur !== dash || (g.value != null && g.value !== "")) return false;
          if (dash.groups.some(function (o) { return o.value && started.get(o) !== o.value && belongs(o, g); })) return false;
          if (j && T.selection.anchors(g.paramName, g.optionsParams, function () { return true; }).some(function (p) {
            var of = dash.groups.find(function (o) { return o.paramName === p; });
            return of && j[p] != null && String(of.value || "") !== String(j[p]);
          })) return false;
          if (j && j[g.paramName]) { if ((j.labels || {})[g.paramName]) groupSaid.set(g, { [j[g.paramName]]: j.labels[g.paramName] }); setGroup(g, String(j[g.paramName]), null, "start"); return false; }
          return true;
        });
        if (missing.length && (tries || 0) < 2) setTimeout(function () { if (S.cur === dash) startGroups((tries || 0) + 1); }, 8000);
      });
    });
  }
  /** After a click elsewhere: bring the first card that follows this picker into view and mark it, so the change is seen. */
  function showGroup(g) {
    if (!g.startUrl) return;
    var cards = S.cards.filter(function (c) { return (c.item.groups || []).indexOf(g.name) >= 0; });
    if (!cards.length) return;
    cards[0].node.scrollIntoView({ block: "nearest" });
    cards.forEach(function (c) { c.node.classList.add("flash"); setTimeout(function () { c.node.classList.remove("flash"); }, 1200); });
  }
  /** `more`: picks of other pickers that belong to this one ({Recipient: id} with an award), changed and saved in the same step. */
  function setGroup(g, v, sourceWin, automatic, ref, more) {
    if (typeof v === "string") { v = v.trim(); if (g.paramName === "symbol") v = v.toUpperCase(); }
    if (Array.isArray(v) && !v.length) v = null;
    var changes = T.selection.changes(S.cur.groups, Object.assign({ [g.name]: v === "" ? null : v }, more));
    // a pick is kept with what it belongs to, also when that is what the dashboard opened on
    var keepParents = function () {
      if (!automatic && v) S.cur.groups.forEach(function (o) {
        if (o.value && started.get(o) === o.value && (o === g || belongs(g, o)) && !changes.has(o)) { started.delete(o); rememberGroup(o); }
      });
    };
    if (!changes.size) {
      keepParents();
      if (ref) { groupRefs.set(g, ref); paintGroups(); }
      return;
    }
    if (g.name === "Bank") cancelCert();
    changes.forEach(function (_, o) { desk.docHeld(o); });
    var paired = changes.size && S.cur.groups.every(function (o) { return o.name !== g.syncFrom || String(desk.groupValue(S.cur.id, o)) === String(o.value); });
    if (!automatic && T.selection.entity(g.paramName)) pushOrigin();
    keepParents();
    syncing.forEach(function (ctl, child) {
      if (changes.has(child) || child.syncFrom === g.name) { ctl.abort(); syncing.delete(child); }
    });
    changes.forEach(function (value, o) { o.value = value; groupRefs.delete(o); if (automatic === "start") started.set(o, value); else { started.delete(o); if (!automatic || paired) rememberGroup(o); } });
    if (ref) groupRefs.set(g, ref);
    if (!automatic) keepPicks();
    routes.chose(S.cur, started);
    if (S.cur && S.cur.id.indexOf("d:") !== 0 && S.state.dashboards[S.cur.id]) S.state.dashboards[S.cur.id] = S.cur;
    paintGroups();
    syncDependentGroups(g);
    if (g.paramName === "symbol" && curTab() && curTab().items.some(function (it) { return it.mk; })) fold();      // before the cards ask for the new ticker
    var routed = false;
    S.cards.slice().forEach(function (c) {
      var reset = groupsOf(c.item).find(function (o) { return o !== g && changes.has(o); });
      if (reset && (c.item.groups || []).indexOf(g.name) < 0) {
        if (c.def) { c.redrawParams(reset.paramName); c.refresh(false); }
        return;
      }
      var inGrp = (c.item.groups || []).indexOf(g.name) >= 0;
      var routedConcept = !inGrp && !T.pinnedCurve(c.item) && g.paramName === "symbol" && !groupOf(c.item, g.paramName) && (function () {
        var mo = memberOf(c.item), co = mo && S.concepts[mo.id];
        return !!(co && co.members.some(function (m) { return m.mk; }));
      })();
      if (!inGrp && !routedConcept) {
        if (g.paramName === "symbol" && c.clearLive && c.clearLive(null, true)) c.refresh(false);
        return;
      }
      if (sourceWin && c.ownsFrame && c.ownsFrame(sourceWin)) return;
      if (routeItem(c.item, true)) { replaceCard(c.item); routed = true; return; }       // the new ticker trades where another source covers it
      if (c.def) { c.redrawParams(g.paramName); c.refresh(false); }
    });
    if (routed) paintGroups();
  }
  /** Options of a group whose choices depend on other groups ($symbol = the value of the group on "symbol"). */
  function groupOptions(g) {
    return function () {
      var q = new URLSearchParams();
      Object.keys(g.optionsParams || {}).forEach(function (k) {
        var v = g.optionsParams[k];
        if (typeof v === "string" && v.charAt(0) === "$") {
          var src = S.cur && S.cur.groups.filter(function (o) { return o.paramName === v.slice(1); })[0];
          v = src ? src.value : null;
        }
        if (v != null && v !== "") q.set(k, v);
      });
      return T.request(g.optionsEndpoint + "?" + q.toString()).then(function (r) { return r.ok ? r.json() : { results: [] }; })
        .then(function (j) { return Array.isArray(j) ? j : (j && j.results) || []; }).catch(function () { return []; });
    };
  }
  function paintGroups() {
    var box = $("groups"); box.textContent = "";
    routes.mark();
    var tab = curTab(); if (!tab) return;
    if (onDesk()) return desks.bar(box);
    function used(g) { return tab.items.some(function (it) { return (it.groups || []).indexOf(g.name) >= 0; }); }
    S.cur.groups.forEach(function (g) {
      var show = used(g) || S.cur.groups.some(function (o) { return o.syncFrom === g.name && used(o); });
      if (!show) return;
      var control;
      if (g.optionsEndpoint) {
        // choices that depend on another group (Report: the reports of the company in Symbol), asked of the terminal
        control = T.dropdown({ value: g.value == null ? "" : g.value, options: groupOptions(g), said: (groupSaid.get(g) || {})[g.value] || (g.startUrl ? T.idLabel(g.paramName, g.value) || "…" : ""), allowFree: !!g.free, width: g.startUrl ? 420 : 320, placeholder: g.placeholder || (g.startUrl ? "choose…" : "latest"),
          onChange: function (v) {
            var bill = g.paramName === "bill_id" && v ? T.billId(v) : v;
            if (bill == null && v) { paintGroups(); return T.toast("Not a bill number. Write it like H.R. 1 or S. 5; look for a topic in Find a bill."); }
            setGroup(g, bill);
          } });
        control.classList.add("group-dd");
      } else if (g.options && g.options.length) {
        control = T.dropdown({ value: g.value, options: g.options, multi: !!g.multi, allowFree: true, width: 280, placeholder: "choose…", onChange: function (v) { setGroup(g, v); } });
        control.classList.add("group-dd");
      } else {
        // a box on "symbol" may take a series ID (FRED) or an exchange's own code: no company search there
        var kind = g.paramName === "symbol" ? T.sec.boxKind(drivenBy(g)) : "", isSym = g.paramName === "symbol", ids = !!kind;
        var written = function () { return g.value == null ? "" : Array.isArray(g.value) ? g.value.join(",") : g.startUrl ? T.idLabel(g.paramName, g.value) || g.value : g.value; };
        control = el("input", { type: "text", "data-group-param": g.paramName, value: written(), spellcheck: "false", autocomplete: "off",
          placeholder: kind === "fred" ? "series ID or words" : ids ? "ID or code" : isSym ? "ticker or name" : "",
          title: ids ? (kind === "fred" ? "Type a FRED series ID (DGS2), several with commas, or words (2-year treasury) and pick a match." : "Type the ID or code these cards use and press Enter.") + " Every linked widget on this dashboard follows." : isSym ? "Type a ticker or a company name (toyota, 7203.T, SHEL.L) and pick a match. Press s from anywhere to focus. Every linked widget on this dashboard follows." : "Type a value and press Enter. Every linked widget on this dashboard follows." });
        if (g.startUrl) control.style.width = Math.max(14, String(written()).length + 4) + "ch";       // a name, longer than a code
        function cancelGroupInput() {
          control.value = written();
          T.closePop();
          control.blur();
        }
        // a government yield is drawn by the Compare chart only, whichever dashboard asked for it
        function takeYield(v) {
          if (ids || !T.sec.yieldOf(v)) return false;
          cancelGroupInput();
          if (T.sec.yieldOf(v).symbol !== g.value) openSecurity(v);
          return true;
        }
        // words left in a series box are no series ID: say so and keep the last one
        function notAnId(v) {
          if (kind !== "fred" || !/[^\s,]\s+[^\s,]/.test(v)) return false;
          cancelGroupInput();
          T.toast('No series ID in "' + v + '". Pick one from the list, or type an ID such as DGS2.');
          return true;
        }
        if (ids) {
          T.sec.suggest(control, {
            ids: true, search: kind === "fred" ? T.sec.searchSeries : null, from: "FRED",
            onPick: function (r) { control.value = r.symbol; setGroup(g, r.symbol); control.blur(); },
            onCancel: cancelGroupInput
          });
        } else if (isSym) {
          T.sec.suggest(control, {
            yields: true,
            onPick: function (r) {
              if (takeYield(r.symbol)) return;
              var listing = T.entities.resolve("symbol", r.symbol, r), sym = listing ? listing.id : r.symbol;
              T.sec.remember(sym, r.name, r.type);
              if (S.cur.id === "d:eq-nordic") sym = T.symbolFor(sym, "nordic");
              if (S.cur.id === "d:eq-canada") sym = T.symbolFor(sym, "tmx");
              control.value = sym;
              setGroup(g, sym, null, false, listing);
              control.blur();
            },
            onCancel: cancelGroupInput
          });
        }
        // text left behind: a ticker is taken, words name nobody for sure, so the box says what the cards show
        function notATicker(v) {
          if (!isSym || ids || !v || v.toUpperCase() === String(g.value || "").toUpperCase() || T.sec.named(v)) return false;
          cancelGroupInput();
          T.toast("“" + v + "” was not taken. Pick a company from the list, or press Enter on it.");
          return true;
        }
        control.addEventListener("keydown", function (e) {
          if (e.key === "Enter") control.blur();
          else if (e.key === "Escape") { cancelGroupInput(); e.stopPropagation(); }
        });
        control.addEventListener("change", function () { var v = control.value.trim(); if (isSym && takeYield(v) || notAnId(v) || notATicker(v)) return;
          if (ids) v = v.replace(/\s*,\s*/g, ",");
          if (g.startUrl && v === String(written())) return;
          if (g.startUrl && v) { v = T.paperId(g.paramName, v); if (!v) { cancelGroupInput(); return T.toast("Not found. Write it like " + (g.paramName === "law_id" ? "119-21." : "S.Amdt. 12.")); } }
          if (isSym && !ids && v) v = T.sec.named(v) || v;
          if ((isSym ? v.toUpperCase() : v) !== (g.value || "")) setGroup(g, v); });
      }
      var ref = groupRef(g), detail = ref && T.entities.detail(ref);
      box.appendChild(el("div", { class: "group", title: "Drives every linked widget on this dashboard" },
        [el("label", null, g.name), control, detail ? el("span", { title: ref.id }, detail) : null]));
    });
    paintJumps(box);
    if (T.fitTopbar) T.fitTopbar();
  }
  T.paintGroups = paintGroups;

  var { cancelCert, openSecurity, paintJumps, jumpTo, goTo, initGoto } = T.gotoCommands({
    groupOf, openDashboard, S, el, groupRef, userDashboards,
    templates, resolveDef, STATUS, curTab, setGroup, openDefault,
    showCard, confirmBox, makeCard, paintGroups, paintEmpty, swapChoice,
    $, mergeDashboard, touch, openLibrary, importLayouts, exportLayouts, newDashboard,
    restartServices, stopTerminal, openSettings, visited, step: pushOrigin, mark: function () { routes.mark(); }
  });

  /** What a pick is called on the screen: the bill's number, or the name in the row clicked, not the id behind it. */
  var groupSaid = new WeakMap();                 // picker -> {value: the name it was clicked by}
  function groupLabel(param, value, row) {
    row = row || {};
    var named = { bioguide_id: row.name, committee: row.committee_name, recipient_id: row.recipient_name || row.name || row.recipient || row.parent || row.company, award_id: row.award_number || row.award,
      agency: row.agency_name, industry: row.industry_name || row.name };
    return Object.prototype.hasOwnProperty.call(named, param) && named[param] ? named[param] : T.idLabel(param, value) || value;
  }

  /** The parameter of a card that shows the document at this address, or null: SEC documents and TMX filings have their own viewers. */
  function urlParam(c, value) {
    if (!c.def) return null;
    var sec = /^https?:\/\/([^/]+\.)?sec\.gov\//i.test(String(value));
    if (sec ? c.def.widgetId === "tmx_equity_filings_viewer_obb" : /^(x_filing|(regulators_)?sec_(filing_headers|htm_file|filing_viewer)_sec_obb)$/.test(c.def.widgetId)) return null;
    return c.hasParam("url") ? "url" : c.hasParam("document_url") ? "document_url" : null;
  }
  /** Does a pick of this value stay in the terminal? A choice of the dashboard takes it, or a viewer on this tab. */
  T.opensHere = function (from, param, value) {
    return !!(S.cur && (S.cur.groups || []).some(function (g) { return g.paramName === param; })) ||
      param === "url" && S.cards.some(function (c) { return c.item !== from && !!urlParam(c, value); });
  };
  function broadcast(from, param, value, row) {
    if (param === "cert" && S.cur && (S.cur.id === "d:banking" || (from && from.widgetId === "x_bank_ndfi_leaders"))) { T.insuredBank(value); return true; }
    if (from && /^index_constituents_/.test(from.widgetId) && (param === "symbol" || param === "__open")) {
      var listing = T.entities.resolve("symbol", value, row, from);
      if (listing && listing.kind === "listing" && /\.(TO|V|NE|CN|ST|CO|HE|IC)$/.test(listing.id))
        T.openSecurity(listing.id, null, listing.label, listing);
      else T.toast("Index constituent · verify its exchange and listing in search.");
      return true;
    }
    if (param === "bill_id" && !/^[1-9]\d{0,2}-(hr|s|hjres|sjres|hconres|sconres|hres|sres)-[1-9]\d{0,6}$/i.test(value)) {
      T.toast("No validated congressional bill ID."); return true;
    }
    if (param === "eventid" || param === "event_id") {
      if (!/^[1-9]\d*$/.test(value)) { T.toast("Select a numbered disruption event."); return true; }
      param = "event_id"; value = String(value);
    }
    if (param === "port_code") {
      if (!/^port[1-9]\d*$/i.test(value)) { T.toast("No verified IMF port ID."); return true; }
      if (S.cur.id === "d:trade" && S.tabId === "disruptions") openDashboard("d:trade", "ports-trade-volumes");
    }
    if ((param === "recipient_id" && !/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}-[PCR]$/i.test(value)) ||
        (param === "award_id" && !/^(?:CONT|ASST)_[A-Z]+_[A-Za-z0-9 ._()/&+,:#-]{1,200}$/i.test(value))) {
      T.toast("No validated USAspending identifier."); return true;
    }
    if (param === "chart_series") {
      var bls = from.widgetId === "economy_survey_bls_search_bls_obb";
      var search = S.cards.find(function (c) { return c.item === from; });
      var target = S.cards.find(function (c) {
        return c.def && c.def.widgetId === (bls ? "economy_survey_bls_series_bls_obb" : "economy_fred_series_fred_obb");
      });
      if (!target || !search || !/^[A-Za-z0-9_.-]{1,64}$/.test(value)) { T.toast("No matching series card or valid series ID."); return true; }
      pushOrigin();
      target.chartSeries(value, bls && search.effParams().category);
      routes.mark();
      return true;
    }
    if (param === "manager_cik") {                    // everything a 13F manager holds: Screener > Lookup & Reference, "Back to" returns
      if (!/^\d{1,10}$/.test(value) || !openDashboard("d:eq-screen", "lookup-reference")) return true;
      var book = S.cards.find(function (c) { return c.def && c.def.widgetId === "x_filer_13f"; });
      if (book) {
        var pick = book.def.params.find(function (p) { return p.paramName === "filer"; });
        if (pick && pick.options && !pick.options.some(function (o) { return o.value === value; })) pick.options.push({ label: (row && row.holder) || "CIK " + value, value: value });
        if (book.effParams().cik) book.setParamValue("cik", null);
        book.setParamValue("filer", value);
        T.showCard("x_filer_13f");
      }
      T.toast(book ? ((row && row.holder) || "CIK " + value) + ": everything it reports on Form 13F" : "The card with a manager's positions is not on this tab: add it from the widget library.");
      return true;
    }
    if (param === "option_expiration") {
      var source = S.cards.find(function (c) { return c.item === from; });
      var symbol = source && source.effParams().symbol;
      if (!symbol || !T.payoffExpiry(value) || !/^[A-Z^][A-Z0-9.-]*$/.test(symbol) || T.marketOf(symbol) !== "us") {
        T.toast("Select a U.S. chain with a valid expiry for Cboe strategies."); return true;
      }
      if (S.cur.id !== "d:options" || S.tabId !== "strategies") openDashboard("d:options", "strategies", false, { Symbol: symbol });
      var hitPayoff = false;
      S.cards.forEach(function (c) {
        if (!c.def || !/^cboe_options_(payoff|trade_optimizer)_/.test(c.def.widgetId) ||
            !c.hasParam("expiration") || c.effParams().symbol !== symbol) return;
        c.setParamValue("expiration", value);
        if (/payoff/.test(c.def.widgetId)) { hitPayoff = true; c.node.scrollIntoView({ block: "center" }); }
      });
      T.toast(hitPayoff ? symbol + " · " + value + " · strategy expiry only" : "No matching Cboe payoff card.");
      return true;
    }
    if (value == null || value === "") return false;
    if (param === "__tab") {                          // a line of Latest and next: the tab of this company it is told on
      var asks = S.cards.find(function (c) { return c.item === from; }), of = asks && asks.effParams().symbol;
      if (of) jumpTo({ dash: "d:eq-company", tab: value, group: "Symbol", value: of });
      return true;
    }
    var ref = T.entities.resolve(param, value, row, from);
    if (param === "symbol" || param === "__open") {
      if (!ref) return false;
      value = ref.id;
      var desk = S.cur && S.cur.id;
      if (from && /^equity_compare_peers_/.test(from.widgetId) && ref.kind === "listing") {
        jumpTo({ dash: "d:eq-company", tab: "price-peers", group: "Symbol", value: value, entity: ref });
        return true;
      }
      var holding = from && /^(etf_holdings_|yfinance_funds_holdings_|etf_nport_disclosure_)/.test(from.widgetId);
      if ((desk !== "d:etfs" && from && /^etf_search_/.test(from.widgetId)) || (holding && /^(ETF|EXCHANGE TRADED FUND)$/i.test(row && (row.type || row.asset_type || row.quote_type)))) {
        jumpTo({ dash: "d:etfs", tab: "etf-profile", group: "Symbol", value: value, entity: ref });
        return true;
      }
      if (param === "__open" || holding || (desk === "d:eq-nordic" && (ref.kind !== "listing" || /\.OL$/.test(value))) ||
          (desk === "d:eq-canada" && (ref.kind !== "listing" || ref.market === "nordic")) ||
          (/^d:(eq-company|etfs|banking|filings)$/.test(desk) && ref.kind !== "listing")) {
        T.openSecurity(value, null, ref.label, ref);
        return true;
      }
      if (desk === "d:eq-nordic") value = T.symbolFor(value, "nordic");
      if (desk === "d:eq-canada") value = T.symbolFor(value, "tmx");
    }
    var tab = curTab();
    var gOnTab = S.cur && S.cur.groups.filter(function (x) { return x.paramName === param && tab && tab.items.some(function (it) { return (it.groups || []).indexOf(x.name) >= 0; }); })[0];
    var said = groupLabel(param, value, row);
    S.cur.groups.forEach(function (x) { if (x.paramName === param && x.optionsEndpoint && said) groupSaid.set(x, { [value]: said }); });
    var its = param === "award_id" && row && row.recipient_id && S.cur && S.cur.groups.filter(function (x) { return x.paramName === "recipient_id"; })[0], more = null;
    // an award opens with its own recipient, whoever was picked before; one from the list of an owner (its units' awards) leaves the owner
    if (its && its.value && S.cards.some(function (c) { return c.item === from && c.effParams && c.effParams().recipient_id === its.value; })) its = null;
    if (its) {
      more = { [its.name]: row.recipient_id };
      if (its.value !== row.recipient_id && (row.recipient || row.recipient_name)) groupSaid.set(its, { [row.recipient_id]: row.recipient || row.recipient_name });
    }
    if (gOnTab) { setGroup(gOnTab, value, null, false, ref, more); showGroup(gOnTab); T.toast(gOnTab.name + " set to " + said); return true; }
    var gOther = S.cur && S.cur.groups.filter(function (x) { return x.paramName === param; })[0];
    if (gOther) {
      // Some destinations live on another tab (e.g. the Nordic company view).
      var dest = (S.cur.tabs || []).filter(function (t) { return (t.items || []).some(function (it) { return (it.groups || []).indexOf(gOther.name) >= 0; }); })[0];
      var changed = gOther.value !== value;
      setGroup(gOther, value, null, false, ref, more);
      if (dest && dest !== tab) { openTab(dest.id, false, changed && T.selection.entity(param)); showGroup(gOther); T.toast("Opened " + said + " in " + dest.name); }
      else T.toast(gOther.name + " set to " + said);
      return true;
    }
    var hit = false, targets = [];
    // row picks drive the other cards for now; they are not layout edits, so nothing is saved
    S.cards.forEach(function (c) {
      // Ungrouped symbols are independent comparisons, never implicit targets.
      if (c.item === from || !c.def || param === "symbol") return;
      if (param === "port_code" && c.def.widgetId !== "economy_shipping_port_volume_imf_obb") return;
      if (param === "event_id" && c.def.widgetId !== "imf_portwatch_disruption_sankey_imf_obb") return;
      // each list of congressional documents has its own viewer (calendars > calendar viewer, search > search viewer)
      if (param === "package_id" && c.def.widgetId !== String(from && from.widgetId).replace(/s?_congress_gov_obb$/, "_viewer_congress_gov_obb")) return;
      if (param === "recipient_id" && /^ustreasury_award(_info)?_us_treasury_obb$/.test(c.def.widgetId)) {
        c.setParamValue("award_id", null); return;
      }
      var tp = param === "url" ? urlParam(c, value) : c.hasParam(param) ? param : null;
      if (!tp) return;
      if (!hit && T.selection.entity(tp) && c.effParams && c.effParams()[tp] !== value) pushOrigin();
      c.setParamValue(tp, value);
      hit = true;
      var lbl = c.item.title || (T.titleOf && T.titleOf(c.def.widgetId)) || c.def.name;
      if (lbl && targets.indexOf(lbl) < 0) targets.push(lbl);
    });
    if (hit && /^(recipient_id|award_id|event_id|port_code|bill_id|insider)$/.test(param)) {
      var destCard = S.cards.find(function (c) {
        return c.item !== from && c.def && c.hasParam(param) &&
          (param !== "recipient_id" || /recipient_awards/.test(c.def.widgetId)) &&
          (param !== "port_code" || /port_volume/.test(c.def.widgetId)) &&
          (param !== "bill_id" || /bill_text/.test(c.def.widgetId));
      });
      if (destCard) destCard.node.scrollIntoView({ block: "center" });
    }
    if (hit && param === "url") {                    // the viewer can be below the fold: bring it into view
      var viewer = S.cards.find(function (c) { return c.item !== from && /viewer/.test(c.def && c.def.widgetId || "") && urlParam(c, value); });
      if (viewer) viewer.node.scrollIntoView({ block: "nearest" });
    }
    if (hit && targets.length) T.toast((/url$/i.test(param) ? "Opened in " : "Updated ") + (targets.length > 2 ? targets.slice(0, 2).join(", ") + " +" + (targets.length - 2) : targets.join(", ")));
    // nothing on this tab takes the ticker (screeners, movers, calendars): open it as the search box would (review D1)
    if (!hit && param === "symbol") { T.openSecurity(value, null, ref.label, ref); return true; }
    if (!hit && param === "insider") { T.toast("Set the source of the Insider transactions card to SEC EDGAR to see one person's"); return true; }
    if (!hit && param === "cusip" && ref) { jumpTo(T.entities.bond(ref)); return true; }
    if (!hit && /^(cusip|crd|rssd_id|bill_id|cert|eventid|event_id)$/.test(param)) {
      T.toast("No card on this tab takes " + ({ cusip: "a CUSIP", crd: "a CRD number", rssd_id: "an RSSD id", bill_id: "a bill id",
        cert: "a bank certificate", eventid: "a shipping event", event_id: "a shipping event" })[param] + " (" + value + ")");
      return true;
    }
    return hit;
  }
  T.broadcast = broadcast; T.setGroup = setGroup;
  T.applyPrefs = applyPrefs; T.setView = setView; T.setCols = setCols; T.setPref = setPref;      // exposed for the offline checks (viewing never edits)

  /** Some stock dashboards name a widget slightly differently from the backend; find the closest real one. */
  var aliasCache = {};
  function resolveDef(bid, id) {
    var defs = S.widgets[bid] || {};
    if (defs[id]) return defs[id];
    var key = bid + ":" + id;
    if (key in aliasCache) return aliasCache[key] ? defs[aliasCache[key]] : null;
    var toks = String(id).replace(/_obb$/, "").split("_"), ns = toks[0], ids = Object.keys(defs), found = null;
    if (!ids.length) return null;
    for (var drop = 0; drop <= 2 && !found; drop++) {
      var core = toks.slice(1, toks.length - drop).join("_");
      if (core.split("_").length < 2) break;
      var c = ids.filter(function (x) { return x.indexOf(core) >= 0 && (drop === 0 || x.indexOf(ns) >= 0); });
      if (c.length) found = c.sort(function (a, b) { return a.length - b.length; })[0];
    }
    aliasCache[key] = found;
    return found ? defs[found] : null;
  }
  var screens = new Map();
  T.screenId = function (desk, card) {
    var key = JSON.stringify([desk, card]);
    if (!screens.has(key)) screens.set(key, T.newStateId());
    return screens.get(key);
  };
  /** Where a card is, for the way to a key and back, and its shipped name and place for a report (built: null for a card of the reader's own). */
  function aboutCard(item) {
    var d = S.cur, tid = S.tabId, tab = curTab() || {}, src = S.generated.find(function (x) { return x.id === d.id; }), st = src && src.tabs.find(function (t) { return t.id === tid; });
    var s = st && st.items.find(function (x) { return x.uid === item.uid; }), like = s && cardSig(s) === cardSig(item);
    function find() { return S.cards.find(function (c) { return c.item && c.item.uid === item.uid; }); }
    var name = find() && find().node.querySelector(".w-title");
    return {
      title: name ? name.textContent.trim() : T.names.item(item), page: d.name + " › " + (tab.name || ""),
      built: s ? { name: like && !item.choices ? T.names.item(s) : null, page: src.name + " › " + st.name, id: [item.widgetId, d.id + "/" + tid + "/" + item.uid].concat(like && s.params && s.params.preset || []).join(", ") } : null,
      /** Back to it, unless the reader has gone on meanwhile. */
      show: function () {
        var c = S.cur && S.cur.id === d.id && S.tabId === tid && find();
        if (!c) return;
        showCard(c);
        var to = c.node.querySelector(".w-reload"); if (to) to.focus({ preventScroll: true });
      }
    };
  }
  function makeCard(item, initialLive, initialPlace) {
    var b = S.byId[item.backend], def = resolveDef(item.backend, item.widgetId);
    if (item.block && desks) return desks.block(item, remove);
    function remove() {
      if (onDesk()) return desks.remove(item);
      var card = S.cards.find(function (c) { return c.item === item; }), head = card && card.node && card.node.querySelector(".w-title");
      desk.remove("the card " + T.quote(head && head.textContent.trim() || T.names.item(item)), item, function () {
        var tab = curTab();
        tab.items = tab.items.filter(function (x) { return x !== item; });
        S.cards = S.cards.filter(function (c) { if (c.item === item) { c.destroy(); return false; } return true; });
        S.grid.remove(item);
        touch(); paintGroups(); paintEmpty();
      });
    }
    if (!def || !b) return T.missingWidget(item, remove, b);
    return T.widget({
      item: item, def: def, backend: b, scroller: $("canvas-wrap"), initialLive: initialLive, initialPlace: initialPlace,
      groupOf: groupOf, groupsOf: groupsOf, groupRef: groupRef, setGroup: setGroup, broadcast: broadcast, siblings: siblings, swapChoice: swapChoice, backendDown: backendDown, backendDoubt: backendDoubt, sourceFault: sourceFault, setPref: setPref,
      alternatives: alternatives, pickSource: pickSource, overrides: overrides, setView: setView, colsel: colsel, setCols: setCols, member: function (it) { var m = memberOf(it); return m ? m.member : null; },
      hasFreeOnTab: function (it) { var tab = curTab(); return !!(tab && (tab.items || []).some(function (o) { return o !== it && !o.needsKey && !o._nocover && !o._keyBlocked; })); },
      conceptTitle: function (it) { var m = memberOf(it); return m ? S.concepts[m.id].title || null : null; },
      onChange: touch, onRemove: remove, about: aboutCard,
      relayout: function () { S.grid.layout(false); checkAll(); }
    });
  }
  function showItem(item, saved) {
    if (S.solo && item.uid !== S.solo) return null;
    routeItem(item);
    applyPrefs(item);
    if (saved && saved.widgetId !== item.widgetId) saved = null;
    var card = makeCard(item, saved && saved.params, saved && saved.place);
    S.cards.push(card);
    if (S.solo) $("canvas").appendChild(card.node); else S.grid.add(item, card.node, card.head, card.resize);
    return card;
  }
  function openTab(tabId, preserveLast, viaDashboard, live, scroll) {
    if (!viaDashboard && tabId !== S.tabId) { pushOrigin(); leaving(); S.solo = held = null; }
    S.tabId = tabId;
    document.body.classList.toggle("solo", !!S.solo);
    S.cards.forEach(function (c) { c.destroy(); });
    S.cards = [];
    S.grid.clear();
    $("canvas-wrap").scrollTop = 0;
    var tab = curTab();
    paintTabs(); paintGroups();
    if (!tab) { paintAIBlocks(); paintEmpty(); if (T.ai && T.ai.onScreenChange) T.ai.onScreenChange(); return; }
    tab.items.forEach(function (item) { showItem(item, live && live.get(item.uid)); });
    if (!S.solo) S.grid.layout(true);
    paintFold();
    if (scroll) $("canvas-wrap").scrollTop = scroll;           // back where the reader left the page, below the line about folded cards
    paintAIBlocks();
    paintEmpty();
    if (!preserveLast) remember();
    if (pages && !S.previewing) pages.seen(S.cur.id, tabId);
    checkAll();
    if (T.ai && T.ai.onScreenChange) T.ai.onScreenChange();
  }
  /** The brief, chart and table blocks of a dashboard saved from an Analyst Workspace, above the first tab's cards.
   *  ai.js loads only when such a dashboard opens (never on a plain boot, never in the static demo). */
  var aiSeq = 0;
  function hasAIBlocks() { return !!(S.cur && Array.isArray(S.cur.aiBlocks) && S.cur.aiBlocks.length && S.cur.tabs[0] && S.cur.tabs[0].id === S.tabId); }
  function paintAIBlocks() {
    var seq = ++aiSeq, box = $("ai-blocks");
    if (S.aiView) { S.aiView.destroy(); S.aiView = null; }
    if (box) { box.textContent = ""; box.classList.add("hidden"); }
    if (!hasAIBlocks() || !$("btn-ai")) return;
    if (!box) {
      box = el("div", { id: "ai-blocks", class: "ai-blocks hidden" });
      $("canvas-wrap").insertBefore(box, $("canvas"));
    }
    box.classList.remove("hidden");
    var dash = S.cur;
    T.loadAI().then(function (ai) {
      if (seq !== aiSeq || S.cur !== dash) return;
      S.aiView = T.aiBlocks.renderSavedBlocks(box, dash.aiBlocks, dash.aiWorkspace);
    }, function () { if (seq === aiSeq) { box.textContent = ""; box.appendChild(el("div", { class: "muted small" }, "The saved analyst blocks could not be shown (ai.js did not load).")); } });
  }
  /** A card whose data covers other markets than the ticker's (item.mk: U.S. filings for SAP.DE) is folded away, with one line that says so and
   *  brings it back. Display only: the layout is not touched. */
  function awayCard(item) {
    if (!item.mk) return false;
    var sym = String(symbolOf(item, resolveDef(item.backend, item.widgetId)) || "").toUpperCase(), mkt = T.marketOf(sym);
    if (S.unfold === [S.cur.id, S.tabId, sym].join("/")) return false;      // shown on request, for this ticker
    return !!mkt && item.mk.indexOf(mkt) < 0;
  }
  function paintFold() {
    var bar = $("fold-note"), tab = curTab(), all = ((tab && tab.items) || []).filter(function (it) { return it.mk; });
    if (bar) bar.remove();
    if (!all.length) return;
    var gone = all.filter(awayCard), sym = String(symbolOf(all[0], resolveDef(all[0].backend, all[0].widgetId)) || "").toUpperCase(), here = [S.cur.id, S.tabId, sym].join("/");
    if (!gone.length && S.unfold !== here) return;
    var names = gone.map(function (it) {
      var d = resolveDef(it.backend, it.widgetId);
      return it.title || (d && d.name) || "";
    });
    if (!gone.length && all[0].mk.indexOf(T.marketOf(sym)) >= 0) return;           // unfolded, and the ticker is one they cover
    bar = el("div", { id: "fold-note", class: "fold-note" }, [
      el("span", { title: names.join("\n") }, gone.length ? gone.length + (gone.length === 1 ? " card reads" : " cards read") + " filings kept under a U.S. ticker: hidden for " + sym + ". If the company also trades in New York, enter that ticker (RY, not RY.TO)."
        : "Cards that read U.S. filings are shown; they have no data for " + sym + "."),
      el("button", { class: "btn", type: "button", onclick: function () { S.unfold = gone.length ? here : null; fold(); } }, gone.length ? "Show them" : "Hide them")]);
    $("canvas-wrap").insertBefore(bar, $("canvas"));
  }
  function fold() { paintFold(); S.grid.layout(false); checkAll(); }
  /** Scrolls to a card of this tab by its widget (a tile of the ownership summary names the card behind it). */
  T.showCard = function (widgetId) {
    var c = S.cards.find(function (x) { return x.def && x.def.widgetId === widgetId && !x.node.classList.contains("away"); });
    if (!c) return false;
    c.node.scrollIntoView({ block: "center" });
    c.node.classList.add("flash");
    setTimeout(function () { c.node.classList.remove("flash"); }, 1600);
    return true;
  };
  /** Let each card decide whether it is close enough to the viewport to load. */
  function checkAll() { S.cards.forEach(function (c) { c.check(); }); }
  function paintEmpty() {
    var e = $("empty"), tab = curTab();
    var isEmpty = !onPages() && (!tab || !tab.items.length || S.solo && !S.cards.length) && !hasAIBlocks();
    e.classList.toggle("hidden", !isEmpty);
    e.classList.toggle("desk-empty", isEmpty && onDesk());
    if (!isEmpty || onDesk() && desks.empty(e)) return;
    e.textContent = "";
    if (S.view) {
      e.append(el("h2", { role: "status" }, S.view.title), el("div", null, S.view.text));
      if (S.view.acts.length) e.appendChild(el("div", { class: "empty-acts" }, S.view.acts.map(function (a) { return el("button", { class: "btn", type: "button", onclick: a[1] }, a[0]); })));
    } else if (S.solo && tab && tab.items.length) {
      e.append(el("h2", null, "This card was removed"), el("div", null, "It is no longer on " + S.cur.name + " › " + tab.name + "."));
    } else if (!S.cur) {
      e.appendChild(el("h2", null, "Waiting for the data backends"));
      e.appendChild(el("div", null, "Dashboards appear here as soon as a backend answers."));
    } else {
      e.appendChild(el("h2", null, "This tab is empty"));
      e.appendChild(el("div", null, "Add any of the " + S.backends.reduce(function (n, b) { return n + (b.count || 0); }, 0).toLocaleString() + " data widgets."));
      e.appendChild(el("button", { class: "btn primary", type: "button", icon: "plus", onclick: function () { openLibrary(); } }, "Add widget"));
    }
  }

  async function newDashboard() {
    var name = await ask("New dashboard name", "My dashboard", "Create");
    if (!name) return;
    var d = { id: "user:" + T.newStateId(), name: name, description: "", source: "user", groups: [{ name: "Symbol", paramName: "symbol", value: "AAPL" }], tabs: [{ id: "main", name: "Main", items: [] }] };
    S.state.dashboards[d.id] = d;
    T.saveState();
    openDashboard(d.id);
  }
  T.pruneDesk = function (doc, id) {
    ["dashboards", "groups"].concat(UID_PREFS).forEach(function (k) { if (doc[k]) delete doc[k][id]; });
    if (doc.order) doc.order = doc.order.filter(function (v) { return v !== id; });
    if (doc.last && doc.last.id === id) doc.last = null;
    var pins = doc.private.wlsel || {};
    Object.keys(pins).forEach(function (k) {
      if (k.startsWith(id + ":") && !k.slice(id.length + 1).includes(":")) delete pins[k];
    });
  };
  function changedSince(tag) { return tag === writer.version() ? "" : T.stateWords.stale + " "; }
  T.deleteOwned = async function (id, list) {
    if (S.stateBroken || !await writer.settled()) return T.toast(writer.refusal(), true, 6000);
    var old = writer.accepted(), doc = cloneVal(old), p = doc.private;
    if (list) {
      if (!p.watchlists || !p.watchlists.some(function (l) { return l.id === id; })) return;
      if (p.watchlists.length < 2) return T.toast(T.stateWords.last);
      p.watchlists = p.watchlists.filter(function (l) { return l.id !== id; });
      if (p.checkpoints) delete p.checkpoints[id];
      if (p.watchlist === id) p.watchlist = p.watchlists[0].id;
      Object.keys(p.wlsel || {}).forEach(function (k) { if (p.wlsel[k] === id) delete p.wlsel[k]; });
    } else if (id.startsWith("user:")) T.pruneDesk(doc, id);
    else delete doc.dashboards[id];
    var tag = writer.version(), reset = !list && !id.startsWith("user:"), before = T.serializeState();
    var called = T.quote(list ? old.private.watchlists.find(function (l) { return l.id === id; }).name : T.names.desk(id, [old]));
    var what = reset ? "your changes to " + called : (list ? "the list " : "the dashboard ") + called;
    async function review() {
      var why = await writer.current();
      if (why) { T.toast(why, true); return false; }
      var fresh = writer.accepted(), lists = fresh.private.watchlists || [];
      var target = list ? lists.find(function (l) { return l.id === id; }) : fresh.dashboards[id];
      if (!target || (list && lists.length < 2)) {
        writer.settle(); T.toast(target ? T.stateWords.last : T.stateWords.removed);
        return !target;
      }
      var name = list ? T.quote(target.name) + " and its " + target.symbols.length + " symbols" : T.quote(T.names.desk(id, [fresh]));
      if (!await T.confirm(changedSince(tag) + (reset ? T.stateWords.discard : T.stateWords.remove) + name + "?", reset ? T.stateWords.reset : T.stateWords.del)) { writer.settle(); return false; }
      return T.deleteOwned(id, list);
    }
    if (!await writer.commit(doc, tag, "delete", review, what)) {
      return tag !== writer.version() ? review() : false;
    }
    desk.offer(what, before, JSON.stringify(doc), list ? null : [id]);
    return true;
  };
  function moreMenu() {
    if (onDesk()) return T.menu($("btn-more"), desks.menu());
    var d = S.cur, items = [{ label: "New dashboard…", onClick: newDashboard }];
    if (desk.last()) items.push({ label: T.stateWords.undo + desk.last(), onClick: desk.undo });
    var destination = T.research.active().id;
    var company = d && d.id === "d:eq-company" && d.groups.find(function (g) { return g.paramName === "symbol"; });
    if (company && company.value) items.push({ label: "Add " + company.value + " to the list", onClick: function () {
      T.research.shortlist(company.value, destination);
    } });
    items.push({ label: "Active list · " + T.research.active().name, onClick: function () {
      T.menu($("btn-more"), T.lists.all().map(function (list) {
        return { label: list.name, on: T.research.active().id === list.id,
          onClick: function () { T.research.activate(list.id); } };
      }).concat(["sep", { label: "Manage lists…", onClick: function () { T.lists.editWatchlist(T.research.active().id); } }]));
    } });
    items.push({ label: "Review list filings…", onClick: function () { T.research.review(); } });
    if (d) {
      items.push({ label: "Duplicate as my dashboard…", onClick: function () {
        ask("Name for the copy", d.name + " (mine)", "Duplicate").then(function (v) {
          if (!v) return;
          var c = JSON.parse(JSON.stringify(d));
          c.id = "user:" + T.newStateId(); c.name = v; c.source = "user"; delete c.section; delete c.rev;
          delete c.mode; delete c.overrides; delete c.edited; delete c.hiddenTabs; delete c.renamed;
          S.state.dashboards[c.id] = c;
          ["groups"].concat(UID_PREFS).forEach(function (k) {
            var bag = S.state[k]; if (bag && bag[d.id]) bag[c.id] = cloneVal(bag[d.id]);
          });
          T.saveState(); openDashboard(c.id, S.tabId);
        });
      } });
      var open = curTab(), address = open && routes.address();
      if (address) items.push("sep", { label: "Open this page in a new window", onClick: function () { T.popOut(S.solo); } });
      if (address && address !== "#/own") items.push({ label: "Copy the address of this page", onClick: function () { T.copyText(location.origin + location.pathname + address, "Address"); } });
      items.push("sep", { label: "Add tab…", onClick: addTab });
      if (open) items = items.concat(tabItems(open));
      items.push("sep");
      items.push({ label: "Browse all data in this area…", onClick: function () { openLibrary(d.section); } });
      if (d.source === "user") {
        items.push({ label: "Rename dashboard…", onClick: renameDashboard });
        items.push("sep");
        items.push({ label: "Delete dashboard", danger: true, onClick: function () {
          confirmBox('Delete dashboard "' + d.name + '"? Its cards, saved selections and pins will be removed.').then(function (ok) {
            if (!ok) return;
            if (S.cur === d) T.deleteOwned(d.id);
          });
        } });
      } else if (S.state.dashboards[d.id]) {
        items.push("sep");
        items.push({ label: "Reset to default layout", danger: true, onClick: function () {
          confirmBox('Discard your changes to "' + d.name + '" and restore the default layout?', "Reset").then(function (ok) {
            if (!ok) return;
            if (S.cur === d) T.deleteOwned(d.id);
          });
        } });
      }
    }
    items.push("sep", { label: "Save, back up, restore…", onClick: function () { openSettings("data"); } });
    // a narrow bar leaves out Restart and Stop: they are here then (the demo page has neither)
    if ($("btn-stop") && !$("btn-stop").offsetParent) {
      items.push("sep");
      items.push({ label: "Restart the data services", onClick: restartServices });
      items.push({ label: "Stop Libre Terminal…", onClick: stopTerminal });
    }
    T.menu($("btn-more"), items);
  }
  function download(suffix, data) {
    if (writer.pending() || S.stateBroken) { T.toast(T.stateWords.finish, true); return; }
    T.download(T.product.toLowerCase().replace(/[^a-z0-9]+/g, "-") + suffix, JSON.stringify(data), "application/json");
  }
  function exportLayouts() { download("-layouts.json", T.portableLayouts()); }
  function openSettings(pane, key) { T.settings.open(pane, key ? { key: key } : null); }
  function backUp() {
    confirmBox("This unencrypted file contains your lists, peers, recent searches, notes and review checkpoint. Keep it private.", "Download private backup")
      .then(function (ok) { if (ok) download("-private.json", T.privateBackup()); });
  }
  T.settings.page({
    restart: function () { restartServices(); }, stop: function () { stopTerminal(); }, export: exportLayouts, import: importLayouts, backup: backUp,
    snapshots: function () { restore.choose(); }, earlier: function () { return !!writer.version(); }, status: function () { openDashboard(STATUS[0], STATUS[1]); },
    services: function () {
      return S.backends.filter(function (b) { return b.url; }).map(function (b) {
        return { name: b.name, said: b.up ? "Running, " + b.count + " widgets" : startsNow(b) ? (b.service === "restarting" ? "Restarting" : "Starting") : b.up === false ? "Not answering" + (b.serviceWhy ? ": " + b.serviceWhy : "") : "Not asked yet" };
      });
    }
  });
  function renameDashboard() {
    var d = S.cur;
    if (onDesk()) return desks.rename();
    if (!d || d.source !== "user") return;
    ask("Rename dashboard", d.name, "Rename").then(function (v) { if (v && S.cur !== d) return T.toast(T.stateWords.away); if (v) { S.cur.name = v; $("dash-title").textContent = v; touch(); } });
  }

  // ---------- widget library ----------
  function buildLib() {
    if (!S.epIndex) buildIndex();
    var out = [];
    S.backends.forEach(function (b) {
      var defs = S.widgets[b.id] || {};
      Object.keys(defs).forEach(function (id) {
        var d = defs[id];
        var from = [].concat(d.source || []), src = from.join(" · "), place = S.placeOf[tableId(b.id, id)];
        var area = place ? place.area : S.areaOf[epKey(b.id, d).replace("#chart", "")] || null;
        out.push({ b: b, d: d, src: src, by: T.shortSource(T.sourceLabel(from)), at: place ? place.n : 1e6, area: area, hay: [d.name, d.category, d.subCategory, src, id, area ? area.text : "", d.description].join(" ").toLowerCase(), name: (d.name || id).toLowerCase() });
      });
    });
    out.sort(function (x, y) { return x.name.localeCompare(y.name); });
    return out;
  }
  function addWidget(entry) {
    if (!S.cur) return;
    var tab = curTab(), d = entry.d;
    if (onDesk()) return desks.add(d.widgetId, entry.b.id, { w: Math.min(40, (d.gridData && d.gridData.w) || 20), h: Math.min(30, (d.gridData && d.gridData.h) || 14) });
    var item = { uid: "w" + T.newStateId(), widgetId: d.widgetId, backend: entry.b.id, x: 0, y: S.grid.bottom(), w: Math.min(40, (d.gridData && d.gridData.w) || 20), h: Math.min(30, (d.gridData && d.gridData.h) || 14), params: {}, groups: [] };
    S.cur.groups.forEach(function (g) {
      if (item.groups.some(function (n) { return S.cur.groups.some(function (o) { return o.name === n && o.paramName === g.paramName; }); })) return;
      if (d.params.some(function (p) { return p.paramName === g.paramName && p.show !== false; })) item.groups.push(g.name);
    });
    tab.items.push(item);
    var card = makeCard(item);
    S.cards.push(card);
    S.grid.add(item, card.node, card.head, card.resize);
    S.grid.layout(true);
    touch(); paintGroups(); paintEmpty();
    card.node.scrollIntoView({ block: "center" });
    checkAll();
    T.whenSaved("Added “" + d.name + "”");
  }
  function openLibrary(sectionId) {
    if (!S.cur || S.solo) return T.toast("Open a page first: a widget is added to the page you see.");
    if (!S.lib) S.lib = buildLib();
    var be = "", type = "", area = typeof sectionId === "string" && sectionId !== "sources" ? sectionId : "", total = 0;
    var input = el("input", { type: "search", placeholder: "Search " + S.lib.length.toLocaleString() + " widgets: income statement, yield curve, CDS, CPI, options…", autocomplete: "off" });
    var chips = el("div", { class: "chips" }), areas = el("div", { class: "lib-areas", role: "group", "aria-label": "Area" }), list = el("div", { class: "lib-list" }), foot = el("div", { class: "modal-foot", role: "status" });
    var box = el("div", { class: "modal lib" }, [T.modalTitle("Add widget", function () { m.close(); }), el("div", { class: "modal-head" }, [input, chips]), el("div", { class: "lib-body" }, [areas, list]), foot]);
    var m = T.modal(box, null, "Add a widget");
    /** One choice out of a few: the button pressed is drawn again, so the keyboard goes on from it. */
    function pick(label, cls, on, fn) {
      return el("button", { class: cls + (on ? " on" : ""), type: "button", "aria-pressed": String(on), onclick: fn }, label);
    }
    function seg(name, options, cur, fn) {
      return el("div", { class: "seg", role: "group", "aria-label": name }, options.map(function (o) { return pick(o[1], "", o[0] === cur, function () { fn(o[0]); draw(); }); }));
    }
    function drawChips() {
      T.keepFocus(areas, function () {
        areas.textContent = "";
        [{ id: "", name: "All areas" }].concat(S.sections.filter(function (s) { return s.id !== "sources"; })).forEach(function (s) {
          areas.appendChild(pick(s.name, "lib-area", area === s.id, function () { area = s.id; draw(); list.scrollTop = 0; }));
        });
      });
      T.keepFocus(chips, function () {
        chips.textContent = "";
        chips.appendChild(seg("Type", [["", "Any type"], ["table", "Tables"], ["chart", "Charts"], ["newsfeed", "News"], ["markdown", "Text"], ["multi_file_viewer", "Documents"], ["iframe", "Interactive"]], type, function (v) { type = v; }));
        chips.appendChild(seg("Source", [["", "All sources"]].concat(S.backends.filter(function (b) { return b.up; }).map(function (b) { return [b.id, b.name]; })), be, function (v) { be = v; }));
      });
    }
    /** The widgets the three filters let through, best first for the words in the box. */
    function find() {
      var rows = T.search.widgets(S.lib.filter(function (e) {
        return !(be && e.b.id !== be) && !(area && (!e.area || e.area.section !== area)) && !(type && e.d.type !== type && !(type === "iframe" && e.d.type === "html"));
      }), input.value);
      if (area && !input.value.trim()) rows.sort(function (a, b) { return a.entry.area.text.localeCompare(b.entry.area.text) || a.label.localeCompare(b.label); });
      total = rows.length; rows = rows.slice(0, 250);
      return { rows: rows, first: rows[0] && input.value.trim() ? rows[0].key : null, hint: "", ask: null };      // an empty box adds nothing
    }
    function row(r) {
      var e = r.entry;
      return [el("span", { class: "nm" }, e.d.name),
        el("span", { class: "tg" }, [el("span", { class: "tag" }, e.d.type === "multi_file_viewer" ? "docs" : e.d.type), e.src ? el("span", { class: "tag", title: e.src }, e.by) : null, e.b.id === "v4" ? el("span", { class: "tag be-v4" }, "legacy") : null]),
        el("span", { class: "ds" }, [e.area ? el("b", { class: "area" }, e.area.text) : null, (e.area ? " · " : "") + (e.d.description || [e.d.category, e.d.subCategory].filter(Boolean).join(" › "))])];
    }
    var M = T.picker(input, {
      find: find, list: list, foot: foot, item: "lib-item", row: row, name: "Widgets",
      line: function (m) {
        var on = m.rows.find(function (r) { return r.key === m.key; });
        var twin = on && m.rows.some(function (r) { return r !== on && r.label === on.label; });
        return total.toLocaleString() + " matching widgets" + (total > 250 ? ", the first 250 are listed" : "") + (!total ? ": try fewer words or another source" : on ? " · Enter adds “" + on.label + "”" + (twin && on.entry.src ? " from " + on.entry.src : "") + " to " + S.cur.name + " › " + curTab().name : " · choose with ↑ ↓") + " · Esc closes";
      },
      run: function (r) { m.close(); addWidget(r.entry); }
    });
    /** After a filter: the card chosen by hand stays chosen while it is on show, and is never swapped for another. */
    function draw() {
      drawChips();
      if (M.byHand()) M.replace(find().rows); else M.again();
    }
    input.addEventListener("input", function () { list.scrollTop = 0; });
    drawChips(); M.type("");
    input.focus();
  }

  T.openDashboard = openDashboard;
  T.openLibrary = openLibrary;
  // read-only helpers for the Analyst Workspace (ai.js), which never reaches into this file's closures
  T.resolveDef = resolveDef;
  T.backendDown = backendDown;
  /** Live cards on the active tab for card-level AI chat tagging. No keys, no writes. */
  var CTX_SECRET = /key|token|secret|pass(word)?|auth|watchlist|reviewed|checkpoint|portfolio|private|notes/i;
  function cleanCtxParams(src) {
    var p = {};
    Object.keys(src || {}).forEach(function (k) {
      var v = src[k];
      if (RESERVED.indexOf(k) >= 0 || CTX_SECRET.test(k) || v == null || v === "" || (typeof v === "object" && !Array.isArray(v))) return;
      p[k] = Array.isArray(v) ? v.slice(0, 10).map(String) : String(v).slice(0, 80);
    });
    return p;
  }
  function ctxViewOf(def) {
    var ep = def && typeof def.endpoint === "string" ? def.endpoint : "";
    return ep.indexOf("/x/") === 0 ? ep.slice(3).split("?")[0].replace(/^\/|\/$/g, "") : "";
  }
  function liveCardSpecs(withNode) {
    return S.cards.filter(function (c) { return !c.item.block; }).map(function (c) {
      var it = c.item || {}, def = c.def || resolveDef(it.backend, it.widgetId);
      var src = c.effParams ? c.effParams() : it.params || {};
      // Research preferences and custom samples stay local. Only the Company ticker is shared.
      var listCard = it.widgetId === "x_watchlist" || (def && def.symbolList === "watchlist");
      if (listCard || it.widgetId === "x_market_scatter") src = {};
      if (it.widgetId === "x_comps" || it.widgetId === "x_peer_risk" || (def && def.symbolList === "peers")) src = { symbol: src.symbol };
      if (it.widgetId === "x_fundamental_chart") src = { symbol: src.symbol };
      var t = c.node && c.node.querySelector ? c.node.querySelector(".w-title") : null;
      var spec = {
        uid: it.uid,
        title: listCard ? "Watchlist" : t ? t.textContent : it.title || (def && def.name) || "",
        widgetId: it.widgetId,
        backend: it.backend,
        view: ctxViewOf(def),
        params: cleanCtxParams(src)
      };
      if (withNode) spec.node = c.node;
      return spec;
    });
  }
  T.getContextTargets = function () {
    if (!S.cur) return { dashboard: null, tab: null, cards: [] };
    var tab = curTab();
    return {
      dashboard: { id: S.cur.id, name: S.cur.name },
      tab: tab ? { id: tab.id, name: tab.name || tab.id } : null,
      cards: liveCardSpecs(true)
    };
  };
  /** What is on screen (or on specific tagged cards), for an analyst question. No keys, no writes. */
  T.getScreenContext = function (opts) {
    var mode = opts && opts.mode === "cards" ? "cards" : "screen";
    if (!S.cur) return { mode: mode, dashboard: null, tab: "", params: {}, cards: [] };
    var tab = curTab();
    function groupParamsFor(tabObj) {
      var out = {};
      (S.cur.groups || []).forEach(function (g) {
        if (!g || !g.paramName || RESERVED.indexOf(g.paramName) >= 0 || CTX_SECRET.test(g.paramName) || g.value == null || g.value === "") return;
        if (!tabObj || (tabObj.items || []).some(function (it) { return (it.groups || []).indexOf(g.name) >= 0; })) out[g.paramName] = String(g.value).slice(0, 80);
      });
      return out;
    }
    var specs = liveCardSpecs(false);
    if (mode === "cards" && Array.isArray(opts.cardIds)) {
      var byUid = {}, seen = {}, picked = [];
      specs.forEach(function (s) { if (s.uid) byUid[s.uid] = s; });
      opts.cardIds.forEach(function (uid) {
        if (uid && byUid[uid] && !seen[uid]) { seen[uid] = true; picked.push(byUid[uid]); }
      });
      return { mode: "cards", dashboard: S.cur.name, tab: tab ? tab.name : "", params: groupParamsFor(tab), cards: picked };
    }
    return { mode: "screen", dashboard: S.cur.name, tab: tab ? tab.name : "", params: groupParamsFor(tab), cards: specs };
  };
  /** Reflow the grid and charts when a side panel (like AI Chat) changes #main's width. */
  T.relayout = function () {
    if (S.grid && S.grid.layout) S.grid.layout(false);
    try { window.dispatchEvent(new Event("resize")); } catch (e) { /* headless */ }
  };
  /** ai.js on demand (memoized): the drawer, workspace, saved blocks and Settings modal live there. */
  var aiLoad = null;
  T.loadAI = function () {
    if (T.ai && T.aiBlocks) return Promise.resolve(T.ai);
    if (aiLoad) return aiLoad;
    var version = T.version ? "?v=" + encodeURIComponent(T.version) : "", files = ["ai_evidence.js", "ai.js", "ai_blocks.js"];
    aiLoad = Promise.all(files.map(function (name) {               // fetched together, run in this order
      return new Promise(function (resolve, reject) {
        var s = document.createElement("script");
        s.src = "/static/" + name + version; s.async = false; s.onload = resolve;
        s.onerror = function () { s.remove(); reject(new Error(name + " could not be loaded")); };
        document.head.appendChild(s);
      });
    })).then(function () { if (T.ai && T.aiBlocks) return T.ai; throw new Error("The AI part loaded incompletely"); }).catch(function (e) { aiLoad = null; throw e; });
    return aiLoad;
  };
  function withAI(fn) {
    T.loadAI().then(fn, function () { T.toast("The AI panel could not be loaded. Restart the terminal and try again."); });
  }
  T.previewInitial = function (search) {
    if (!new URLSearchParams(search).has("goto")) return T.openInitialView(search);
    onlyShow(function () { T.openInitialView(search); });
  };
  T.openInitialView = function (search) {
    var entry = T.parseGotoSearch(search);
    if (entry && S.generated.some(function (d) { return d.id === entry.dash; })) goTo(entry);
    else openDefault(new URLSearchParams(search).has("goto"));
  };
  function showCard(card) {
    card.node.scrollIntoView({ block: "center" });
    checkAll();
    card.node.classList.add("flash");
    setTimeout(function () { card.node.classList.remove("flash"); }, 1800);
  }
  /** The card in a tab that is the shipped card `src`: same id and same widget/preset, else the same widget/preset. */
  T.findCardFor = function (items, src, uid) {
    if (!src.widgetId) return items.filter(function (it) { return it.uid === uid; })[0] || null;
    var s = cardSig(src), same = items.filter(function (it) { return cardSig(it) === s; });
    var hit = same.filter(function (it) { return it.uid === uid; })[0] || same[0];
    if (hit) return hit;
    // a library card the owner switched to another choice is still that library card
    return src.choices ? items.filter(function (it) { return it.uid === uid && it.choices; })[0] || null : null;
  };
  // ---------- boot ----------
  var restartRuns = null;
  /** Restart the data services. True once they answer and the cards were asked again; one restart at a time. */
  function restartServices() {
    if (!restartRuns) {
      restartRuns = restartNow().catch(function () { return false; }).then(function (ok) { restartRuns = null; document.dispatchEvent(new CustomEvent("keys")); return ok; });
      document.dispatchEvent(new CustomEvent("keys"));                  // cards that wait for a key say that it is under way
    }
    return restartRuns;
  }
  async function restartNow() {
    S.restarting = true;
    var btn = $("btn-restart");
    if (btn) { btn.classList.add("busy"); btn.disabled = true; btn.querySelector(".lbl").textContent = "Restarting…"; }      // lt-allow: as before, only while the service is asked; it comes back when that fails
    function restoreBtn() {
      S.restarting = false;
      if (btn) { btn.classList.remove("busy"); btn.disabled = false; btn.querySelector(".lbl").textContent = "Restart"; }
    }
    if (T.clearAllCaches) T.clearAllCaches();
    T.toast("Restarting data services…");
    var active = S.backends.filter(function (b) { return b.id !== "x" && b.url; });
    active.forEach(function (b) { stopWatchBackend(b); b.up = false; b.service = "restarting"; });
    paintStatus();
    try {
      var res = await T.request("/api/services/restart", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ target: "backends" })
      });
      var j = await res.json().catch(function () { return {}; }) || {};
      if (!res.ok) throw T.httpError(res.status, JSON.stringify(j));
      var seq = j.restart_seq || 0;
      var deadline = Date.now() + 90000;
      var started = Date.now();
      var lastInfo = null;
      var completed = false;
      while (Date.now() < deadline) {
        await new Promise(function (r) { setTimeout(r, 1500); });
        var sr = await fetchT("/api/services", 4000).catch(function () { return null; });
        var sj = sr && sr.ok ? await sr.json().catch(function () { return null; }) : null;
        if (!sj) continue;
        lastInfo = sj;
        var done = sj.restart && !sj.restart.restarting && (!seq || sj.restart.seq >= seq);
        var fallbackReady = !sj.restart && (Date.now() - started >= 3000) && sj.v5 && sj.v5.reachable;
        if (done || fallbackReady) { completed = true; break; }
      }
      if (lastInfo && lastInfo.restart && lastInfo.restart.last_ok === false) {
        restoreBtn();
        T.toast("Restart failed: " + (lastInfo.restart.error || "check local/logs"), true);
        active.forEach(function (b) {
          takeService(b, lastInfo[b.id]);
          if (b.service === "running" || b.service === "restarting") b.service = "stopped";
          watchBackend(b);
        });
        paintStatus();
        return false;
      }
      var failedBackends = [];
      var loadedFresh = {};
      await Promise.all(active.map(async function (b) {
        var ok = await fetchT(b.url + "/", 4000).then(function (r) { return r.ok || r.status < 500; }, function () { return false; });
        if (!ok) {
          b.up = false;
          b.service = "offline";
          failedBackends.push(b);
          return;
        }
        b.service = "running";
        var hadDefs = !!(S.widgets[b.id] && Object.keys(S.widgets[b.id]).length);
        if (!hadDefs) {
          await loadBackend(b);
          if (b.up) { loadedFresh[b.id] = true; }
          else { b.service = "offline"; failedBackends.push(b); }
        } else {
          b.up = true;
        }
      }));
      // which keys the new process took in; a service that has only just come up may answer that a moment later
      for (var ask = 0; T.keys.list() && ask < 6 && (!ask || T.keys.waits().length); ask++) {
        if (ask) await new Promise(function (r) { setTimeout(r, 700); });
        await T.keys.load().catch(function () { /* the cards ask for themselves */ });      // lt-allow: the same question again, or the card's own
      }
      restoreBtn();
      failedBackends.forEach(watchBackend);
      paintStatus();
      if (failedBackends.length) {
        T.toast(completed
          ? "Some data services are still offline — waiting for them to come back"
          : "Restart timed out — waiting for data services to come back", true);
        if (failedBackends.length < active.length) {
          S.cards.slice().forEach(function (c) {
            if (!c.missing && !loadedFresh[c.backend]) c.refresh(true);
          });
        }
        return false;
      }
      if (!completed) {
        T.toast("Restart status check timed out — data services are responding, reloading widgets", true);
      } else {
        T.toast("Data services restarted — reloading widgets");
      }
      S.cards.slice().forEach(function (c) {
        if (!c.missing && !loadedFresh[c.backend]) c.refresh(true);
      });
      return true;
    } catch (e) {
      restoreBtn();
      T.toast("Restart failed: " + T.userText(e, { source: "The terminal" }) + " Details are in local/logs.", true);
      active.forEach(function (b) { b.up = false; b.service = "offline"; watchBackend(b); });
      paintStatus();
      return false;
    }
  }
  T.restartServices = restartServices;

  /** Stop the whole terminal (data services and the page's server), like Stop.cmd. The layout is saved first. */
  async function stopTerminal(agreed) {
    if (S.stopping) return;
    var go = agreed === true || await T.confirm("Stop Libre Terminal? The data services and this page stop. Start it again from the Start menu, " +
      "the Desktop icon or Start.cmd.", "Stop");
    if (!go) return;
    S.stopping = true;
    var btn = $("btn-stop");
    if (btn) { btn.disabled = true; btn.querySelector(".lbl").textContent = "Stopping…"; }      // lt-allow: as before, only while the service is asked; it comes back when that fails
    T.toast("Stopping Libre Terminal…");                     // the button is in the ... menu on a narrow bar
    if ((!await writer.flush() || writer.pending()) && !await T.confirm("Your last changes are not saved yet. The bar at the top says why. Stop anyway?", "Stop anyway")) {
      S.stopping = false;
      if (btn) { btn.disabled = false; btn.querySelector(".lbl").textContent = "Stop"; }
      return;
    }
    try {
      var res = await T.request("/api/services/stop", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      if (!res.ok) throw T.httpError(res.status, await res.text().catch(function () { return ""; }));
    } catch (e) {
      S.stopping = false;
      if (btn) { btn.disabled = false; btn.querySelector(".lbl").textContent = "Stop"; }
      T.toast("Stop failed: " + T.userText(e, { source: "The terminal" }) + " Use Stop Libre Terminal in the Start menu (or Stop.cmd).", true);
      return;
    }
    S.backends.forEach(function (b) { stopWatchBackend(b); });
    var screen = el("div", { class: "stopped-screen", role: "status" }, [
      el("div", { class: "stopped-box" }, [
        el("h2", null, "Libre Terminal has stopped"),
        el("p", null, "The data services and this page are shut down. You can close this tab."),
        el("p", { class: "muted" }, "To start again, use Libre Terminal in the Start menu, the Desktop icon or Start.cmd.")])]);
    document.body.appendChild(screen);
  }
  T.stopTerminal = stopTerminal;

  /** The top bar drops labels by its own width, not the window's: the sidebar and a docked chat take room from it too. */
  function fitTopbar() {
    var bar = $("topbar");
    if (!bar || !window.ResizeObserver) return;
    var steps = ["tb-l", "tb-m", "tb-s"];
    function fit() {
      var w = bar.clientWidth, step = w < 1080 ? 3 : w < 1580 ? 2 : w < 1880 ? 1 : 0;
      if (!w) return;
      function set() { steps.forEach(function (c, i) { bar.classList.toggle(c, i < step); }); }
      set();
      // a long report name, a second group or the Back button: one step further than the width alone asks for
      while (step < 3 && bar.scrollWidth > bar.clientWidth) { step++; set(); }
    }
    // #main has the bar's width, and its own size never follows from what fit() does; a group can take its full name later
    new ResizeObserver(fit).observe($("main"));
    new ResizeObserver(function () { requestAnimationFrame(fit); }).observe($("groups"));
    T.fitTopbar = fit;
    fit();
  }

  async function boot() {
    S.grid = T.grid($("canvas"), $("canvas-wrap"), { away: awayCard, onChange: function (moved) { touch(moved); checkAll(); } });
    var lazy = T.debounce(checkAll, 80);
    $("canvas-wrap").addEventListener("scroll", lazy, { passive: true });
    window.addEventListener("resize", lazy);
    fitTopbar();
    $("btn-add").addEventListener("click", function () { openLibrary(); });
    $("btn-refresh").addEventListener("click", function () { S.cards.forEach(function (c) { c.refresh(true); }); T.toast("Reloading " + S.cards.length + " widgets"); });
    var rstBtn = $("btn-restart");
    if (rstBtn) rstBtn.addEventListener("click", restartServices);
    var stopBtn = $("btn-stop");
    if (stopBtn) stopBtn.addEventListener("click", stopTerminal);
    $("btn-more").addEventListener("click", moreMenu);
    initGoto();
    T.lists.changed = function () {
      S.cards.forEach(function (c) {
        if (!c.def) return;
        if (c.listsChanged) c.listsChanged();
      });
    };
    $("dash-filter").addEventListener("input", paintSidebar);
    $("dash-title").addEventListener("dblclick", renameDashboard);
    $("btn-collapse").addEventListener("click", function () { $("sidebar").classList.add("collapsed"); $("btn-expand").classList.remove("hidden"); });
    $("btn-expand").addEventListener("click", function () { $("sidebar").classList.remove("collapsed"); $("btn-expand").classList.add("hidden"); });
    $("btn-help").addEventListener("click", function () { openSettings("help"); });
    var tell = $("side-report"); if (tell) tell.addEventListener("click", function () { T.report(); });
    var aiBtn = $("btn-ai"), keysBtn = $("btn-keys");          // not in the static demo page
    if (aiBtn) aiBtn.addEventListener("click", function () { withAI(function (ai) { ai.toggleDrawer(); }); });
    if (keysBtn) keysBtn.addEventListener("click", function () { openSettings("keys"); });
    // one table: what stands in the list (Settings › Help) is what the keys do
    T.shortcut("Anywhere", ["/", "mod+g"], "Search: companies, pages, cards, actions", function () { $("goto").focus(); $("goto").select(); });
    T.shortcut("Anywhere", "mod+k", "Add a widget", function () { openLibrary(); });
    if (aiBtn) T.shortcut("Anywhere", "mod+shift+a", "Open or close the AI chat", function () { withAI(function (ai) { ai.toggleDrawer(); }); });
    T.shortcut("Anywhere", "?", "This list", function () { openSettings("help"); });
    T.shortcut("Anywhere", "Esc", "Close what is on top: a list, a dialog, a maximized card");
    T.shortcut("Anywhere", "mod+z", "Bring back what was just deleted, as long as Undo is on offer");
    T.shortcut("On a page", "s", "To the Symbol box", function () {
      var box = document.querySelector('#groups input[data-group-param="symbol"]');
      if (box) { box.focus(); box.select(); } else T.toast("This page has no Symbol box");
    });
    [["[", -1, "Tab to the left"], ["]", 1, "Tab to the right"]].forEach(function (k) {
      T.shortcut("On a page", k[0], k[2], function () {
        var ts = S.cur ? S.cur.tabs : [], i = ts.findIndex(function (t) { return t.id === S.tabId; });
        if (ts.length > 1) openTab(ts[(i + k[1] + ts.length) % ts.length].id);
      });
    });
    T.shortcut("In lists and tables", ["↑", "↓"], "Choose a row; the names in a table are one stop for Tab");
    T.shortcut("In lists and tables", "Enter", "Open what is highlighted");
    T.shortcut("With the mouse", "Double-click", "A card's head: maximize. A tab: rename");
    T.shortcut("With the mouse", "Right-click", "A tab: rename, delete");
    ["pointerdown", "keydown"].forEach(function (kind) {
      window.addEventListener(kind, function (e) {
        if (["Shift", "Control", "Alt", "Meta"].indexOf(e.key) < 0) document.documentElement.classList.toggle("by-pointer", kind === "pointerdown");
      }, true);
    });
    document.addEventListener("keydown", function (e) {
      var mx = e.key === "Escape" && !document.querySelector(".modal-bg") && document.querySelector(".w.max");
      if (mx) { mx.classList.remove("max"); S.grid.layout(false); checkAll(); }
    });
    // narrow windows: the sidebar folds away below 1200 px (the » button brings it back); the grid reflows (grid.js)
    var wasNarrow = null;
    function fitSidebar() {
      var narrow = window.innerWidth < 1200 && !onDesk();
      if (narrow === wasNarrow) return;
      wasNarrow = narrow;
      $("sidebar").classList.toggle("collapsed", narrow);
      $("btn-expand").classList.toggle("hidden", !narrow);
    }
    fitSidebar();
    window.addEventListener("resize", T.debounce(fitSidebar, 150));
    try {
      var resps = await Promise.all([T.request("/api/config"), T.patient("/api/state", {}, heldAtStart, Infinity), T.request("/api/dashboards", { timeout: 60000 })]);
      S.recovery = null;
      var cfgr = resps[0], sr = resps[1].response, gr = resps[2];
      var parsed = await Promise.all([
        cfgr.json(),
        resps[1].answer,
        gr.json().catch(function () { return {}; })
      ]);
      var cfg = parsed[0], st = parsed[1], gen = parsed[2];
      T.version = cfg.version || "";
      T.setBudgets(cfg.budgets);
      if (cfg.product) T.product = cfg.product;
      paintProduct();
      S.backends = cfg.backends;
      S.backends.forEach(function (b) { S.byId[b.id] = b; });
      window.addEventListener("message", function (event) {
        var d = event && event.data;
        if (!d || (d.type !== "terminal:screen" && d.type !== "openbb:widget-params:update")) return;
        var okOrigin = event.origin === window.location.origin || S.backends.some(function (b) {
          if (!b.url) return false;
          try { return new URL(b.url).origin === event.origin; } catch (e) { return false; }
        });
        if (!okOrigin || !S.cur || !Array.isArray(S.cur.groups)) return;
        var owner = S.cards.find(function (c) { return c.ownsFrame && c.ownsFrame(event.source, event.origin); });
        if (!owner) return;
        if (d.type === "terminal:screen") {
          if (owner.item.widgetId === "yfinance_screener_builder_obb" && event.ports[0])
            event.ports[0].postMessage(T.screenId(S.cur.id, owner.item.uid));
          return;
        }
        if (!d.params || typeof d.params.symbol !== "string") return;
        var sym = d.params.symbol.trim().toUpperCase();
        if (!/^[A-Z0-9^][A-Z0-9.=^-]{0,30}(:US)?$/.test(sym)) return;
        if (T.discoveryFrame(owner.item.widgetId)) {
          var ref = T.entities.resolve("symbol", sym, { exchange: d.params.exchange }, owner.item);
          if (!ref) return;
          if (/^tmx_/.test(owner.item.widgetId) && !ref.venue && !/:US$/.test(sym)) {
            T.toast("No verified TMX venue. Select the listing in search."); return;
          }
          var destination = T.research.active().id;
          T.menu(owner.node.querySelector(".w-tools") || owner.node, [
            { label: "Open " + ref.id + " · " + T.sec.where(ref.id), onClick: function () { T.openSecurity(ref.id, null, null, ref); } },
            { label: "★ Watchlist · " + ref.id, onClick: function () { T.research.shortlist(ref.id, destination); } }
          ]);
          return;
        }
        var tab = curTab();
        var g = S.cur.groups.filter(function (x) { return x.paramName === "symbol" && tab && tab.items.some(function (it) { return (it.groups || []).indexOf(x.name) >= 0; }); })[0]
          || S.cur.groups.filter(function (x) { return x.paramName === "symbol"; })[0];
        if (sym && g && g.value !== sym) setGroup(g, sym, event.source);
      });
      var baseToken = null, draft = null;
      if (!sr.ok) { stateUnusable(st && st.detail, st && st.repair && restore.lost(st, sr.headers.get("X-State-Base"))); }                                  // 503: unreadable, nothing restored
      else if (plainObj(st)) S.state = Object.assign({ v: 4, dashboards: {}, last: null }, st);
      if (sr.ok && plainObj(st)) {
        baseToken = sr.headers.get("X-State-Base");
        draft = sets.kept(baseToken, gen, gr.headers.get("X-Dashboards"));                              // changes from before a reload that are not saved yet
        if (draft) S.state = draft.doc;
        if (baseToken) scopeLastKey(baseToken);
      }
      T.migratePrivateState(S.state);
      var restored = sr.headers.get("X-State-Notice");
      if (restored) { try { notice(decodeURIComponent(restored)); } catch (e) { /* malformed header */ } }
      S.state.ui = S.state.ui || {}; S.state.ui.collapsed = S.state.ui.collapsed || {};
      if (T.appearance) T.appearance.restore();
      if (!gr.ok) notice(S.noSet = (gen && gen.detail) || "The built-in dashboards could not be loaded.");
      sets.show(gen, gr.ok && gr.headers.get("X-Dashboards") || "missing", gr.headers.get("ETag"));
      T.colSpec = function (wid) { return S.columns[wid] || null; };
      T.titleOf = function (wid) { return S.titles[wid] || null; };     // plain-language card names (build_dashboards TITLES)
      if (!S.stateBroken) {
        S.state = cloneVal(S.state);
        writer.start(draft ? draft.base : S.state, draft ? draft.token : baseToken);
      }
    } catch (e) {
      $("banner").classList.remove("hidden");
      $("banner").textContent = "The terminal UI server is not reachable. Restart it with Start.cmd (or start.sh).";
      return;
    }
    function safely(fn) {
      try { fn(); return true; } catch (e) {
        // A saved layout this page cannot use must not leave a blank page: show the defaults, and do not save over the file.
        if (S.stateBroken) throw e;
        if (window.console) console.error(e);
        S.state = { v: 4, dashboards: {}, last: null, ui: { collapsed: {} }, groups: {}, libsel: {} };
        S.cur = null;
        stateUnusable("Your saved layout could not be used by this page (local/state/state.json is untouched; daily copies: state.YYYYMMDD.bak.json in the same folder).");
        fn();
        return false;
      }
    }
    safely(function () {
      if (S.stateBroken) return;
      if (S.dashboardsShown === "built") { if (migrateSaved(S.state)) T.saveState(); } else sets.prepare(S.state);
      if (draft) T.saveState();
    });
    // The page is drawn at once from the dashboards; the terminal's own views (this server) come first, and each data
    // backend fills its cards as soon as it answers (status per backend in the sidebar). Remote backends start loading
    // concurrently and are given a bounded grace window so initial views/charts do not flash "starting" before opening.
    safely(function () { paintStatus(); paintSidebar(); paintEmpty(); });
    var local = S.backends.filter(function (b) { return !b.url; });
    var remote = S.backends.filter(function (b) { return b.url; });
    var remoteP = Promise.all(remote.map(loadBackend));
    await Promise.all(local.map(loadBackend));
    if (remote.length) {
      await Promise.race([
        remoteP,
        new Promise(function (r) { setTimeout(r, 4000); })
      ]);
    }
    S.booted = true;
    safely(function () { paintSidebar(); if (!routes.begin(window.location.search)) T.previewInitial(window.location.search); pollWarmStatus(); });
    T.newerDashboards = sets.look;
    sets.look();
    if (desks && $("btn-ai")) desks.load();
    watchReturn();
  }
  T.bootReady = boot();
})(window.T);
