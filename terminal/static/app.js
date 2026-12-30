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
    document.title = T.product;
    $("brand-name").textContent = T.product;
    if (T.version) $("brand-name").title = "v" + T.version;
  }

  var S = {
    backends: [], byId: {}, widgets: {},
    sections: [], generated: [], sourceApps: [], concepts: {}, conceptIx: null,
    state: { v: 4, dashboards: {}, last: null, ui: { collapsed: {} } },
    cur: null, tabId: null, cards: [], grid: null, lib: null, epIndex: null, areaOf: null
  };
  T.S = S;

  // ---------- small dialogs ----------
  function dialog(title, body, okLabel, danger, getValue) {
    return new Promise(function (resolve) {
      var done = false, m;
      function finish(v) { if (done) return; done = true; m.close(); resolve(v); }
      var box = el("div", { class: "modal", style: { width: "min(420px, 92vw)" } }, [
        el("div", { class: "modal-head" }, [typeof title === "string" ? el("b", null, title) : title, body]),
        el("div", { style: { display: "flex", gap: "8px", justifyContent: "flex-end", padding: "10px 14px" } }, [
          el("button", { class: "btn", type: "button", onclick: function () { finish(null); } }, "Cancel"),
          el("button", { class: "btn " + (danger ? "danger" : "primary"), type: "button", onclick: function () { finish(getValue()); } }, okLabel)
        ])
      ]);
      m = T.modal(box, function () { if (!done) { done = true; resolve(null); } }, typeof title === "string" ? title : "");
      if (body && body.tagName === "INPUT") {
        if (typeof title === "string" && !body.hasAttribute("aria-label")) body.setAttribute("aria-label", title);
        body.addEventListener("keydown", function (e) { if (e.key === "Enter") finish(getValue()); });
        body.focus(); body.select();
      }
    });
  }
  function ask(title, value, okLabel) {
    var input = el("input", { type: "text", value: value || "", style: { width: "100%", fontSize: "14px", padding: "7px 9px" } });
    return dialog(title, input, okLabel || "OK", false, function () { return input.value.trim() || null; });
  }
  function confirmBox(text, okLabel) {
    return dialog(el("span", null, text), null, okLabel || "Delete", true, function () { return true; }).then(function (v) { return !!v; });
  }
  T.ask = ask; T.confirm = confirmBox;

  // ---------- persistence ----------
  // state.js owns the acknowledged revision and reconciles independent edits.

  /**
   * What is written to disk. Built-in dashboards keep their ticker / country choices only in state.groups (one source
   * of truth), so the group values inside a saved copy of a built-in dashboard are left out.
   */
  function hasOwn(o, k) { return !!o && Object.prototype.hasOwnProperty.call(o, k); }
  function cloneVal(v) { return v === undefined ? undefined : JSON.parse(JSON.stringify(v)); }
  function normJson(v) {
    if (v === undefined || v === null) return "null";
    if (Array.isArray(v)) return "[" + v.map(normJson).join(",") + "]";
    if (typeof v === "object") {
      return "{" + Object.keys(v).sort().filter(function (k) { return v[k] !== undefined; }).map(function (k) {
        return JSON.stringify(k) + ":" + normJson(v[k]);
      }).join(",") + "}";
    }
    return JSON.stringify(v);
  }
  function baseWid(it) {
    if (it && it.choices && it.choices.length) return "lib|" + (it.choices[0].w || it.title || "");
    return String((it && it.widgetId) || "").replace(/_[a-z0-9]+_obb$/, "");
  }
  function baseWidStr(sig) {
    sig = String(sig || "");
    return sig.indexOf("lib|") === 0 ? sig : sig.split("|")[0];
  }
  function cardSig(it) {
    if (!it) return "";
    if (it.choices && it.choices.length) return "lib|" + (it.choices[0].w || it.title || "");
    var p = it.params || {};
    var key = [p.preset, p.code, p.symbols, p.group, p.fact, p.duration, p.symbol].filter(function (x) { return x != null && x !== ""; }).join("|");
    return baseWid(it) + "|" + key;
  }
  T.cardSig = cardSig;

  function serializeDash(id, d) {
    if (!d) return d;
    if (d.mode === "overrides") {
      var out = { id: d.id || id, mode: "overrides" };
      if (d.overrides && Object.keys(d.overrides).length) {
        var ov = {};
        Object.keys(d.overrides).forEach(function (tid) {
          var t = d.overrides[tid], c = {};
          if (!t) return;
          if (t.name) c.name = t.name;
          if (t.cards && Object.keys(t.cards).length) c.cards = t.cards;
          if (t.hidden && t.hidden.length) c.hidden = t.hidden;
          if (t.added && t.added.length) c.added = t.added.map(savedItem);
          if (Object.keys(c).length) ov[tid] = c;
        });
        if (Object.keys(ov).length) out.overrides = ov;
      }
      if (d.tabs && d.tabs.length) {
        out.tabs = d.tabs.map(function (t) { return Object.assign({}, t, { items: (t.items || []).map(savedItem) }); });
      }
      if (d.hiddenTabs && d.hiddenTabs.length) out.hiddenTabs = d.hiddenTabs;
      return out;
    }
    if (Array.isArray(d.groups)) {
      d = Object.assign({}, d, { groups: d.groups.map(function (g) {
        var c = Object.assign({}, g);
        if (id.indexOf("d:") === 0) delete c.value; else if ("value" in g) c.value = desk.groupValue(id, g);
        return c;
      }) });
    }
    // a card's source (routed by ticker or picked on the card) lives in state.srcsel, not in the saved layout:
    // write each card as the layout had it, without the page's own working fields
    if (Array.isArray(d.tabs)) d = Object.assign({}, d, { tabs: d.tabs.map(function (t) { return Object.assign({}, t, { items: (t.items || []).map(savedItem) }); }) });
    return d;
  }
  function savedDashboards() {
    var dash = {};
    Object.keys(S.state.dashboards || {}).forEach(function (id) {
      dash[id] = serializeDash(id, S.state.dashboards[id]);
    });
    return dash;
  }
  function serializeState() {
    var out = pickSections(S.state, LAYOUT_KEYS.concat(["v", "uidrev", "_rev", "last"]));
    out.dashboards = savedDashboards();
    out.private = T.privateState();
    var last = lastSeen();
    if (last) out.last = last;
    return JSON.stringify(out);
  }
  T.serializeState = serializeState;
  function savedItem(it) {
    var o = Object.assign({}, it, it._orig || {}, it._origLib || {});
    if (it._orig && it._orig._noChart && !it._origLib) delete o.chart;          // a source pick added these; the layout had none
    if (it._orig && it._orig._noGroups && !it._origLib) delete o.groups;
    if (it._origLib && it._choiceBase) {
      if (normJson(it.params || {}) !== normJson(it._choiceBase.params || {})) o.params = cloneVal(it.params || {});
      if (!it._guessedChart && normJson(it.chart || null) !== normJson(it._choiceBase.chart || null)) {
        if (it.chart == null) delete o.chart; else o.chart = cloneVal(it.chart);
      }
    }
    if (it._guessedChart) delete o.chart;
    // view preferences live in state.cardview; the layout keeps the card's own (shipped) view settings
    if (it._vbase) VIEW_KEYS.forEach(function (k) { if (it._vbase[k] === undefined) delete o[k]; else o[k] = it._vbase[k]; });
    Object.keys(o).forEach(function (k) { if (k.charAt(0) === "_" || k === "src") delete o[k]; });
    delete o.researchChart;
    if (it._orig && !it._orig.needsKey) delete o.needsKey;
    return o;
  }
  T.savedItem = savedItem;                     // exposed for the offline checks
  /** The saved layout cannot be used: show the defaults, say why, and never save over the file in this window. */
  function stateUnusable(detail) {
    if (S.stateBroken) return;
    S.stateBroken = true;
    notice((detail || "Your saved layout could not be read.") + " The default layout is shown and nothing is saved in this window.");
    $("save-status").textContent = "Not saved (saved layout unreadable)";
  }
  var desk = T.workspace({
    S: S, keys: function () { return LAYOUT_KEYS; }, serialize: function () { return T.serializeState(); }, find: findDashboard, tab: curTab, clean: sanitizeChartPrefs,
    open: openDashboard, openTab: openTab, openDefault: openDefault, paintTitle: paintTitle, paintTabs: paintTabs, paintGroups: paintGroups,
    paintSidebar: paintSidebar, paintCards: function () { paintFold(); paintEmpty(); checkAll(); },
    show: function (item) { showItem(item); }, redraw: function (item) {
      var old = S.cards.find(function (c) { return c.item === item; }), live = old && old.liveParams && old.liveParams(), place = old && old.place && old.place();
      routeItem(item); applyPrefs(item);
      replaceCard(item, old && old.def && old.def.widgetId === item.widgetId ? live : null, place);
    }
  });
  function adoptState(st, how) {
    if (how) return desk.takeIn(st, how === "own");
    S.state = Object.assign({ v: 4, dashboards: {}, last: null }, st);
    T.migratePrivateState(S.state);
    S.state.ui = S.state.ui || {}; S.state.ui.collapsed = S.state.ui.collapsed || {};
    sanitizeChartPrefs(S.state);
    S.editEpoch = (S.editEpoch || 0) + 1;
    var at = S.cur ? [S.cur.id, S.tabId] : null;
    S.cur = null;
    if (at && openDashboard(at[0], at[1])) return;
    openDefault();
  }
  var writer = T.writer = T.stateWriter({
    S: S, status: $("save-status"), serialize: function () { return T.serializeState(); }, adopt: adoptState,
    project: function (doc) { return pickSections(doc, LAYOUT_KEYS.concat(["v", "_rev", "last", "private"])); },
    problem: function (detail) {
      if (S.saveProblem !== detail) { S.saveProblem = detail; paintStatus(); }
    },
    notice: notice, download: function (doc) { T.download("private-draft.json", JSON.stringify(doc), "application/json"); }
  });
  T.saveState = writer.mark;
  T.addressHistory = function () { return !S.stateBroken && S.state.ui.addr === true; };
  T.setAddressHistory = function (on) {
    if (typeof on !== "boolean" || S.stateBroken || S.state.ui.addr === on) return;
    S.state.ui.addr = on;
    T.saveState();
  };
  /** Chart PNG exports carry a small "Libre Terminal" footer unless turned off: a look preference (state.ui), never a layout edit. */
  T.pngAttribution = function () { return !(S.state.ui && S.state.ui.pngAttribution === false); };
  T.setPngAttribution = function (on) { S.state.ui = S.state.ui || {}; S.state.ui.pngAttribution = !!on; if (T.saveState) T.saveState(); };
  /** The user changed the layout or a widget: built-in dashboards save per-card overrides, others keep a full copy. */
  function touch() {
    if (S.cur) {
      if (S.cur.id.indexOf("d:") === 0) {
        var tpl = S.generated.filter(function (x) { return x.id === S.cur.id; })[0];
        if (tpl) {
          var ov = diffDashboard(tpl, S.cur, S.state.dashboards[S.cur.id]);
          S.cur.tabs.forEach(function (t) {
            t.edited = !!(ov && ((ov.overrides && ov.overrides[t.id]) || (ov.tabs || []).some(function (ut) { return ut.id === t.id; })));
          });
          S.cur.edited = !!ov;
          if (ov) S.state.dashboards[S.cur.id] = ov;
          else delete S.state.dashboards[S.cur.id];
        } else {
          S.cur.edited = true;
          S.state.dashboards[S.cur.id] = S.cur;
        }
      } else {
        var t = S.cur.tabs.filter(function (x) { return x.id === S.tabId; })[0];
        if (t) t.edited = !sameAsDefault(t);
        S.cur.edited = S.cur.source === "user" || S.cur.tabs.some(function (x) { return x.edited; }) || (S.cur.hiddenTabs || []).length > 0;
        if (S.cur.edited) S.state.dashboards[S.cur.id] = S.cur;
      }
    }
    T.saveState();
    paintSidebar();
  }
  T.touch = touch;
  /** A built-in tab whose cards, positions and settings still match the shipped layout is not a user edit. */
  // Flip, chart/table view and the settings bar are view preferences (state.cardview), not layout edits.
  var EDIT_KEYS = ["uid", "widgetId", "backend", "x", "y", "w", "h", "params", "title"];
  var VIEW_KEYS = ["flip", "view", "compact", "researchChart", "call", "news"];
  // Resolve card ids against shipped cards (including hidden ones), custom tabs and additions.
  // A partial import may have only cardview, in which case accept a single unambiguous chart schema.
  function sanitizeChartPrefs(st) {
    Object.keys(st.cardview || {}).forEach(function (id) {
      var cards = st.cardview[id];
      if (!plainObj(cards)) return;
      var uids = Object.keys(cards).filter(function (uid) { return plainObj(cards[uid]) && hasOwn(cards[uid], "researchChart"); });
      if (!uids.length) return;
      var widgets = Object.create(null);
      function index(items) {
        if (Array.isArray(items)) items.forEach(function (it) { if (it && it.widgetId) widgets[it.uid] = it.widgetId; });
      }
      function tabs(d) {
        if (d && Array.isArray(d.tabs)) d.tabs.forEach(function (tab) { if (tab) index(tab.items); });
      }
      var d = st.dashboards && st.dashboards[id];
      tabs(S.generated.find(function (g) { return g.id === id; }));
      tabs(d);
      Object.keys(d && d.overrides || {}).forEach(function (tid) { var tab = d.overrides[tid]; if (tab) index(tab.added); });
      uids.forEach(function (uid) {
        var p = cards[uid], raw = p.researchChart;
        if (T.futureChartPref(raw)) return;
        var types = widgets[uid] ? [widgets[uid]] : ["x_fundamental_chart", "x_market_scatter"];
        var valid = types.map(function (wid) { return T.researchChartPref(wid, raw); }).filter(function (v) {
          return Object.keys(v.active).length || v.templates.length;
        });
        if (valid.length === 1) p.researchChart = valid[0];
        else delete p.researchChart;
      });
    });
  }
  function sameAsDefault(tab, dashId, keys) {
    dashId = dashId || (S.cur && S.cur.id);
    if (!dashId || dashId.indexOf("d:") !== 0) return false;
    var tpl = S.generated.filter(function (d) { return d.id === dashId; })[0];
    if (userTab(tab, tpl)) return false;
    var tt = tpl && tpl.tabs.filter(function (x) { return x.id === tab.id; })[0];
    if (!tt || tt.items.length !== tab.items.length || (tab.name && tab.name !== tt.name)) return false;
    var ref = JSON.parse(JSON.stringify(tt.items));
    T.grid.compact(ref, null);                  // the grid packs the layout when a tab opens
    function norm(v) { return JSON.stringify(v == null || (typeof v === "object" && !Array.isArray(v) && !Object.keys(v).length) ? null : v); }
    return tab.items.every(function (it, i) { var s = savedItem(it); return (keys || EDIT_KEYS).every(function (k) { return norm(s[k]) === norm(ref[i][k]); }); });
  }
  function applyPrefValue(item, key, value) {
    if (value === undefined || (key === "researchChart" && value === null)) delete item[key];
    // Custom dashboards can share live items with state. Keep templates out of duplicates and JSON exports of the item.
    else if (key === "researchChart") Object.defineProperty(item, key, {
      value: cloneVal(value), writable: true, configurable: true, enumerable: false
    });
    else item[key] = cloneVal(value);
  }
  /** Apply view preferences over a private copy of the layout defaults. */
  function applyPrefs(item, dashId) {
    var d = S.state.cardview && S.state.cardview[dashId || (S.cur && S.cur.id)], p = d && d[item.uid];
    if (!item._vbase) {
      item._vbase = {};
      VIEW_KEYS.forEach(function (k) { item._vbase[k] = cloneVal(item[k]); });
    }
    VIEW_KEYS.forEach(function (k) {
      var v = hasOwn(p, k) ? p[k] : item._vbase[k];
      applyPrefValue(item, k, v);
    });
  }
  function setPref(item, key, value) {
    if (!S.cur || VIEW_KEYS.indexOf(key) < 0) return;
    if (!item._vbase) applyPrefs(item);
    var views = Object.assign({}, S.state.cardview), d = Object.assign({}, views[S.cur.id]), p = Object.assign({}, d[item.uid]);
    if (key === "researchChart" && value != null) value = T.researchChartPref(item.widgetId, value);
    applyPrefValue(item, key, value);
    if ((key === "researchChart" && value == null) || normJson(value) === normJson(item._vbase[key]) ||
        (key === "compact" && !value && !item._vbase[key])) delete p[key];
    else p[key] = cloneVal(value);
    if (Object.keys(p).length) d[item.uid] = p; else delete d[item.uid];
    if (Object.keys(d).length) views[S.cur.id] = d; else delete views[S.cur.id];
    S.state.cardview = views;
    T.saveState();
  }
  /**
   * One-time move (2026-11-16): flips, chart/table switches and "Hide settings" used to mark a built-in tab as edited, so
   * it stopped receiving new default layouts. A tab whose only differences from the default are those view keys is
   * released (its view choices move to state.cardview); tabs with real edits stay as they are. Returns what it did.
   */
  function migrateViewPrefs() {
    var out = { released: [], kept: [] };
    if ((S.state.v || 0) >= 3) return out;
    Object.keys(S.state.dashboards || {}).forEach(function (id) {
      var d = S.state.dashboards[id], tpl = S.generated.filter(function (x) { return x.id === id; })[0];
      if (!d || !tpl || id.indexOf("d:") !== 0 || !Array.isArray(d.tabs) || d.mode === "overrides") return;
      d.tabs.forEach(function (t) {
        if (!t.edited) return;
        var name = tpl.name + " › " + t.name;
        if (!sameAsDefault(t, id, EDIT_KEYS)) { out.kept.push(name); return; }
        var tt = tpl.tabs.filter(function (x) { return x.id === t.id; })[0], byUid = {};
        tt.items.forEach(function (x) { byUid[x.uid] = x; });
        t.items.forEach(function (it) {
          var base = byUid[it.uid] || {}, p = {};
          VIEW_KEYS.forEach(function (k) { if (JSON.stringify(it[k]) !== JSON.stringify(base[k]) && !(k === "compact" && !it[k] && !base[k])) p[k] = it[k] === undefined ? null : it[k]; });
          if (Object.keys(p).length) {
            S.state.cardview = S.state.cardview || {};
            (S.state.cardview[id] = S.state.cardview[id] || {})[it.uid] = p;
          }
        });
        t.edited = false;
        out.released.push(name);
      });
      if (!d.tabs.some(function (t) { return t.edited; }) && !(d.hiddenTabs || []).length && d.source !== "user") delete S.state.dashboards[id];
    });
    S.state.v = 3;
    return out;
  }
  T.migrateViewPrefs = migrateViewPrefs;
  /** Tabs the user created: "u-…" ids (since 2026-11-15); older ones "t<base36 time>" when no built-in tab has that id. */
  function userTab(t, tpl) {
    var id = t.id || "";
    if (/^u-[a-z0-9]+$/.test(id)) return true;
    return /^t[a-z0-9]{6,}$/.test(id) && !(tpl && tpl.tabs.some(function (x) { return x.id === id; }));
  }
  /** Saved copies from before per-tab marks: a tab counts as edited only if it shows a real user edit. */
  function markLegacy(tpl, saved) {
    if (!saved || !Array.isArray(saved.tabs) || saved.tabs.some(function (t) { return t.edited; })) return;
    saved.tabs.forEach(function (t) {
      var known = tpl.tabs.some(function (x) { return x.id === t.id; });
      t.edited = known ? (t.items || []).some(function (it) { return /^w[a-z0-9]{6,}/.test(it.uid || "") || it.flip != null; }) : userTab(t, tpl);
    });
  }

  function diffParams(baseP, curP) {
    var bp = baseP || {}, cp = curP || {}, out = {};
    Object.keys(cp).forEach(function (k) {
      if (cp[k] === undefined) return;
      if (!hasOwn(bp, k) || normJson(cp[k]) !== normJson(bp[k])) out[k] = cloneVal(cp[k]);
    });
    Object.keys(bp).forEach(function (k) {
      if (bp[k] !== undefined && bp[k] !== null && !hasOwn(cp, k)) out[k] = null;
    });
    return Object.keys(out).length ? out : null;
  }
  function compactedYs(list) {
    var clones = list.map(function (it) {
      return { uid: it.uid, x: it.x != null ? it.x : 0, y: it.y != null ? it.y : 0, w: it.w != null ? it.w : 20, h: it.h != null ? it.h : 14 };
    });
    T.grid.compact(clones, null);
    var ys = {};
    clones.forEach(function (c) { ys[c.uid] = c.y; });
    return ys;
  }
  function diffTab(tplTab, curTab, prevTabOv) {
    var tByUid = {};
    (tplTab.items || []).forEach(function (ti) { tByUid[ti.uid] = ti; });
    var curClean = (curTab.items || []).map(savedItem);
    var presentByUid = {}, added = [];
    curClean.forEach(function (ci) {
      if (tByUid[ci.uid]) presentByUid[ci.uid] = ci;
      else added.push(ci);
    });
    var curY = compactedYs(curClean);
    var baseList = [];
    (tplTab.items || []).forEach(function (ti) {
      var ci = presentByUid[ti.uid];
      if (!ci) return;
      baseList.push({
        uid: ti.uid,
        x: ci.x != null ? ci.x : (ti.x != null ? ti.x : 0),
        y: ti.y != null ? ti.y : 0,
        w: ci.w != null ? ci.w : (ti.w != null ? ti.w : 20),
        h: ci.h != null ? ci.h : (ti.h != null ? ti.h : 14)
      });
    });
    var baseY = compactedYs(baseList);
    var cards = {};
    (tplTab.items || []).forEach(function (ti) {
      var ci = presentByUid[ti.uid];
      if (!ci) { cards[ti.uid] = { hidden: true, sig: cardSig(ti) }; return; }
      var co = {};
      var cx = ci.x != null ? ci.x : 0, tx = ti.x != null ? ti.x : 0;
      var cw = ci.w != null ? ci.w : 20, tw = ti.w != null ? ti.w : 20;
      var ch = ci.h != null ? ci.h : 14, th = ti.h != null ? ti.h : 14;
      if (cx !== tx) co.x = cx;
      if (cw !== tw) co.w = cw;
      if (ch !== th) co.h = ch;
      if (curY[ti.uid] !== baseY[ti.uid]) co.y = curY[ti.uid];
      var dp = diffParams(ti.params, ci.params);
      if (dp) co.params = dp;
      var ct = ci.title == null ? null : ci.title, tt = ti.title == null ? null : ti.title;
      if (ct !== tt) co.title = ct;
      if (normJson(ci.chart || null) !== normJson(ti.chart || null)) co.chart = ci.chart ? cloneVal(ci.chart) : null;
      if (Object.keys(co).length) { co.sig = cardSig(ti); cards[ti.uid] = co; }
    });
    if (prevTabOv && prevTabOv.cards) {
      var tplSigs = {};
      (tplTab.items || []).forEach(function (ti) { tplSigs[cardSig(ti)] = 1; });
      Object.keys(prevTabOv.cards).forEach(function (k) {
        if (tByUid[k] || cards[k]) return;
        var pco = prevTabOv.cards[k];
        if (pco && !tplSigs[pco.sig]) cards[k] = cloneVal(pco);
      });
    }
    var tov = {};
    if (curTab.name && curTab.name !== tplTab.name) tov.name = curTab.name;
    if (Object.keys(cards).length) tov.cards = cards;
    if (added.length) tov.added = added;
    return Object.keys(tov).length ? tov : null;
  }
  function diffDashboard(tpl, cur, prevSaved) {
    var prevOv = prevSaved && prevSaved.mode === "overrides" ? prevSaved : null;
    var tplMap = {}, curMap = {}, renamed = tpl.renamed || {};
    (tpl.tabs || []).forEach(function (tt) { tplMap[tt.id] = tt; });
    (cur.tabs || []).forEach(function (ct) { curMap[ct.id] = ct; });
    var overrides = {}, userTabs = [], hiddenTabs = [];
    (tpl.tabs || []).forEach(function (tt) {
      if (!curMap[tt.id]) { hiddenTabs.push(tt.id); return; }
      var tov = diffTab(tt, curMap[tt.id], prevOv && prevOv.overrides && prevOv.overrides[tt.id]);
      if (tov) overrides[tt.id] = tov;
    });
    (cur.tabs || []).forEach(function (ct) {
      if (!tplMap[ct.id]) userTabs.push(Object.assign({}, ct, { edited: true, items: (ct.items || []).map(savedItem) }));
    });
    if (prevOv && prevOv.overrides) {
      Object.keys(prevOv.overrides).forEach(function (tid) {
        if (!tplMap[tid] && !renamed[tid] && !overrides[tid] && !curMap[tid]) overrides[tid] = cloneVal(prevOv.overrides[tid]);
      });
    }
    if (!Object.keys(overrides).length && !userTabs.length && !hiddenTabs.length) return null;
    var out = { id: tpl.id, mode: "overrides" };
    if (Object.keys(overrides).length) out.overrides = overrides;
    if (userTabs.length) out.tabs = userTabs;
    if (hiddenTabs.length) out.hiddenTabs = hiddenTabs;
    return out;
  }
  T.diffDashboard = diffDashboard;

  function uidNumSuffix(uid) {
    var m = /-(\d+)$/.exec(String(uid || ""));
    return m ? Number(m[1]) : -1;
  }
  /** Convert a legacy v2/v3 full-copy built-in dashboard into a v4 per-card override record without mutating `saved`. */
  function mergedTab(tpl, id) {
    return (tpl.mergedTabs || []).includes(id) ||
      (tpl.id === "d:markets" && id === "news-calendar" && (tpl.renamed || {})[id] === "overview");
  }
  function legacyToOverrides(tpl, saved, collectMeta) {
    if (!saved || !tpl) return null;
    if (saved.mode === "overrides") return saved;
    var copy = {
      tabs: (saved.tabs || []).map(function (t) { return Object.assign({}, t); }),
      hiddenTabs: (saved.hiddenTabs || []).slice()
    };
    markLegacy(tpl, copy);
    var renamed = tpl.renamed || {}, tplMap = {}, tplGrp = {}, parts = {}, orphans = [];
    (tpl.tabs || []).forEach(function (tt) { tplMap[tt.id] = tt; });
    (tpl.groups || []).forEach(function (g) { if (g && g.name && g.paramName) tplGrp[g.name] = g; });
    copy.tabs.forEach(function (t) {
      if (!t.edited) return;
      var direct = !!tplMap[t.id], id = direct ? t.id : renamed[t.id];
      if (id && tplMap[id]) (parts[id] = parts[id] || []).push({ t: t, direct: direct });
      else orphans.push(t);
    });
    var overrides = {}, userTabs = [];
    Object.keys(parts).forEach(function (targetId) {
      var ps = parts[targetId].sort(function (a, b) { return (b.direct ? 1 : 0) - (a.direct ? 1 : 0); });
      var gt = tplMap[targetId], gItems = gt.items || [], gByUid = {};
      gItems.forEach(function (gi) { gByUid[gi.uid] = gi; });
      var sItems = [], seenUids = {};
      ps.forEach(function (p) {
        (p.t.items || []).forEach(function (si) {
          if (seenUids[si.uid]) return;
          seenUids[si.uid] = 1;
          sItems.push(si);
        });
      });
      var claimed = {}, matches = [], rem = [];
      // Pass 1: exact uid + exact cardSig
      sItems.forEach(function (si) {
        var gi = gByUid[si.uid];
        if (gi && !claimed[gi.uid] && cardSig(si) === cardSig(gi)) { claimed[gi.uid] = 1; matches.push({ si: si, gi: gi, shifted: false }); }
        else rem.push(si);
      });
      // Pass 2: exact uid + same baseWid when no other unclaimed gi has exact cardSig(si)
      var rem2 = [];
      rem.forEach(function (si) {
        var gi = gByUid[si.uid], sSig = cardSig(si);
        var exactElsewhere = gItems.some(function (x) { return !claimed[x.uid] && cardSig(x) === sSig; });
        if (gi && !claimed[gi.uid] && baseWid(si) === baseWid(gi) && !exactElsewhere) { claimed[gi.uid] = 1; matches.push({ si: si, gi: gi, shifted: false }); }
        else rem2.push(si);
      });
      // Pass 3: unclaimed gi with exact cardSig
      var rem3 = [];
      rem2.forEach(function (si) {
        var sSig = cardSig(si), hit = gItems.filter(function (x) { return !claimed[x.uid] && cardSig(x) === sSig; })[0];
        if (hit) { claimed[hit.uid] = 1; matches.push({ si: si, gi: hit, shifted: true }); }
        else rem3.push(si);
      });
      // Pass 4: unclaimed gi with same baseWid
      var unmatchedS = [];
      rem3.forEach(function (si) {
        var bw = baseWid(si), hit = gItems.filter(function (x) { return !claimed[x.uid] && baseWid(x) === bw; })[0];
        if (hit) { claimed[hit.uid] = 1; matches.push({ si: si, gi: hit, shifted: true }); }
        else unmatchedS.push(si);
      });
      if (collectMeta) {
        matches.forEach(function (m) {
          if (m.si.uid !== m.gi.uid) collectMeta.uidMap[m.si.uid] = m.gi.uid;
        });
      }
      var restructured = ps.length > 1 || matches.some(function (m) { return m.shifted; })
        || unmatchedS.some(function (si) { return !/^w[a-z0-9]{6,}/.test(si.uid || ""); });
      var added = [];
      unmatchedS.forEach(function (si) {
        if (/^w[a-z0-9]{6,}/.test(si.uid || "")) added.push(savedItem(si));
        else if (collectMeta && restructured) collectMeta.droppedUids[si.uid] = 1;
      });
      var curY = {}, baseY = {};
      if (!restructured && matches.length) {
        var cleanCur = [], cleanBase = [];
        matches.forEach(function (m) {
          var ci = savedItem(m.si), gi = m.gi;
          cleanCur.push({ uid: gi.uid, x: ci.x != null ? ci.x : (gi.x != null ? gi.x : 0), y: ci.y != null ? ci.y : 0, w: ci.w != null ? ci.w : (gi.w != null ? gi.w : 20), h: ci.h != null ? ci.h : (gi.h != null ? gi.h : 14) });
          cleanBase.push({ uid: gi.uid, x: ci.x != null ? ci.x : (gi.x != null ? gi.x : 0), y: gi.y != null ? gi.y : 0, w: ci.w != null ? ci.w : (gi.w != null ? gi.w : 20), h: ci.h != null ? ci.h : (gi.h != null ? gi.h : 14) });
        });
        added.forEach(function (ai) {
          cleanCur.push({ uid: ai.uid, x: ai.x != null ? ai.x : 0, y: ai.y != null ? ai.y : 0, w: ai.w != null ? ai.w : 20, h: ai.h != null ? ai.h : 14 });
        });
        curY = compactedYs(cleanCur);
        baseY = compactedYs(cleanBase);
      }
      var cards = {};
      matches.forEach(function (m) {
        var raw = m.si, ci = savedItem(raw), gi = m.gi, co = {};
        var dp = diffParams(gi.params, ci.params);
        if (dp && gi.groups && gi.groups.length) {
          gi.groups.forEach(function (gn) {
            var g = tplGrp[gn];
            if (g && hasOwn(dp, g.paramName) && normJson(dp[g.paramName]) === normJson(g.value)) delete dp[g.paramName];
          });
          if (!Object.keys(dp).length) dp = null;
        }
        if (dp) co.params = dp;
        if (ci.chart && normJson(ci.chart) !== normJson(gi.chart || null)) co.chart = cloneVal(ci.chart);
        if (!restructured) {
          var cx = ci.x != null ? ci.x : 0, tx = gi.x != null ? gi.x : 0;
          var cw = ci.w != null ? ci.w : 20, tw = gi.w != null ? gi.w : 20;
          var ch = ci.h != null ? ci.h : 14, th = gi.h != null ? gi.h : 14;
          if (cx !== tx) co.x = cx;
          if (cw !== tw) co.w = cw;
          if (ch !== th) co.h = ch;
          if (curY[gi.uid] !== baseY[gi.uid]) co.y = curY[gi.uid];
        }
        if (Object.keys(co).length) { co.sig = cardSig(gi); cards[gi.uid] = co; }
        if (collectMeta) {
          VIEW_KEYS.forEach(function (k) {
            if (raw[k] != null && raw[k] !== gi[k] && !(k === "compact" && !raw[k] && !gi[k])) {
              (collectMeta.viewPrefs[gi.uid] = collectMeta.viewPrefs[gi.uid] || {})[k] = raw[k];
            }
          });
        }
      });
      if (!restructured && matches.length) {
        var maxIdx = matches.reduce(function (mx, m) { return Math.max(mx, uidNumSuffix(m.gi.uid)); }, -1);
        gItems.forEach(function (gi) {
          if (claimed[gi.uid]) return;
          var idx = uidNumSuffix(gi.uid);
          if (idx >= 0 && idx < maxIdx) cards[gi.uid] = { hidden: true, sig: cardSig(gi) };
        });
      }
      var tov = {};
      if (ps[0].direct && ps[0].t.name && ps[0].t.name !== gt.name) tov.name = ps[0].t.name;
      if (Object.keys(cards).length) tov.cards = cards;
      if (added.length) tov.added = added;
      if (Object.keys(tov).length) overrides[targetId] = tov;
    });
    orphans.forEach(function (t) {
      if (userTab(t, tpl)) {
        userTabs.push(Object.assign({}, t, { edited: true, items: (t.items || []).map(savedItem) }));
        return;
      }
      var keep = Object.assign({}, t, { id: "u-" + String(t.id).replace(/[^a-z0-9]/g, "") + "old", edited: true, items: (t.items || []).map(savedItem) });
      if (!/\(from an older layout\)$/.test(keep.name || "")) keep.name = (t.name || t.id) + " (from an older layout)";
      userTabs.push(keep);
    });
    var hiddenTabs = [], hiddenSeen = {};
    copy.hiddenTabs.forEach(function (id) {
      if (mergedTab(tpl, id)) return;
      var target = tplMap[id] ? id : (renamed[id] || id);
      if (tplMap[target] && !overrides[target] && !hiddenSeen[target]) {
        hiddenSeen[target] = 1;
        hiddenTabs.push(target);
      }
    });
    if (!Object.keys(overrides).length && !userTabs.length && !hiddenTabs.length) return null;
    var out = { id: tpl.id, mode: "overrides" };
    if (Object.keys(overrides).length) out.overrides = overrides;
    if (userTabs.length) out.tabs = userTabs;
    if (hiddenTabs.length) out.hiddenTabs = hiddenTabs;
    return out;
  }

  /**
   * One-time move (v3 -> v4): convert saved built-in dashboard full copies into per-card overrides so newly shipped
   * cards, fixes and layout updates flow through to edited tabs while keeping the user's card changes, added cards and
   * view choices. Untouched `app:*` copies are released after keeping their group picks. Idempotent.
   */
  function migrateOverrides() {
    var out = { migrated: [], released: [], kept: [] };
    if ((S.state.v || 0) >= 4) return out;
    Object.keys(S.state.dashboards || {}).forEach(function (id) {
      var d = S.state.dashboards[id];
      if (!d) return;
      if (id.indexOf("app:") === 0) {
        if (d.source !== "user" && !d.edited && !(d.tabs || []).some(function (t) { return t.edited; }) && !(d.hiddenTabs || []).length) {
          if (Array.isArray(d.groups) && d.groups.length) {
            S.state.groups = S.state.groups || {};
            var gkeep = S.state.groups[id] = S.state.groups[id] || {};
            d.groups.forEach(function (g) { if (!(g.name in gkeep) && g.value != null) gkeep[g.name] = g.value; });
          }
          delete S.state.dashboards[id];
          out.released.push(id);
        } else {
          out.kept.push(id);
        }
        return;
      }
      if (id.indexOf("d:") !== 0) return;
      if (d.mode === "overrides") { out.kept.push(id); return; }
      var tpl = S.generated.filter(function (x) { return x.id === id; })[0];
      if (!tpl) { out.kept.push(id); return; }
      if (Array.isArray(d.groups) && d.groups.length) {
        S.state.groups = S.state.groups || {};
        var keep = S.state.groups[id] = S.state.groups[id] || {};
        d.groups.forEach(function (g) { if (!(g.name in keep) && g.value != null) keep[g.name] = g.value; });
      }
      var meta = { uidMap: {}, viewPrefs: {}, droppedUids: {} };
      var ov = legacyToOverrides(tpl, d, meta);
      Object.keys(meta.viewPrefs).forEach(function (uid) {
        S.state.cardview = S.state.cardview || {};
        var dm = S.state.cardview[id] = S.state.cardview[id] || {};
        var cur = dm[uid] = dm[uid] || {};
        Object.keys(meta.viewPrefs[uid]).forEach(function (k) {
          if (!(k in cur)) cur[k] = meta.viewPrefs[uid][k];
        });
      });
      var shiftedOld = Object.assign({}, meta.droppedUids);
      Object.keys(meta.uidMap).forEach(function (oldU) { shiftedOld[oldU] = 1; });
      if (Object.keys(shiftedOld).length) {
        ["cardview", "srcsel", "viewsel", "colsel", "libsel"].forEach(function (pk) {
          var bag = S.state[pk] && S.state[pk][id];
          if (!bag) return;
          var next = {};
          Object.keys(bag).forEach(function (u) {
            if (!shiftedOld[u]) next[u] = bag[u];
          });
          Object.keys(meta.uidMap).forEach(function (oldU) {
            var newU = meta.uidMap[oldU];
            if (hasOwn(bag, oldU) && !(newU in next)) next[newU] = bag[oldU];
          });
          if (Object.keys(next).length) S.state[pk][id] = next;
          else delete S.state[pk][id];
        });
      }
      if (ov) { S.state.dashboards[id] = ov; out.migrated.push(tpl.name || id); }
      else { delete S.state.dashboards[id]; out.released.push(tpl.name || id); }
    });
    S.state.v = 4;
    return out;
  }
  T.migrateOverrides = migrateOverrides;

  var UID_PREFS = ["cardview", "srcsel", "viewsel", "colsel", "libsel"];
  function cmpRev(a, b) {
    var x = String(a).split("."), y = String(b).split(".");
    for (var i = 0; i < Math.max(x.length, y.length); i++) {
      var p = parseInt(x[i] || "0", 10) || 0, q = parseInt(y[i] || "0", 10) || 0;
      if (p !== q) return p < q ? -1 : 1;
    }
    return 0;
  }
  /** Saved per-card preferences or card overrides on any built-in dashboard (keyed by card id). */
  function hasUidPrefs(st) {
    if (UID_PREFS.some(function (pk) {
      return st[pk] && Object.keys(st[pk]).some(function (id) { return id.indexOf("d:") === 0 && st[pk][id] && Object.keys(st[pk][id]).length; });
    })) return true;
    if (Object.keys((st.private || {}).wlsel || {}).some(function (k) { return k.indexOf("d:") === 0; })) return true;
    return Object.keys(st.dashboards || {}).some(function (id) {
      var ovs = id.indexOf("d:") === 0 && st.dashboards[id] && st.dashboards[id].overrides;
      return !!ovs && Object.keys(ovs).some(function (tid) { var t = ovs[tid]; return t && ((t.hidden || []).length || Object.keys(t.cards || {}).length); });
    });
  }
  /** One release's moves on one built-in dashboard, all at once: a card's preferences follow it (never onto a card id
   *  that already holds some) or are dropped with it. Ids of cards the user added are never touched. */
  function remapDashUids(id, tpl, map, out, st) {
    var d = st.dashboards && st.dashboards[id], ovs = d && d.mode === "overrides" ? d.overrides || {} : null;
    var added = {}, tabOf = {}, m = {};
    Object.keys(ovs || {}).forEach(function (tid) { ((ovs[tid] && ovs[tid].added) || []).forEach(function (it) { if (it && it.uid) added[it.uid] = 1; }); });
    (tpl.tabs || []).forEach(function (t) { (t.items || []).forEach(function (it) { tabOf[it.uid] = t.id; }); });
    Object.keys(map).forEach(function (u) {
      var to = map[u];
      if (added[u]) return;
      m[u] = to == null || added[to] ? null : String(to);       // never onto a card the user added: dropped instead
    });
    if (!Object.keys(m).length) return;
    function follow(bag) {                                      // the bag on the new card ids, or null when none of its cards moved
      var next = {}, hit = false;
      Object.keys(bag).forEach(function (u) { if (!hasOwn(m, u)) next[u] = bag[u]; else hit = true; });
      if (!hit) return null;
      Object.keys(m).forEach(function (u) {
        if (!hasOwn(bag, u)) return;
        if (m[u] !== null && !hasOwn(next, m[u])) { next[m[u]] = bag[u]; out.moved++; } else out.dropped++;
      });
      out.changed = true;
      return next;
    }
    UID_PREFS.forEach(function (pk) {
      var bag = st[pk] && st[pk][id];
      if (!bag || typeof bag !== "object") return;
      var next = follow(bag);
      if (!next) return;
      if (Object.keys(next).length) st[pk][id] = next; else delete st[pk][id];
    });
    // the watchlist pinned to a card is private and kept as "<dashboard>:<card>"
    var sel = (st.private || {}).wlsel, mine = {}, pre = id + ":";
    Object.keys(sel || {}).forEach(function (k) { if (k.indexOf(pre) === 0) mine[k.slice(pre.length)] = sel[k]; });
    var pins = follow(mine);
    if (pins) {
      Object.keys(mine).forEach(function (u) { delete sel[pre + u]; });
      Object.keys(pins).forEach(function (u) { sel[pre + u] = pins[u]; });
    }
    if (!ovs) return;
    var hid = {}, cards = {}, touched = false;
    Object.keys(ovs).forEach(function (tid) {
      var t = ovs[tid];
      if (!t) return;
      hid[tid] = (t.hidden || []).filter(function (u) { return !hasOwn(m, u); });
      cards[tid] = {};
      Object.keys(t.cards || {}).forEach(function (u) { if (!hasOwn(m, u)) cards[tid][u] = t.cards[u]; });
    });
    Object.keys(ovs).forEach(function (tid) {
      var t = ovs[tid];
      if (!t) return;
      (t.hidden || []).forEach(function (u) {
        if (!hasOwn(m, u)) return;
        touched = true;
        if (m[u] === null) { out.dropped++; return; }
        var tt = tabOf[m[u]] || tid, list = hid[tt] = hid[tt] || [];
        if (list.indexOf(m[u]) < 0) list.push(m[u]);
        out.moved++;
      });
      Object.keys(t.cards || {}).forEach(function (u) {
        if (!hasOwn(m, u)) return;
        touched = true;
        var tt = m[u] === null ? null : tabOf[m[u]] || tid, bag = tt && (cards[tt] = cards[tt] || {});
        if (!tt || hasOwn(bag, m[u])) { out.dropped++; return; }
        var co = cloneVal(t.cards[u]);
        if (tt !== tid) { delete co.x; delete co.y; }             // a place on another tab means nothing here
        if (!Object.keys(co).some(function (k) { return k !== "sig"; })) { out.dropped++; return; }   // nothing left: no edit on that tab
        bag[m[u]] = co;
        out.moved++;
      });
    });
    if (!touched) return;
    out.changed = true;
    Object.keys(Object.assign({}, hid, cards)).forEach(function (tid) {
      var t = ovs[tid] || (ovs[tid] = {});
      if (hid[tid] && hid[tid].length) t.hidden = hid[tid]; else delete t.hidden;
      if (cards[tid] && Object.keys(cards[tid]).length) t.cards = cards[tid]; else delete t.cards;
      if (!Object.keys(t).length) delete ovs[tid];
    });
    d.overrides = ovs;
    if (!Object.keys(ovs).length) delete d.overrides;
    if (!d.overrides && !(d.tabs || []).length && !(d.hiddenTabs || []).length) delete st.dashboards[id];
  }
  /**
   * Once per release: built-in cards a release moved (or removed) take their saved per-card preferences and hidden marks
   * along (or drop them), so they never land on the card that now has the old id. state.uidrev records the last release
   * applied; a new state starts at the current one. `converted` = built-in dashboards whose old full copy the v3->v4 move
   * just rebuilt on today's ids (skipped: their picks already sit on current ids). Changes no layout, never marks a tab edited.
   */
  function applyUidMoves(converted, candidate) {
    var out = { applied: [], moved: 0, dropped: 0, changed: false, save: false };
    var rev = S.layoutRev, st = candidate || S.state, from = st.uidrev;
    if (!rev || (from != null && cmpRev(from, rev) >= 0)) return out;
    var has = hasUidPrefs(st);
    if (from == null && !has) { st.uidrev = rev; return out; }
    converted = converted || {};
    var revs = [];
    S.generated.forEach(function (tpl) {
      (tpl.moved || []).forEach(function (e) {
        if (Array.isArray(e) && (from == null || cmpRev(e[0], from) > 0) && cmpRev(e[0], rev) <= 0 && revs.indexOf(e[0]) < 0) revs.push(e[0]);
      });
    });
    revs.sort(cmpRev);
    revs.forEach(function (r) {
      S.generated.forEach(function (tpl) {
        if (String(tpl.id).indexOf("d:") !== 0 || converted[tpl.id]) return;
        (tpl.moved || []).forEach(function (e) { if (Array.isArray(e) && e[0] === r && e[1]) remapDashUids(tpl.id, tpl, e[1], out, st); });
      });
      out.applied.push(r);
    });
    st.uidrev = rev;
    out.save = true;
    return out;
  }
  T.applyUidMoves = applyUidMoves;

  /**
   * Built-in dashboard + the user's overrides (or legacy saved copy): shipped cards and fixes flow through while
   * per-card overrides, hidden cards, added cards and user tabs are applied on top.
   */
  function mergeDashboard(tpl, saved) {
    var d = cloneVal(tpl);
    if (!saved) return d;
    var ov = saved.mode === "overrides" ? saved : legacyToOverrides(tpl, saved);
    if (!ov) return d;
    var renamed = tpl.renamed || {}, tabMap = {}, ovParts = {}, extraTabs = [];
    d.tabs.forEach(function (t) { tabMap[t.id] = t; });
    Object.keys(ov.overrides || {}).forEach(function (tid) {
      var tabOv = ov.overrides[tid];
      if (!tabOv) return;
      var direct = !!tabMap[tid], target = direct ? tid : renamed[tid];
      if (target && tabMap[target]) (ovParts[target] = ovParts[target] || []).push({ ov: tabOv, direct: direct });
      else if (tabOv.added && tabOv.added.length) {
        var nm = tabOv.name || tid;
        if (!/\(from an older layout\)$/.test(nm)) nm += " (from an older layout)";
        extraTabs.push({ id: "u-" + String(tid).replace(/[^a-z0-9]/g, "") + "old", name: nm, items: cloneVal(tabOv.added), edited: true });
      }
    });
    Object.keys(ovParts).forEach(function (tid) {
      var tt = tabMap[tid], parts = ovParts[tid].sort(function (a, b) { return (b.direct ? 1 : 0) - (a.direct ? 1 : 0); });
      var allItems = tt.items || [], usedUids = {};
      allItems.forEach(function (it) { usedUids[it.uid] = 1; });
      parts.forEach(function (part) {
        var tabOv = part.ov;
        if (part.direct && tabOv.name) tt.name = tabOv.name;
        var cards = tabOv.cards || {}, hiddenUids = {};
        (tabOv.hidden || []).forEach(function (u) { hiddenUids[u] = 1; });
        var claimedIdx = {}, matched = [], remUids = [];
        // Pass A: exact uid with matching sig (or same baseWid when no other unclaimed item has exact sig)
        Object.keys(cards).forEach(function (uid) {
          var co = cards[uid], idx = -1;
          for (var i = 0; i < allItems.length; i++) {
            if (!claimedIdx[i] && allItems[i].uid === uid) { idx = i; break; }
          }
          if (idx >= 0 && co) {
            var s = cardSig(allItems[idx]);
            if (!co.sig || s === co.sig) { claimedIdx[idx] = 1; matched.push({ idx: idx, co: co, shifted: false }); return; }
            var exactOther = allItems.some(function (x, j) { return !claimedIdx[j] && cardSig(x) === co.sig; });
            if (!exactOther && baseWid(allItems[idx]) === baseWidStr(co.sig)) { claimedIdx[idx] = 1; matched.push({ idx: idx, co: co, shifted: false }); return; }
          }
          remUids.push(uid);
        });
        // Pass B: fallback by sig, then unique baseWid
        remUids.forEach(function (uid) {
          var co = cards[uid];
          if (!co || !co.sig) return;
          var idx = -1;
          for (var i = 0; i < allItems.length; i++) {
            if (!claimedIdx[i] && cardSig(allItems[i]) === co.sig) { idx = i; break; }
          }
          if (idx < 0) {
            var bw = baseWidStr(co.sig), cands = [];
            for (var j = 0; j < allItems.length; j++) {
              if (!claimedIdx[j] && baseWid(allItems[j]) === bw) cands.push(j);
            }
            if (cands.length === 1) idx = cands[0];
          }
          if (idx >= 0) { claimedIdx[idx] = 1; matched.push({ idx: idx, co: co, shifted: true }); }
        });
        matched.forEach(function (m) {
          var it = allItems[m.idx], co = m.co;
          if (co.hidden) { hiddenUids[it.uid] = 1; return; }
          if (!m.shifted) {
            if (typeof co.x === "number") it.x = co.x;
            if (typeof co.y === "number") it.y = co.y;
          }
          if (typeof co.w === "number") it.w = co.w;
          if (typeof co.h === "number") it.h = co.h;
          if (co.params && typeof co.params === "object") {
            it.params = Object.assign({}, it.params || {}, cloneVal(co.params));
          }
          if (hasOwn(co, "title")) {
            if (co.title == null) delete it.title; else it.title = co.title;
          }
          if (hasOwn(co, "chart")) {
            if (co.chart == null) delete it.chart; else it.chart = cloneVal(co.chart);
          }
        });
        tt.items = tt.items.filter(function (it) { return !hiddenUids[it.uid]; });
        (tabOv.added || []).forEach(function (ait) {
          var c = cloneVal(ait);
          while (usedUids[c.uid]) c.uid += "n";
          usedUids[c.uid] = 1;
          tt.items.push(c);
        });
        tt.edited = true;
      });
    });
    (ov.tabs || []).forEach(function (ut) {
      if (!tabMap[ut.id]) {
        d.tabs.push(Object.assign({}, cloneVal(ut), { edited: true }));
        tabMap[ut.id] = d.tabs[d.tabs.length - 1];
      }
    });
    extraTabs.forEach(function (et) {
      if (!tabMap[et.id]) { d.tabs.push(et); tabMap[et.id] = et; }
    });
    var hid = [], hSeen = {};
    (ov.hiddenTabs || []).forEach(function (id) {
      if (mergedTab(tpl, id)) return;
      var t = renamed[id] || id;
      if (!hSeen[t]) { hSeen[t] = 1; hid.push(t); }
    });
    d.hiddenTabs = hid;
    d.tabs = d.tabs.filter(function (t) { return hid.indexOf(t.id) < 0; });
    d.edited = d.tabs.some(function (t) { return t.edited; }) || d.hiddenTabs.length > 0;
    return d;
  }
  T.mergeDashboard = mergeDashboard;          // exposed for the offline checks in scripts/tests/
  /** Ticker / country choices are remembered per dashboard without turning it into a private copy. */
  function rememberGroup(g) {
    if (S.previewing) return;
    if (!S.cur) return;
    S.state.groups = S.state.groups || {};
    (S.state.groups[S.cur.id] = S.state.groups[S.cur.id] || {})[g.name] = g.value;
    T.saveState();
  }
  function forgetGroup(g) {
    var kept = S.cur && (S.state.groups || {})[S.cur.id];
    if (!kept || !(g.name in kept)) return;
    delete kept[g.name];
    T.saveState();
  }
  /**
   * Where the user is. Kept in this browser (localStorage) and written to the saved state only together with a real
   * change: opening a tab must not rewrite the layout file (viewing never changes the saved state).
   */
  var LAST_KEY = "terminal.last";
  function remember() {
    if (S.previewing) return;
    var v = S.cur ? { id: S.cur.id, tab: S.tabId } : null;
    try { localStorage.setItem(LAST_KEY, JSON.stringify(v)); } catch (e) { /* private mode: keep it in memory */ }
    S.lastSeen = v;
  }
  function lastSeen() {
    if (S.lastSeen !== undefined) return S.lastSeen;
    try { var v = JSON.parse(localStorage.getItem(LAST_KEY) || "null"); if (v && v.id) return v; } catch (e) { /* ignore */ }
    return S.state.last || null;
  }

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
      (cols || []).forEach(function (c) { var rx = PCT_ALREADY[c.field]; if (rx && rx.test(id) && c.formatterFn === "normalizedPercent") c.formatterFn = "percent"; });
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
      S.lib = S.epIndex = S.areaOf = S.conceptIx = S.conceptIxSrc = null;
      aliasCache = {};
    } catch (e) {
      b.up = false;
      watchBackend(b);
    }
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
    if (!S.cur) return openDefault();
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
        routeItem(c.item, false);
        replaceCard(c.item);
        replaced = true;
      } else if (c.item && routeItem(c.item, false)) {
        replaceCard(c.item);
        replaced = true;
      } else if (c.backend === b.id || (c.item && c.item.backend === b.id)) {
        if (c.isFrame || (c.def && (c.def.type === "iframe" || c.def.type === "html"))) c.refresh(true);
        else c.retryIfFailed();
      }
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
    b.watching = false;
  }
  /**
   * A backend stopped answering (crash, restart, not started yet): say so once in the banner, poll it, and when it
   * answers again reload what it serves (cards that failed retry; cards it never described are rebuilt).
   */
  function watchBackend(b) {
    if (!b || b.watching || S.restarting) return;
    b.watching = true;
    var gen = (b._watchGen = (b._watchGen || 0) + 1);
    var tries = 0;
    /** Is the launcher still restarting this backend? "stopped" = its supervisor gave up: stop polling and say so. */
    function supervised() {
      if (tries % 4 !== 1) return Promise.resolve(b.service || "running");
      return fetchT("/api/services", 4000).then(function (r) { return r.ok ? r.json() : {}; }).then(function (j) {
        if (!b.watching || b._watchGen !== gen || S.restarting) return b.service || "running";
        var s = j && j[b.id];
        b.service = s ? s.state : "running"; b.serviceWhy = s && s.why || "";
        return b.service;
      }, function () { return b.service || "running"; });
    }
    (function poll() {
      b._watchTimer = setTimeout(function () {
        b._watchTimer = null;
        if (!b.watching || b._watchGen !== gen || S.restarting) return;
        tries++;
        fetchT(b.url + "/", 4000).then(function (r) { return r.ok || r.status < 500; }, function () { return false; }).then(function (ok) {
          if (!b.watching || b._watchGen !== gen || S.restarting) return;
          if (!ok) {
            var before = b.service;
            return supervised().then(function (state) {
              if (!b.watching || b._watchGen !== gen || S.restarting) return;
              if (state === "not started" && before !== state && S.cur && S.cards.some(function (c) { return c.missing && c.backend === b.id; })) openTab(S.tabId);
              if (state === "stopped") {                              // the launcher gave up: no more polling
                b.watching = false; paintStatus();
                if (S.cur && S.cards.some(function (c) { return c.missing && c.backend === b.id; })) openTab(S.tabId);
                return;
              }
              paintStatus();
              poll();
            });
          }
          b.service = "running";
          var hadDefs = !!(S.widgets[b.id] && Object.keys(S.widgets[b.id]).length);
          (hadDefs ? Promise.resolve() : loadBackend(b)).then(function () {
            if (b._watchGen !== gen || S.restarting) return;
            b.watching = false;
            if (hadDefs) { b.up = true; paintStatus(); backendArrived(b); }      // loadBackend repaints and redraws itself
            else if (!b.up) watchBackend(b);
          });
        });
      }, b.service === "not started" ? 60000 : tries < 12 ? 5000 : 15000);
    })();
  }
  function backendDown(bid) {
    var b = S.byId[bid];
    if (!b || !b.url) return;
    if (b.up !== false) { b.up = false; paintStatus(); }
    watchBackend(b);
  }
  function paintStatus() {
    var box = $("backend-status"); box.textContent = "";
    box.className = "be-wrap"; box.title = "Data status: sources that are down upstream and API keys that are not set";
    box.onclick = function () { openDashboard(STATUS[0], STATUS[1]); };
    var down = [], stopped = [], absent = [], restarting = [];
    S.backends.forEach(function (b) {
      var st = b.up ? b.count + " widgets" : b.up === false ? (b.service === "restarting" ? "restarting…" : b.service === "stopped" ? "stopped" : b.service === "not started" ? "not started" : "offline") : "connecting…";
      box.appendChild(el("div", { class: "be " + (b.up ? "up" : b.up === false ? "down" : ""), title: (b.url || "this server") + (b.serviceWhy ? " · " + b.serviceWhy : "") }, [el("i"), b.name, el("span", { class: "n" }, st)]));
      if (b.up === false) (b.service === "restarting" ? restarting : b.service === "stopped" ? stopped : b.service === "not started" ? absent : down).push(b.name);
    });
    var ban = $("banner"), parts = (S.notices || []).map(function (t) { return el("div", null, t); });
    if (S.saveProblem) parts.push(el("div", null, S.saveProblem));
    function are(list) { return list.join(" and ") + (list.length > 1 ? " are" : " is"); }
    if (restarting.length) parts.push(el("div", null, "Restarting data services… Cards reload automatically when ready."));
    if (down.length) parts.push(el("div", null, [are(down) + " not answering (starting or restarting). Its cards load by themselves when it is back; if it stays down for minutes, double-click ", el("code", null, "Start.cmd"), " (or start.sh). Logs: local/logs."]));
    if (stopped.length) parts.push(el("div", null, [are(stopped) + " stopped: it crashed repeatedly and the launcher no longer restarts it, so this page has stopped waiting for it. Look at local/logs, then start the terminal again with ", el("code", null, "Start.cmd"), " (or start.sh) and reload this page."]));
    if (absent.length) parts.push(el("div", null, [are(absent) + " not running (not started by the launcher). Its cards stay empty; start the terminal with ", el("code", null, "Start.cmd"), " (or start.sh)."]));
    ban.classList.toggle("hidden", !parts.length);
    ban.textContent = "";
    parts.forEach(function (p) { ban.appendChild(p); });
  }
  /** A message that stays in the banner for this page (unreadable layout file, restored copy, dashboards missing). */
  function notice(text) {
    S.notices = (S.notices || []).concat([text]);
    paintStatus();
  }
  function paintWarm(w) {
    S.warm = w || null;
    var ban = $("warm-banner"), st = $("warm-status");
    if (!ban || !st) return;
    if (!w || w.phase === "idle" || w.phase === "ready") {
      ban.classList.add("hidden"); ban.textContent = "";
      st.classList.add("hidden"); st.textContent = "";
      return;
    }
    if (w.phase === "landing") {
      ban.classList.remove("hidden"); ban.textContent = "";
      ban.appendChild(el("div", { class: "spin sm" }));
      ban.appendChild(el("span", null, "Preparing initial market data and charts (" + (w.done || 0) + "/" + (w.total || 0) + " ready" + (w.current ? " · " + w.current : "") + "). Cards and graphs appear automatically as they finish."));
      st.classList.remove("hidden"); st.textContent = "";
      st.appendChild(el("div", { class: "spin sm" }));
      st.appendChild(el("span", null, "Warming initial data (" + (w.done || 0) + "/" + (w.total || 0) + ")…"));
      return;
    }
    ban.classList.add("hidden"); ban.textContent = "";
    st.classList.remove("hidden"); st.textContent = "";
    st.appendChild(el("div", { class: "spin sm" }));
    st.appendChild(el("span", null, "Warming background caches (" + (w.bg_done || 0) + "/" + (w.bg_total || 0) + ")…"));
  }
  T.paintWarm = paintWarm;
  function pollWarmStatus() {
    fetchT("/api/warm", 4000).then(function (r) { return r.ok ? r.json() : null; }).then(function (w) {
      if (!w) return;
      paintWarm(w);
      if (w.phase === "landing" || w.phase === "background") setTimeout(pollWarmStatus, 2000);
    }).catch(function () {});
  }

  // ---------- widget index (same data function across providers / backends) ----------
  function isChartVariant(d) { return d.type === "chart" && d.params.some(function (p) { return p.paramName === "chart"; }); }
  function epKey(bid, d) { return (bid === "x" ? "x:" + d.endpoint : String(d.endpoint).replace("/api/v1/", "")) + (isChartVariant(d) ? "#chart" : ""); }
  function providerLabel(bid, d) {
    return T.providerName(d) || "Default";
  }
  function buildIndex() {
    S.epIndex = {};
    S.backends.forEach(function (b) {
      var defs = S.widgets[b.id] || {};
      Object.keys(defs).forEach(function (id) { var k = epKey(b.id, defs[id]); (S.epIndex[k] = S.epIndex[k] || []).push({ backend: b.id, widgetId: id }); });
    });
    S.areaOf = {};
    S.generated.forEach(function (d) {
      var sec = S.sections.filter(function (s) { return s.id === d.section; })[0];
      d.tabs.forEach(function (t) {
        t.items.forEach(function (it) {
          var def = resolveDef(it.backend, it.widgetId);
          if (!def) return;
          var k = epKey(it.backend, def).replace("#chart", "");
          var where = { section: d.section, text: (sec ? sec.name : "") + " › " + d.name + " › " + t.name };
          if (!S.areaOf[k]) S.areaOf[k] = where;
          (it.choices || []).forEach(function (c) {
            var cd = resolveDef(c.b, c.w);
            if (!cd) return;
            var ck = epKey(c.b, cd).replace("#chart", "");
            if (!S.areaOf[ck]) S.areaOf[ck] = { section: d.section, text: where.text + (it.title ? " › " + it.title : "") };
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
      S.cards[i] = card;
      S.grid.replace(item, card.node, card.head, card.resize);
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
    var box = $("dash-list"), q = $("dash-filter").value.trim().toLowerCase();
    box.textContent = "";
    function row(dash) {
      var modified = dash.source === "app" && S.state.dashboards[dash.id];
      box.appendChild(el("div", { class: "dash-item" + (S.cur && S.cur.id === dash.id ? " active" : ""), title: dash.description || dash.name, onclick: function () { openDashboard(dash.id); } },
        [el("span", { class: "nm" }, dash.name), modified ? el("span", { class: "dot", title: "You customised this dashboard" }) : null]));
    }
    function match(d) { return !q || d.name.toLowerCase().indexOf(q) >= 0 || (d.description || "").toLowerCase().indexOf(q) >= 0; }

    var mine = userDashboards().filter(match);
    box.appendChild(el("div", { class: "dash-sec" }, [el("span", null, "My dashboards"), el("button", { class: "icon-btn", type: "button", title: "New dashboard", onclick: newDashboard }, "+")]));
    mine.forEach(row);
    if (!mine.length && !q) box.appendChild(el("div", { class: "muted small", style: { padding: "2px 8px 6px" } }, "None yet. Press + to build one."));

    S.sections.forEach(function (sec) {
      var list = templates().filter(function (d) { return d.section === sec.id && match(d); });
      if (sec.id === "sources") list.sort(function (a, b) { return a.name.localeCompare(b.name); });
      if (!list.length) return;
      var open = q ? true : !collapsed(sec.id) || (S.cur && S.cur.section === sec.id && S.state.ui.collapsed[sec.id] == null && sec.id !== "sources");
      var head = el("div", { class: "dash-sec click", title: open ? "Collapse" : "Expand" }, [el("i", { class: "caret" }, open ? "▾" : "▸"), el("span", null, sec.name), el("em", null, String(list.length))]);
      head.addEventListener("click", function () { S.state.ui.collapsed[sec.id] = open; T.saveState(); paintSidebar(); });
      box.appendChild(head);
      if (open) list.forEach(row);
    });
  }

  // ---------- dashboards ----------
  function findDashboard(id) {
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
  var returns = [], syncing = new Map(), groupRefs = new WeakMap(), started = new WeakMap();       // started: what a picker opened on, not a pick
  function groupRef(g) {
    return groupRefs.get(g) || T.entities.resolve(g.paramName, g.value);
  }
  function currentFrame() {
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
    S.cards.forEach(function (c) {
      if (c.liveParams) live.set(c.item.uid, { widgetId: c.item.widgetId, params: c.liveParams(), place: c.place && c.place() });
    });
    return { dash: S.cur.id, tab: tab.id, label: label, groups: groups, live: live, refs: refs, starts: starts, scroll: $("canvas-wrap").scrollTop };
  }
  function pushOrigin() {
    var frame = currentFrame();
    if (!frame) return;
    returns.push(frame);
    if (returns.length > 32) returns.shift();
    paintBack();
  }
  function paintBack() {
    var b = $("session-back"), last = returns[returns.length - 1];
    b.classList.toggle("hidden", !last);
    b.textContent = "";
    b.title = last ? "← Back to " + last.label : "";
    if (last) b.append("←", el("span", { class: "tb-lbl" }, " Back to"), " " + last.label);
    if (T.fitTopbar) T.fitTopbar();
    b.onclick = function () {
      var frame;
      while ((frame = returns.pop())) {
        if (openDashboard(frame.dash, frame.tab, false, frame.groups, frame, frame.refs)) break;
      }
      paintBack();
    };
  }
  function openDashboard(id, tabId, preserveLast, picks, returning, refs) {
    var d = findDashboard(id);
    if (!d) return false;
    if (!d.tabs.length) d.tabs.push({ id: "main", name: "Main", items: [] });
    if (d.renamed && hasOwn(d.renamed, tabId)) tabId = d.renamed[tabId];
    var target = d.tabs.find(function (t) { return t.id === tabId; });
    if (returning && !target) return false;
    tabId = (target || d.tabs[0]).id;
    var changes = T.selection.changes(d.groups, picks || {});
    if (!returning && S.cur && (S.cur.id !== id || S.tabId !== tabId ||
        Array.from(changes.keys()).some(function (g) { return T.selection.entity(g.paramName); }))) pushOrigin();
    syncing.forEach(function (ctl) { ctl.abort(); });
    syncing.clear();
    S.cur = d;
    changes.forEach(function (value, g) { g.value = value; started.delete(g); if (!returning || returning.starts.indexOf(g.name) < 0) rememberGroup(g); });
    if (returning) d.groups.forEach(function (g) { if (returning.starts.indexOf(g.name) >= 0) { started.set(g, g.value); forgetGroup(g); } });
    d.groups.forEach(function (g) {
      if (refs && Object.prototype.hasOwnProperty.call(refs, g.name)) groupRefs.set(g, refs[g.name]);
      else if (changes.has(g)) groupRefs.delete(g);
    });
    paintTitle();
    paintSidebar();
    openTab(tabId, preserveLast, true, returning && returning.live, returning && returning.scroll);
    d.groups.forEach(function (g) {
      if (changes.has(g) || d.groups.some(function (o) { return o.syncFrom === g.name && !o.value; })) syncDependentGroups(g, picks);
    });
    startGroups();
    return true;
  }
  function paintTitle() {
    var d = S.cur, sec = S.sections.filter(function (s) { return s.id === d.section; })[0], title = $("dash-title");
    title.textContent = "";
    if (sec && d.source !== "user") title.appendChild(el("span", { class: "crumb" }, sec.name + " › "));
    title.appendChild(document.createTextNode(d.name));
    title.title = d.description || d.name;
  }
  function openDefault(preserveLast) {
    var last = lastSeen();
    if (last && openDashboard(last.id, last.tab, preserveLast)) return;
    if (openDashboard(HOME, null, preserveLast)) return;
    var first = templates()[0] || userDashboards()[0];
    if (first) openDashboard(first.id, null, preserveLast); else paintEmpty();
  }
  function curTab() { return S.cur ? S.cur.tabs.filter(function (t) { return t.id === S.tabId; })[0] : null; }

  function paintTabs() {
    var nav = $("tabs"); nav.textContent = "";
    if (!S.cur) return;
    S.cur.tabs.forEach(function (t) {
      var x = el("span", { class: "x", title: "Delete tab" }, "✕");
      var tab = el("div", { class: "tab" + (t.id === S.tabId ? " active" : ""), title: "Double-click to rename" }, [t.name, S.cur.tabs.length > 1 ? x : null]);
      tab.addEventListener("click", function (e) { if (e.target !== x) openTab(t.id); });
      tab.addEventListener("dblclick", function () { ask("Rename tab", t.name, "Rename").then(function (v) {
        if (!v) return;
        if (!S.cur || S.cur.tabs.indexOf(t) < 0) return T.toast(T.stateWords.away);
        t.name = v; touch(); paintTabs();
      }); });
      x.addEventListener("click", function () {
        (t.items.length ? confirmBox('Delete tab "' + t.name + '" and its ' + t.items.length + " widgets?") : Promise.resolve(true)).then(function (ok) {
          if (!ok) return;
          if (!S.cur || S.cur.tabs.indexOf(t) < 0) return T.toast(T.stateWords.away);
          desk.remove("the tab " + T.quote(t.name), null, function () { removeTab(t); });
        });
      });
      nav.appendChild(tab);
    });
    function removeTab(t) {
          S.cur.tabs = S.cur.tabs.filter(function (o) { return o !== t; });
          var tpl = S.cur.id.indexOf("d:") === 0 && S.generated.filter(function (g) { return g.id === S.cur.id; })[0];
          var builtIn = tpl ? (tpl.tabs || []).some(function (bt) { return bt.id === t.id; }) : !userTab(t, null);
          if (builtIn) (S.cur.hiddenTabs = S.cur.hiddenTabs || []).push(t.id);      // a removed built-in tab stays removed
          touch();
          openTab(S.cur.tabs.some(function (o) { return o.id === S.tabId; }) ? S.tabId : S.cur.tabs[0].id);
    }
    nav.appendChild(el("div", { class: "tab add", title: "Add tab", onclick: addTab }, "+"));
    // tabs wider than the window (Company at 1440 px clipped "Sho…"; review G2): arrows at both ends, the wheel scrolls
    // sideways; the arrows show only while there is more to see on their side
    var step = function (d) { nav.scrollLeft += d * Math.max(120, nav.clientWidth * 0.6); tabArrows(nav); };
    nav.insertBefore(el("div", { class: "tab-arrow l", title: "Earlier tabs", onclick: function () { step(-1); } }, "‹"), nav.firstChild);
    nav.appendChild(el("div", { class: "tab-arrow r", title: "More tabs", onclick: function () { step(1); } }, "›"));
    if (!nav._scrollWired) {
      nav._scrollWired = true;
      nav.addEventListener("wheel", function (e) {
        if (nav.scrollWidth <= nav.clientWidth || Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
        nav.scrollLeft += e.deltaY; e.preventDefault();
      }, { passive: false });
      nav.addEventListener("scroll", function () { tabArrows(nav); });
      window.addEventListener("resize", function () { tabArrows(nav); });
    }
    var active = nav.querySelector(".tab.active");
    if (active && active.scrollIntoView) active.scrollIntoView({ block: "nearest", inline: "nearest" });
    tabArrows(nav);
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
    if (g.name === "Bank") ++certRequest;
    if (!automatic && T.selection.entity(g.paramName)) pushOrigin();
    keepParents();
    syncing.forEach(function (ctl, child) {
      if (changes.has(child) || child.syncFrom === g.name) { ctl.abort(); syncing.delete(child); }
    });
    changes.forEach(function (value, o) { o.value = value; groupRefs.delete(o); if (automatic === "start") started.set(o, value); else { started.delete(o); rememberGroup(o); } });
    if (ref) groupRefs.set(g, ref);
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
    var tab = curTab(); if (!tab) return;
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
            ids: true, search: kind === "fred" ? T.sec.searchSeries : null,
            onPick: function (r) { control.value = r.symbol; setGroup(g, r.symbol); control.blur(); },
            onRaw: notAnId, onCancel: cancelGroupInput
          });
        } else if (isSym) {
          // names are looked up as you type; Enter takes the best match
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
            onRaw: function (q) { if (takeYield(q)) return; control.blur(); setGroup(g, q); },
            onCancel: cancelGroupInput
          });
        }
        control.addEventListener("keydown", function (e) {
          if (e.key === "Enter") control.blur();
          else if (e.key === "Escape") { cancelGroupInput(); e.stopPropagation(); }
        });
        control.addEventListener("change", function () { var v = control.value.trim(); if (isSym && takeYield(v) || notAnId(v)) return;
          if (ids) v = v.replace(/\s*,\s*/g, ",");
          if (g.startUrl && v === String(written())) return;
          if (g.startUrl && v) { v = T.paperId(g.paramName, v); if (!v) { cancelGroupInput(); return T.toast("Not found. Write it like " + (g.paramName === "law_id" ? "119-21." : "S.Amdt. 12.")); } }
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
    var holder = el("div", { class: "jumps" }), menu = el("button", { class: "btn jump jump-menu", type: "button", "aria-haspopup": "menu" }, "Open in ▾"), items = [];
    menu.addEventListener("click", function () { T.menu(menu, items); });
    function addJump(label, fn, title) {
      items.push({ label: label, onClick: fn });
      holder.insertBefore(el("button", { class: "btn jump", type: "button", title: title || "Open " + label, onclick: fn }, label + " ↗"), menu);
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

  /** What a pick is called on the screen: the bill's number, or the name in the row clicked, not the id behind it. */
  var groupSaid = new WeakMap();                 // picker -> {value: the name it was clicked by}
  function groupLabel(param, value, row) {
    row = row || {};
    var named = { bioguide_id: row.name, committee: row.committee_name, recipient_id: row.recipient_name || row.name || row.recipient || row.parent || row.company, award_id: row.award_number || row.award,
      agency: row.agency_name, industry: row.industry_name || row.name };
    return Object.prototype.hasOwnProperty.call(named, param) && named[param] ? named[param] : T.idLabel(param, value) || value;
  }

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
      target.chartSeries(value, bls && search.effParams().category);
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
    var isSecUrl = /^https?:\/\/([^/]+\.)?sec\.gov\//i.test(String(value));
    var secUrlWidgets = /^(regulators_)?sec_(filing_headers|htm_file|filing_viewer)_sec_obb$/;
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
      if (param === "url") {
        if (secUrlWidgets.test(c.def.widgetId) && !isSecUrl) return;
        if (c.def.widgetId === "tmx_equity_filings_viewer_obb" && isSecUrl) return;
      }
      var tp = c.hasParam(param) ? param : (param === "url" && c.hasParam("document_url") ? "document_url" : null);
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
  function makeCard(item, initialLive, initialPlace) {
    var b = S.byId[item.backend], def = resolveDef(item.backend, item.widgetId);
    function remove() {
      desk.remove("the card " + T.quote(T.names.item(item)), item, function () {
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
      groupOf: groupOf, groupsOf: groupsOf, groupRef: groupRef, setGroup: setGroup, broadcast: broadcast, siblings: siblings, swapChoice: swapChoice, backendDown: backendDown, setPref: setPref,
      alternatives: alternatives, pickSource: pickSource, overrides: overrides, setView: setView, colsel: colsel, setCols: setCols, member: function (it) { var m = memberOf(it); return m ? m.member : null; },
      hasFreeOnTab: function (it) { var tab = curTab(); return !!(tab && (tab.items || []).some(function (o) { return o !== it && !o.needsKey && !o._nocover && !o._keyBlocked; })); },
      conceptTitle: function (it) { var m = memberOf(it); return m ? S.concepts[m.id].title || null : null; },
      onChange: touch, onRemove: remove,
      relayout: function () { S.grid.layout(false); }
    });
  }
  function showItem(item, saved) {
    routeItem(item);
    applyPrefs(item);
    if (saved && saved.widgetId !== item.widgetId) saved = null;
    var card = makeCard(item, saved && saved.params, saved && saved.place);
    S.cards.push(card);
    S.grid.add(item, card.node, card.head, card.resize);
    return card;
  }
  function openTab(tabId, preserveLast, viaDashboard, live, scroll) {
    if (!viaDashboard && tabId !== S.tabId) pushOrigin();
    S.tabId = tabId;
    S.cards.forEach(function (c) { c.destroy(); });
    S.cards = [];
    S.grid.clear();
    $("canvas-wrap").scrollTop = 0;
    var tab = curTab();
    paintTabs(); paintGroups();
    if (!tab) { paintAIBlocks(); paintEmpty(); if (T.ai && T.ai.onScreenChange) T.ai.onScreenChange(); return; }
    tab.items.forEach(function (item) { showItem(item, live && live.get(item.uid)); });
    S.grid.layout(true);
    paintFold();
    if (scroll) $("canvas-wrap").scrollTop = scroll;           // back where the reader left the page, below the line about folded cards
    paintAIBlocks();
    paintEmpty();
    if (!preserveLast) remember();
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
      S.aiView = ai.renderSavedBlocks(box, dash.aiBlocks, dash.aiWorkspace);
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
    var isEmpty = (!tab || !tab.items.length) && !hasAIBlocks();
    e.classList.toggle("hidden", !isEmpty);
    if (!isEmpty) return;
    e.textContent = "";
    if (!S.cur) {
      e.appendChild(el("h2", null, "Waiting for the data backends"));
      e.appendChild(el("div", null, "Dashboards appear here as soon as a backend answers."));
    } else {
      e.appendChild(el("h2", null, "This tab is empty"));
      e.appendChild(el("div", null, "Add any of the " + S.backends.reduce(function (n, b) { return n + (b.count || 0); }, 0).toLocaleString() + " data widgets."));
      e.appendChild(el("button", { class: "btn primary", type: "button", onclick: function () { openLibrary(); } }, "+ Widget"));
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
    if (S.stateBroken || !await writer.settled()) return T.toast(T.stateWords.finish);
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
    if (!list) { returns = returns.filter(function (x) { return x.dash !== id; }); paintBack(); }
    desk.offer(what, before, JSON.stringify(doc), list ? null : [id]);
    return true;
  };
  function moreMenu() {
    var d = S.cur, items = [{ label: "New dashboard…", onClick: newDashboard }];
    if (desk.last()) items.push({ label: T.stateWords.undo + desk.last(), onClick: desk.undo });
    var destination = T.research.active().id;
    var company = d && d.id === "d:eq-company" && d.groups.find(function (g) { return g.paramName === "symbol"; });
    if (company && company.value) items.push({ label: "★ Watchlist · " + company.value, onClick: function () {
      T.research.shortlist(company.value, destination);
    } });
    items.push({ label: "Active list · " + T.research.active().name, onClick: function () {
      T.menu($("btn-more"), T.lists.all().map(function (list) {
        return { label: (T.research.active().id === list.id ? "✓ " : "") + list.name,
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
      items.push({ label: "Add tab…", onClick: addTab });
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
    items.push("sep");
    function download(suffix, data) {
      if (writer.pending() || S.stateBroken) { T.toast(T.stateWords.finish, true); return; }
      T.download(T.product.toLowerCase().replace(/[^a-z0-9]+/g, "-") + suffix, JSON.stringify(data), "application/json");
    }
    items.push({ label: "Export all my layouts (JSON)", onClick: function () { download("-layouts.json", T.portableLayouts()); } });
    items.push({ label: "Import layouts (JSON)…", onClick: function () { importLayouts(false); } });
    items.push({ label: "Back up private data (JSON)…", onClick: function () {
      confirmBox("This unencrypted file contains your lists, peers, recent searches, notes and review checkpoint. Keep it private.", "Download private backup")
        .then(function (ok) { if (ok) download("-private.json", T.privateBackup()); });
    } });
    items.push({ label: "Restore private backup (JSON)…", onClick: function () { importLayouts(true); } });
    if (writer.version()) items.push({ label: T.stateWords.snapshots, onClick: restoreLayout });
    // a narrow bar leaves out Restart and Stop: they are here then (the demo page has neither)
    if ($("btn-stop") && !$("btn-stop").offsetParent) {
      items.push("sep");
      items.push({ label: "Restart the data services", onClick: restartServices });
      items.push({ label: "Stop Libre Terminal…", onClick: stopTerminal });
    }
    T.menu($("btn-more"), items);
  }
  // ---------- layout import ----------
  var IMPORT_MAX = 5 * 1024 * 1024;
  var LAYOUT_KEYS = ["uidrev", "dashboards", "ui", "cardview", "srcsel", "viewsel", "colsel", "libsel", "groups", "collapsed", "order"];
  var PRIVATE_KEYS = ["watchlists", "watchlist", "wlsel", "recent", "peers", "notes", "checkpoint", "checkpoints"];
  var RESERVED = PRIVATE_KEYS.concat(["private", "reviewed_at_utc", "reviewed_symbols", "research", "activeListId"]);
  var LAYOUT_FORMAT = "libre-terminal-layouts-v1", BACKUP_FORMAT = "libre-terminal-private-v1";
  var BAD_KEYS = ["__proto__", "constructor", "prototype"];
  function plainObj(v) { return !!v && typeof v === "object" && !Array.isArray(v); }
  function privateField(key, value) {
    // "research" also identifies a collapsible sidebar section.
    return /^(?:holdings|portfolio|positions|api[_-]?keys?|keys|secrets?|password|credentials?|reviewed|filingReviews|screens|access_token)$/i.test(key) || RESERVED.indexOf(key) >= 0 && !(key === "research" && typeof value === "boolean");
  }
  function pickSections(st, keys) {
    var out = {};
    keys.forEach(function (k) { if (hasOwn(st, k)) out[k] = st[k]; });
    return out;
  }
  // The layout version drives the pre-existing view/override migrations. Move private
  // sections independently, in memory only until a real save, including after a 409.
  T.migratePrivateState = function (st) {
    var p = st.private || { v: 1 };
    if (p.v !== 1) throw new Error("Unsupported private state version.");
    PRIVATE_KEYS.forEach(function (k) {
      if (!hasOwn(st, k)) return;
      if (!hasOwn(p, k)) p[k] = st[k];
      delete st[k];
    });
    if (Array.isArray(p.watchlists)) p.watchlists.forEach(function (w, i) {
      if (plainObj(w) && !hasOwn(w, "id")) w.id = "legacy-" + i;
    });
    st.private = p;
    return p;
  };
  T.privateState = function () { return S.state.private || T.migratePrivateState(S.state); };
  T.privateBackup = function () {
    return { format: BACKUP_FORMAT, private: cloneVal(pickSections(T.privateState(), ["v"].concat(PRIVATE_KEYS))) };
  };
  T.portableLayouts = function () {
    var out = pickSections(S.state, LAYOUT_KEYS);
    if (out.ui) out.ui = pickSections(out.ui, ["collapsed", "pngAttribution"]);
    out.format = LAYOUT_FORMAT;
    out.dashboards = savedDashboards();
    // Do not carry runtime fields, legacy list pins, or private subtrees smuggled into preferences.
    return JSON.parse(JSON.stringify(out, function (k, v) {
      if (privateField(k, v) || BAD_KEYS.indexOf(k) >= 0 || k === "list") return undefined;
      if (k === "params" && this.widgetId === "x_watchlist") return {};
      return v;
    }));
  };
  function validPrivate(p) {
    function strings(v) { return Array.isArray(v) && v.every(function (s) { return typeof s === "string"; }); }
    function fields(v, keys) { return plainObj(v) && Object.keys(v).every(function (k) { return keys.indexOf(k) >= 0; }); }
    function mapOf(v, check) { return plainObj(v) && Object.keys(v).every(function (k) { return check(v[k]); }); }
    function text(v) { return typeof v === "string"; }
    if (!fields(p, ["v"].concat(PRIVATE_KEYS)) || p.v !== 1) return false;
    if (hasOwn(p, "watchlist") && !text(p.watchlist)) return false;
    if (hasOwn(p, "watchlists") && (!Array.isArray(p.watchlists) || !p.watchlists.every(function (w) {
      return fields(w, ["id", "name", "symbols"]) && text(w.id) && w.id && BAD_KEYS.indexOf(w.id) < 0 && text(w.name) && strings(w.symbols);
    }))) return false;
    if (p.watchlists && new Set(p.watchlists.map(function (w) { return w.id; })).size !== p.watchlists.length) return false;
    if (hasOwn(p, "recent") && (!Array.isArray(p.recent) || !p.recent.every(function (r) {
      return fields(r, ["s", "n", "t"]) && text(r.s) && mapOf(r, text);
    }))) return false;
    if (hasOwn(p, "peers") && !mapOf(p.peers, strings)) return false;
    if (hasOwn(p, "wlsel") && !mapOf(p.wlsel, text)) return false;
    if (hasOwn(p, "notes") && !mapOf(p.notes, text)) return false;
    return (p.checkpoint == null || validCheckpoint(p.checkpoint)) &&
      (!hasOwn(p, "checkpoints") || mapOf(p.checkpoints, validCheckpoint));
    function validCheckpoint(c) {
      if (!fields(c, ["reviewed_at_utc", "reviewed_symbols"]) || !strings(c.reviewed_symbols)) return false;
      var stamp = c.reviewed_at_utc;
      return text(stamp) && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z$/.test(stamp) &&
        isFinite(Date.parse(stamp)) && new Date(stamp).toISOString().slice(0, 19) === stamp.slice(0, 19);
    }
  }
  T.validateLayoutImport = function (rawText, restorePrivate) {
    if (typeof rawText !== "string" || !rawText.trim()) return { ok: false, error: "The file is empty." };
    if (rawText.length > IMPORT_MAX) return { ok: false, error: "The file is larger than 5 MB." };
    var parsed;
    try { parsed = JSON.parse(rawText); } catch (e) { return { ok: false, error: "The file is not valid JSON." }; }
    if (!plainObj(parsed)) return { ok: false, error: "The file does not hold a layout (expected a JSON object)." };
    var bad = null;
    (function walk(v, depth) {
      if (bad) return;
      if (depth > 64) { bad = "The file is nested too deeply."; return; }
      if (!v || typeof v !== "object") return;
      var keys = Object.keys(v);
      for (var i = 0; i < keys.length && !bad; i++) {
        if (BAD_KEYS.indexOf(keys[i]) >= 0) { bad = "The file contains a forbidden key (" + keys[i] + ")."; return; }
        walk(v[keys[i]], depth + 1);
      }
    })(parsed, 0);
    if (bad) return { ok: false, error: bad };
    var draft = !hasOwn(parsed, "format") && parsed.v === 4 && plainObj(parsed.dashboards) && hasOwn(parsed, "private");
    if (draft) {
      if (!validPrivate(parsed.private) || Object.keys(parsed).some(function (k) {
        return !LAYOUT_KEYS.concat(["v", "_rev", "last", "private"]).includes(k);
      })) return { ok: false, error: "Invalid draft." };
      var parts = pickSections(parsed, LAYOUT_KEYS);
      if (parts.ui) parts.ui = pickSections(parts.ui, ["collapsed", "pngAttribution"]);
      var checked = T.validateLayoutImport(JSON.stringify(parts));
      if (checked.ok) { checked.data.private = parsed.private; checked.draft = true; }
      return checked;
    }
    var backup = parsed.format === BACKUP_FORMAT, portable = parsed.format === LAYOUT_FORMAT;
    if (backup !== !!restorePrivate || (!backup && !portable && hasOwn(parsed, "format"))) {
      return { ok: false, error: "Choose a matching layout or private backup file." };
    }
    var data = pickSections(parsed, LAYOUT_KEYS), legacy = pickSections(parsed, PRIVATE_KEYS);
    if (backup && (!validPrivate(parsed.private) || Object.keys(parsed).some(function (k) { return k !== "format" && k !== "private"; }))) {
      return { ok: false, error: "Invalid private backup." };
    }
    if (!backup && (hasOwn(parsed, "private") || (portable && Object.keys(legacy).length))) {
      return { ok: false, error: "Private backups must be restored separately." };
    }
    if (backup) data.private = parsed.private;
    if (!portable && Object.keys(legacy).length) {
      data.private = T.migratePrivateState(legacy);
      if (!validPrivate(data.private)) return { ok: false, error: "Invalid legacy private data." };
    }
    if (!Object.keys(data).length) return { ok: false, error: "No layout data found in the file." };
    try { sanitizeChartPrefs(data); } catch (e) { return { ok: false, error: T.stateWords.unmatched }; }
    function misplaced(v) {
      return v && typeof v === "object" && Object.keys(v).some(function (key) {
        return key === "list" || privateField(key, v[key]) || misplaced(v[key]);
      });
    }
    for (var i = 0; i < LAYOUT_KEYS.length; i++) {
      var k = LAYOUT_KEYS[i];
      if (!hasOwn(data, k)) continue;
      if (k === "uidrev" && typeof data[k] === "string" && /^\d+(?:\.\d+)*$/.test(data[k])) continue;
      if ((k === "order" ? !Array.isArray(data[k]) : !plainObj(data[k])) || misplaced(data[k])) {
        return { ok: false, error: "Invalid layout section (" + k + ")." };
      }
    }
    if (data.ui) data.ui = pickSections(data.ui, ["collapsed", "pngAttribution"]);
    var summary = { customDashboards: 0, overrides: 0, watchlists: 0 };
    var dk = data.dashboards ? Object.keys(data.dashboards) : [];
    for (var j = 0; j < dk.length; j++) {
      var d = data.dashboards[dk[j]];
      if (!plainObj(d) || d.id !== dk[j] || !d.id || (d.source === "user" && !d.id.startsWith("user:"))) return { ok: false, error: "A dashboard in the file has no id." };
      if (d.source === "user") {
        if (typeof d.name !== "string" || !Array.isArray(d.tabs)) return { ok: false, error: "Custom dashboard \"" + d.id + "\" has no name or tabs." };
        summary.customDashboards++;
      } else summary.overrides++;
    }
    var wl = (data.private && data.private.watchlists) || [];
    summary.watchlists = wl.length;
    return { ok: true, data: data, summary: summary };
  };
  /** Merge only validated sections. An old mixed export needs explicit confirmation in the dialog. */
  T.mergeLayoutImport = function (st, data) {
    function merge(target, src, keys) {
      keys.forEach(function (k) {
        if (!hasOwn(src, k)) return;
        var v = cloneVal(src[k]);
        if (k === "watchlists") {
          var cur = (target.watchlists || []).slice();
          v.forEach(function (l) {
            var at = cur.findIndex(function (x) { return x.id === l.id; });
            if (at >= 0) cur[at] = l; else cur.push(l);
          });
          target.watchlists = cur;
        } else if (k !== "checkpoint" && plainObj(v) && plainObj(target[k])) Object.assign(target[k], v);
        else target[k] = v;
      });
    }
    merge(st, data, LAYOUT_KEYS);
    if (data.private) merge(T.migratePrivateState(st), data.private, PRIVATE_KEYS);
    st.ui = plainObj(st.ui) ? st.ui : {}; st.ui.collapsed = plainObj(st.ui.collapsed) ? st.ui.collapsed : {};
    return st;
  };
  // Old portable exports carried no generation. A positional UID alone is never evidence.
  function migrateCandidate(data) {
    var st = cloneVal(data), company = "d:eq-company";
    st.dashboards = st.dashboards || {};
    function uids(id) {
      var all = new Set(), d = st.dashboards[id] || {};
      UID_PREFS.forEach(function (p) { Object.keys((st[p] || {})[id] || {}).forEach(function (u) { all.add(u); }); });
      Object.values(d.overrides || {}).forEach(function (t) {
        Object.keys(t.cards || {}).concat(t.hidden || []).forEach(function (u) { all.add(u); });
        (t.added || []).forEach(function (it) { all.delete(it.uid); });
      });
      return Array.from(all);
    }
    if (!st.uidrev && uids(company).some(function (u) { return /^segments-\d+$/.test(u); })) st.uidrev = "1.9.2";
    if (!st.uidrev) {
      var ids = new Set(Object.keys(st.dashboards));
      UID_PREFS.forEach(function (p) { Object.keys(st[p] || {}).forEach(function (id) { ids.add(id); }); });
      ids.forEach(function (id) {
        if (!id.startsWith("d:")) return;
        var d = st.dashboards[id] || {}, lookup = {}, map = {}, used = new Set();
        var tpl = S.generated.find(function (x) { return x.id === id; });
        Object.values(d.overrides || {}).forEach(function (t) { Object.assign(lookup, t.cards); });
        uids(id).forEach(function (u) {
          var sig = (lookup[u] || {}).sig;
          var hits = tpl && sig && tpl.tabs.flatMap(function (t) { return t.items; }).filter(function (it) { return cardSig(it) === sig; });
          if (!hits || hits.length !== 1 || used.has(hits[0].uid)) throw Error("unmatched");
          used.add(hits[0].uid); map[u] = hits[0].uid;
        });
        if (tpl) remapDashUids(id, tpl, map, { moved: 0, dropped: 0 }, st);
      });
      st.uidrev = S.layoutRev || undefined;
    } else if (!S.layoutRev || cmpRev(st.uidrev, S.layoutRev) > 0) throw Error("version");
    else applyUidMoves({}, st);
    sanitizeChartPrefs(st);
    return st;
  }
  T.migrateCandidate = migrateCandidate;

  /** A row without its id and without the suffix that a restore adds. */
  function bare(row) {
    var suffix = T.stateWords.copy, x = cloneVal(row);
    delete x.id;
    while (String(x.name || "").endsWith(suffix)) x.name = x.name.slice(0, -suffix.length);
    return normJson(x);
  }
  /** Short name of a text. Callers compare the content too, so two texts that share a name do no harm. */
  function digest(text) {
    var a = 0xdeadbeef, b = 0x41c6ce57;
    for (var i = 0; i < text.length; i++) {
      a = Math.imul(a ^ text.charCodeAt(i), 2654435761); b = Math.imul(b ^ text.charCodeAt(i), 1597334677);
    }
    return [a ^ (b >>> 15), b ^ (a >>> 13)].map(function (n) { return (n >>> 0).toString(16).padStart(8, "0"); }).join("");
  }
  /** Where a clashing row belongs: the row that already holds this content, else a free id derived from it. */
  function spotFor(rows, known, incoming, prefix, from, text) {
    for (var n = 0; ; n++) {
      var id = prefix + digest([from, n, text].join("\n"));
      if (!rows[id] && incoming[id]) continue;
      if (!rows[id]) return known[text] ? { id: known[text], there: true } : { id: id };
      if (bare(rows[id]) === text) return { id: id, there: true };
    }
  }
  function importPlan(target, incoming, both, adding) {
    var st = cloneVal(target), data = cloneVal(incoming), p = data.private, lines = [], clashes = 0;
    var current = T.migratePrivateState(st), w = T.stateWords;
    // All ids move in one step: a new id may be an old id of another row. An entry that stays wins.
    var deskTo = Object.create(null), listTo = Object.create(null);
    function rekey(obj, to) {
      var out = {};
      [true, false].forEach(function (moved) {
        Object.keys(obj).forEach(function (k) { if ((to(k) !== k) === moved) out[to(k)] = obj[k]; });
      });
      return out;
    }
    function byId(rows) {
      var out = Object.create(null);
      (rows || []).forEach(function (l) { out[l.id] = l; });
      return out;
    }
    function contents(rows) {
      var out = Object.create(null);
      Object.keys(rows).forEach(function (id) { var text = bare(rows[id]); out[text] = out[text] || id; });
      return out;
    }
    var lists = byId(current.watchlists), newLists = byId(p && p.watchlists), newDesks = Object.assign({}, data.dashboards);
    var knownLists = contents(lists), knownDesks = contents(st.dashboards);
    if (p && p.watchlists) p.watchlists = p.watchlists.filter(function (l) {
      var old = lists[l.id], from = l.id, text = bare(l), spot;
      if (old && normJson(old) === normJson(l)) { lines.push(w.present + l.name); return false; }
      if (old) clashes++;
      if (old && both) spot = spotFor(lists, knownLists, newLists, "l", from, text);
      else if (!old && knownLists[text]) spot = { id: knownLists[text], there: true };
      if (spot) {
        listTo[from] = spot.id;
        if (spot.there) { lines.push(w.present + lists[spot.id].name); return false; }
        l.id = spot.id;
        if (!l.name.endsWith(w.copy)) l.name += w.copy;
      }
      if (!old) { lines.push(l.name + " · " + l.symbols.length); return true; }
      var add = l.symbols.filter(function (s) { return !old.symbols.includes(s); });
      var remove = old.symbols.filter(function (s) { return !l.symbols.includes(s); });
      lines.push(old.name + " → " + l.name + " · +" + add.length + " " + add.join(", ") + " · −" + remove.length + " " + remove.join(", "));
      return true;
    });
    Object.keys(data.dashboards || {}).forEach(function (id) {
      var d = data.dashboards[id], prior = st.dashboards[id], own = d.source === "user", spot;
      var tpl = own ? null : S.generated.find(function (x) { return x.id === id; });
      var name = d.name || (tpl && tpl.name) || id;
      if (prior && normJson(prior) === normJson(d)) { lines.push(w.present + name); return; }
      if (prior && own && !adding) clashes++;
      if (prior && (adding || (own && both))) {
        if (!own) {
          if (!tpl) throw Error("missing template");
          d = data.dashboards[id] = cloneVal(mergeDashboard(tpl, d));
          d.source = "user"; d.name = d.name || name;
        }
        spot = spotFor(st.dashboards, knownDesks, newDesks, "user:", id, bare(d));
      } else if (!prior && own && knownDesks[bare(d)]) spot = { id: knownDesks[bare(d)], there: true };
      if (!spot) { lines.push((prior ? w.replace : w.add) + name); return; }
      deskTo[id] = spot.id;
      delete data.dashboards[id];
      if (spot.there) { lines.push(w.present + (st.dashboards[spot.id].name || name)); return; }
      d.id = spot.id;
      d.name = name.endsWith(w.copy) ? name : name + w.copy;
      data.dashboards[d.id] = d;
      lines.push(w.add + d.name);
    });
    function desk(id) { return deskTo[id] || id; }
    function listOf(id) { return listTo[id] || id; }
    ["groups"].concat(UID_PREFS).forEach(function (k) { if (data[k]) data[k] = rekey(data[k], desk); });
    if (data.order) data.order = Array.from(new Set(data.order.map(desk)));
    if (p) {
      if (p.watchlist) p.watchlist = listOf(p.watchlist);
      if (p.checkpoints) p.checkpoints = rekey(p.checkpoints, listOf);
      if (p.wlsel) p.wlsel = rekey(p.wlsel, function (k) {
        var at = k.lastIndexOf(":");
        return at < 0 ? k : desk(k.slice(0, at)) + k.slice(at);
      });
      Object.keys(p.wlsel || {}).forEach(function (k) { p.wlsel[k] = listOf(p.wlsel[k]); });
    }
    if (adding) {
      function fill(target, source) {
        Object.keys(source).forEach(function (k) {
          if (!hasOwn(target, k)) target[k] = source[k];
          else if (plainObj(target[k]) && plainObj(source[k])) fill(target[k], source[k]);
        });
      }
      if (data.order) st.order = Array.from(new Set((st.order || []).concat(data.order)));
      fill(st, pickSections(data, LAYOUT_KEYS));
      data = p ? { private: p } : {};
    }
    if (p) {
      var ids = new Set((current.watchlists || []).concat(p.watchlists || []).map(function (l) { return l.id; }));
      if ([p.watchlist].concat(Object.values(p.wlsel || {}), Object.keys(p.checkpoints || {})).some(function (id) {
        return id && !ids.has(id);
      })) throw Error("missing list");
      lines.push(Object.keys(p).filter(function (k) { return k !== "v" && k !== "watchlists"; }).map(function (k) {
        return k === "notes" ? k + " (" + Object.keys(p[k]).join(", ") + ")" : k;
      }).join(", "));
    } else {
      lines.push(Object.keys(data).filter(function (k) { return k !== "dashboards" && k !== "uidrev"; }).join(", "));
    }
    T.mergeLayoutImport(st, data);
    return { state: st, lines: lines, clashes: clashes };
  }
  T.importPlan = importPlan;
  function recoverMissing(tag) {
    var w = T.stateWords;
    ["recover", "fresh"].forEach(function (kind) {
      $("save-status").appendChild(el("button", { class: "btn", type: "button", onclick: async function () {
        if (!await confirmBox(w[kind] + "? " + w.kept, w[kind])) return;
        var op = T.newStateId();
        try {
          var sent = await T.putState({ method: "PUT", body: "{}", headers: {
            "Content-Type": "application/json", "X-State-Action": kind, "X-State-Op": op, "X-State-Base": tag } }, T.toast);
          var answer = sent.answer;
          if (sent.response.ok && answer.ok && answer.op === op) { window.location.reload(); return; }
          T.toast(answer.detail || w.failed, true);
        } catch (e) { T.toast(w.failed, true); }
      } }, w[kind]));
    });
  }
  async function restoreLayout() {
    var w = T.stateWords, url = "/api/state/snapshots", docs;
    try {
      var listed = await T.patient(url, {}, T.toast);
      docs = listed.answer;
      if (!listed.response.ok) { T.toast(docs.busy ? docs.detail : w.unavailable, true); return; }
    } catch (e) { T.toast(w.unavailable, true); return; }
    if (!docs.length) { T.toast(w.none); return; }
    var damaged = docs.filter(function (d) { return d.damaged; }).map(function (d) { return d.id; });
    var list = el("select", { class: "btn" }, docs.filter(function (d) { return !d.damaged; }).map(function (d) {
      return el("option", { value: d.id }, d.created + " · " + d.kind + " · " + d.rev + (d.earlier ? " · " + w.earlier : ""));
    }));
    var box = el("div", null, [list]);
    if (damaged.length) box.appendChild(el("div", null, w.damaged + " (" + damaged.length + ") " + damaged.join(", ")));
    var id = await dialog(w.snapshots, box, w.preview, false, function () { return list.value; });
    if (!id) return;
    try {
      var opened = await T.patient(url + "/" + id + "/work", {}, T.toast);
      if (!opened.response.ok) {
        T.toast(opened.answer.gone ? w.gone : opened.answer.busy ? opened.answer.detail : w.damaged + " (1) " + id, true);
        return opened.answer.gone ? restoreLayout() : undefined;
      }
      var data = T.validateLayoutImport(JSON.stringify(opened.answer));
      if (!data.ok) { T.toast(w.unmatched, true); return; }
    } catch (e) { T.toast(w.unreachable, true); return; }
    await T.previewWork(data.data);
  }
  T.previewWork = function (data) { return commitImport(data, "restore"); };
  async function commitImport(data, kind) {
    var w = T.stateWords;
    var why = await writer.current();
    if (why) { T.toast(why, true); return; }
    var tag = writer.version(), original = writer.accepted(), plan, action = kind, mixed = kind === "restore";
    var box = el("div", { style: { maxHeight: "50vh", overflow: "auto", overflowWrap: "anywhere" } });
    var layouts = el("input", { type: "checkbox", checked: true }), personal = el("input", { type: "checkbox" });
    var mode = el("select", { class: "btn" }, [el("option", { value: "add" }, w.missing), el("option", { value: "replace" }, w.replaceAll)]);
    if (mixed) {
      box.appendChild(el("label", null, [layouts, w.layouts]));
      box.appendChild(el("div", null, [mode]));
      box.appendChild(el("label", null, [personal, w.personal]));
    }
    var both = el("input", { type: "checkbox", checked: true }), keep = el("label", null, [both, w.both]);
    var details = el("div");
    box.appendChild(details); box.appendChild(keep);
    function build() {
      var st = cloneVal(original), incoming = data;
      if (mixed) {
        if (!layouts.checked && !personal.checked) throw Error("empty selection");
        action = !layouts.checked ? "private" : !personal.checked ? "layout" : "restore";
        incoming = layouts.checked ? pickSections(data, LAYOUT_KEYS) : {};
        if (personal.checked) incoming.private = data.private;
      }
      if (action !== "private") incoming = migrateCandidate(incoming);
      var replacing = mixed && layouts.checked && mode.value === "replace";
      if (replacing) {
        LAYOUT_KEYS.forEach(function (k) { if (k !== "ui") delete st[k]; });
        st.dashboards = {};
        delete st.ui.collapsed; delete st.ui.pngAttribution;
      }
      plan = importPlan(st, incoming, both.checked, mixed && layouts.checked && !replacing);
      if (replacing) plan.lines.unshift(w.replaceHint);
      if (replacing) Object.keys(original.dashboards).forEach(function (k) {
        if (!incoming.dashboards[k]) plan.lines.push(T.stateWords.remove + (original.dashboards[k].name || k));
      });
    }
    function show() {
      mode.disabled = !layouts.checked;
      details.textContent = ""; keep.hidden = true;
      try { build(); } catch (e) { plan = null; details.textContent = w.unmatched; return; }
      plan.lines.forEach(function (s) { details.appendChild(el("div", null, s)); });
      keep.hidden = !plan.clashes;
    }
    mode.onchange = layouts.onchange = personal.onchange = both.onchange = show;
    show();
    var title = mixed ? w.choose : kind === "private" ? w.private : w.layout;
    if (!await dialog(title, box, w.apply, true, function () { return !!plan; })) { writer.settle(); return; }
    if (normJson(plan.state) === normJson(original)) { writer.settle(); T.toast(w.nothing); return true; }
    var block = T.modal(el("div", { class: "modal" }, w.saving), function () {});
    var ok;
    function review() { return commitImport(data, kind); }
    try { ok = await writer.commit(plan.state, tag, action, review); } finally { block.close(); }
    if (ok) return true;
    if (tag !== writer.version()) return review();
  }
  function importLayouts(restorePrivate) {
    if (S.stateBroken) { T.toast("Your saved layout could not be read: nothing can be imported in this window.", true); return; }
    var inp = el("input", { type: "file", accept: ".json,application/json", style: { display: "none" } });
    inp.addEventListener("change", function () {
      var f = inp.files && inp.files[0];
      if (inp.parentNode) inp.parentNode.removeChild(inp);
      if (!f) return;
      if (f.size > IMPORT_MAX) { T.toast("Import failed: the file is larger than 5 MB.", true); return; }
      var rd = new FileReader();
      rd.onerror = function () { T.toast("Import failed: the file could not be read.", true); };
      rd.onload = function () {
        var res = T.validateLayoutImport(String(rd.result || ""), restorePrivate);
        if (!res.ok) { T.toast("Import failed: " + res.error, true); return; }
        var data = res.data;
        if (res.draft) { T.previewWork(data); return; }
        if (!restorePrivate && data.private) {
          var personal = data.private;
          delete data.private;
          if (Object.keys(data).length) commitImport(data, "import").then(function (ok) { if (ok) return commitImport({ private: personal }, "private"); });
          else commitImport({ private: personal }, "private");
        } else commitImport(data, restorePrivate ? "private" : "import");
      };
      rd.readAsText(f);
    });
    document.body.appendChild(inp);
    inp.click();
  }
  function renameDashboard() {
    var d = S.cur;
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
        var src = Array.isArray(d.source) ? d.source.join(" ") : d.source || "";
        var area = S.areaOf[epKey(b.id, d).replace("#chart", "")] || null;
        out.push({ b: b, d: d, src: src, area: area, hay: [d.name, d.category, d.subCategory, src, id, area ? area.text : "", d.description].join(" ").toLowerCase(), name: (d.name || id).toLowerCase() });
      });
    });
    out.sort(function (x, y) { return x.name.localeCompare(y.name); });
    return out;
  }
  function addWidget(entry) {
    if (!S.cur) return;
    var tab = curTab(), d = entry.d;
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
    if (!S.cur) return;
    if (!S.lib) S.lib = buildLib();
    var be = "", type = "", area = typeof sectionId === "string" && sectionId !== "sources" ? sectionId : "", hl = 0, shown = [];
    var input = el("input", { type: "search", placeholder: "Search " + S.lib.length.toLocaleString() + " widgets: income statement, yield curve, CDS, CPI, options…", autocomplete: "off" });
    var chips = el("div", { class: "chips" }), chips2 = el("div", { class: "chips" }), list = el("div", { class: "lib-list" }), foot = el("div", { class: "modal-foot" });
    var box = el("div", { class: "modal" }, [el("div", { class: "modal-head" }, [input, chips2, chips]), list, foot]);
    var m = T.modal(box, null, "Add a widget");
    function chip(label, on, fn) { return el("button", { class: "chip" + (on ? " on" : ""), type: "button", onclick: fn }, label); }
    function drawChips() {
      chips2.textContent = "";
      chips2.appendChild(chip("All areas", !area, function () { area = ""; draw(); }));
      S.sections.forEach(function (s) { if (s.id !== "sources") chips2.appendChild(chip(s.name, area === s.id, function () { area = s.id; draw(); })); });
      chips.textContent = "";
      chips.appendChild(chip("All sources", !be, function () { be = ""; draw(); }));
      S.backends.forEach(function (b) { if (b.up) chips.appendChild(chip(b.name, be === b.id, function () { be = b.id; draw(); })); });
      chips.appendChild(el("span", { style: { width: "10px" } }));
      [["", "Any type"], ["table", "Tables"], ["chart", "Charts"], ["newsfeed", "News"], ["markdown", "Text"], ["multi_file_viewer", "Documents"], ["iframe", "Interactive"]].forEach(function (t) {
        chips.appendChild(chip(t[1], type === t[0], function () { type = t[0]; draw(); }));
      });
    }
    function draw() {
      drawChips();
      var terms = input.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
      var total = 0; shown = [];
      for (var i = 0; i < S.lib.length; i++) {
        var e = S.lib[i];
        if (be && e.b.id !== be) continue;
        if (area && (!e.area || e.area.section !== area)) continue;
        if (type && e.d.type !== type && !(type === "iframe" && e.d.type === "html")) continue;
        if (!terms.every(function (t) { return e.hay.indexOf(t) >= 0; })) continue;
        total++;
        if (shown.length < 250) shown.push(e);
      }
      if (terms.length) {
        var q = terms.join(" ");
        shown.sort(function (a, b) { return (b.name.indexOf(q) >= 0) - (a.name.indexOf(q) >= 0) || a.name.length - b.name.length; });
      } else if (area) {
        shown.sort(function (a, b) { return a.area.text.localeCompare(b.area.text) || a.name.localeCompare(b.name); });
      }
      if (hl >= shown.length) hl = 0;
      list.textContent = "";
      shown.forEach(function (e, i) {
        var row = el("div", { class: "lib-item" + (i === hl ? " hl" : "") }, [
          el("span", { class: "nm" }, e.d.name),
          el("span", { class: "tg" }, [el("span", { class: "tag" }, e.d.type === "multi_file_viewer" ? "docs" : e.d.type), e.src ? el("span", { class: "tag" }, e.src) : null, el("span", { class: "tag be-" + e.b.id }, e.b.id === "x" ? "terminal" : e.b.id === "v4" ? "legacy" : "main")]),
          el("span", { class: "ds" }, [e.area ? el("b", { class: "area" }, e.area.text) : null, (e.area ? " · " : "") + (e.d.description || [e.d.category, e.d.subCategory].filter(Boolean).join(" › "))])
        ]);
        row.addEventListener("click", function () { m.close(); addWidget(e); });
        list.appendChild(row);
      });
      foot.textContent = total.toLocaleString() + " matching widgets" + (total > shown.length ? " (showing first " + shown.length + ", type to narrow)" : "") + (total ? " · Enter adds the highlighted one" : ": try fewer words or another source") + " · Esc closes";
    }
    function moveHl(next) {
      if (list.children[hl]) list.children[hl].classList.remove("hl");
      hl = next;
      if (list.children[hl]) { list.children[hl].classList.add("hl"); list.children[hl].scrollIntoView({ block: "nearest" }); }
    }
    input.addEventListener("input", function () { hl = 0; draw(); list.scrollTop = 0; });
    input.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown" && shown.length) { moveHl(Math.min(hl + 1, shown.length - 1)); e.preventDefault(); }
      else if (e.key === "ArrowUp" && shown.length) { moveHl(Math.max(hl - 1, 0)); e.preventDefault(); }
      else if (e.key === "Enter" && shown[hl]) { m.close(); addWidget(shown[hl]); }
    });
    draw();
    input.focus();
  }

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
  T.openDashboard = openDashboard;
  T.openLibrary = openLibrary;
  // read-only helpers for the Analyst Workspace (ai.js), which never reaches into this file's closures
  T.resolveDef = resolveDef;
  T.backendDown = backendDown;
  /** A dashboard exported from a workspace: saved only when the user clicks "Save as Dashboard", then opened. */
  T.saveExportedDashboard = function (id, dash) {
    if (!dash || String(id).indexOf("user:") !== 0) return false;
    if (S.state.dashboards[id]) id = "user:" + T.newStateId();
    dash = Object.assign({}, dash, { id: id, source: "user" });
    S.state.dashboards[id] = dash;
    paintSidebar();
    T.saveState();
    return openDashboard(id);
  };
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
    return S.cards.map(function (c) {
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
    if (T.ai) return Promise.resolve(T.ai);
    if (aiLoad) return aiLoad;
    aiLoad = new Promise(function (resolve, reject) {
      var s = document.createElement("script");
      s.src = "/static/ai.js" + (T.version ? "?v=" + encodeURIComponent(T.version) : "");
      s.async = true;
      s.onload = function () { if (T.ai) resolve(T.ai); else { aiLoad = null; reject(new Error("ai.js loaded without T.ai")); } };
      s.onerror = function () { aiLoad = null; s.remove(); reject(new Error("ai.js could not be loaded")); };
      document.head.appendChild(s);
    });
    return aiLoad;
  };
  function withAI(fn) {
    T.loadAI().then(fn, function () { T.toast("The Agent Workspace could not be loaded. Restart the terminal and try again."); });
  }
  T.previewInitial = function (search) {
    if (!new URLSearchParams(search).has("goto")) return T.openInitialView(search);
    var original = S.state;
    S.state = cloneVal(original); S.previewing = true;
    try { T.openInitialView(search); }
    finally { S.state = original; S.previewing = false; }
  };
  T.openInitialView = function (search) {
    var entry = T.parseGotoSearch(search);
    if (entry && S.generated.some(function (d) { return d.id === entry.dash; })) goTo(entry);
    else openDefault(new URLSearchParams(search).has("goto"));
  };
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
        // an equity CUSIP (037833100) is found by the security search too: the listing first, the bond lookup after it
        var equityCusip = direct.length && direct[0].kind === "CUSIP" && secs.length && !fallbackOnly;
        var dataMatchesPhrase = mn && mn.jump && hits.some(function (e) { return at(e) >= 0; });
        shown = equityCusip ? secs.concat(direct, local) : dataMatchesPhrase ? local.concat(direct, secs)
          : direct.concat(dataFirst ? local.concat(secs) : secs.concat(local));
        foot = (secFor === q || yielded(q) ? "" : "Looking up securities… · ") + hits.length + " dashboards and datasets · ↑↓ move · Enter opens";
      }
      if (hl >= shown.length) hl = 0;
      var list = el("div", { class: "pop-list goto-list" });
      shown.forEach(function (e, i) {
        var row = el("div", { class: "opt" + (i === hl ? " hl" : "") }, [el("span", { class: "tag" + (e.cmd ? " cmd" : e.sec || e.ticker ? " sec" : "") }, e.kind),
          el("span", { class: "gl" + (e.sec || e.ticker || e.cmd ? " mono" : "") }, e.label), e.name != null ? el("span", { class: "gn" }, e.name) : null, el("span", { class: "gw" }, e.where)]);
        row.addEventListener("mousedown", function (ev) { ev.preventDefault(); pick(e); });
        list.appendChild(row);
      });
      if (!shown.length) list.appendChild(el("div", { class: "pop-foot" }, secFor === q ? "Nothing matches. Try fewer words." : "Searching…"));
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
        if (document.activeElement === input) draw();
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
    input.addEventListener("focus", function () { index = null; draw(); });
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

  // ---------- boot ----------
  /** Dashboards from the first version of this terminal are superseded; keep any the user customised as their own. */
  function migrate() {
    ["Company Research Terminal", "Global Macro, Rates & Credit"].forEach(function (n) {
      var k = "app:v5:" + n, d = S.state.dashboards[k];
      if (!d) return;
      delete S.state.dashboards[k];
      d.id = "user:old-" + n.toLowerCase().replace(/[^a-z0-9]+/g, "-");
      d.source = "user"; d.name = n + " (old layout)"; delete d.section;
      S.state.dashboards[d.id] = d;
      if (S.state.last && S.state.last.id === k) S.state.last = null;
    });
  }
  /** Short in-app guide (top bar "?", or the ? key). */
  function openHelp() {
    var el = T.el;
    function sec(title, rows) {          // r[1]: text, a node, or a list of text and nodes
      return el("div", { class: "help-sec" }, [el("h3", null, title)].concat(rows.map(function (r) {
        return el("div", { class: "help-row" }, [el("span", { class: "help-k" }, r[0]), el("span", null, Array.isArray(r[1]) ? r[1] : [r[1]])]);
      })));
    }
    function link(href, text) { return el("a", { class: "help-link", href: href, target: "_blank", rel: "noopener" }, text); }
    var box = el("div", { class: "modal help-box" }, [
      el("div", { class: "help-head" }, [el("b", null, (T.product || "Libre Terminal") + (T.version ? " v" + T.version : "") + ": quick guide"), el("button", { class: "icon-btn", type: "button", title: "Close (Esc)", onclick: function () { m.close(); } }, "✕")]),
      el("div", { class: "help-body" }, [
        sec("Keyboard", [["/ or Ctrl+G", "Go to a ticker, company name, dashboard, tab or dataset"],
          ["s", "Change the Symbol on the current page without jumping to another dashboard"],
          ["Ctrl+K", "Add a widget from the library"],
          ["[  ]", "Previous / next tab"], ["Esc", "Close a maximized card, menu or dialog"], ["?", "This guide"]]),
    sec("Find things", [["Search", "Try a ticker (AAPL, 7203.T, SHEL.L), a venue and ticker (TSX:RY, XSTO:VOLV B), a company name, an SEC CIK or an equity CUSIP. Search topics like cpi or options to find a card. CUSIP:037833CJ7 or a US or Canadian ISIN prefixed with ISIN: opens TRACE lookup. FRED:DGS10 opens the Compare chart, and so does a government yield by country and maturity (US10Y, DE2Y, YIELD:JP10Y)."],
          ["Mnemonics", "Type <TICKER> <CODE> (NVDA FA, AAPL ERN, MSFT OMON, JPM BND, SAP.DE RV, SPY GP) or standalone codes (WEI, WIRP, YCRV, ECO, MOST, EQS, TRACE, CDS, COT, RRG) to jump straight there."],
          ["Pickers", "Symbol, Country and Bank boxes at the top drive linked cards. Clicking a ticker, country, CUSIP, CRD, RSSD or bill id in a table fills them too."]]),
        sec("Work with cards", [["Source: X ▾", "Click the header source to switch providers for the same data or open the source's page."],
          ["↻ Refresh", "Card ↻ bypasses server and browser cache for that card; top-bar ↻ reloads all cards on the current tab; Restart (next to Refresh) restarts the data services if charts or data stop responding."],
          ["Dataset", "Library cards (EIA, BLS, USDA, regional Feds, FFIEC) hold a family of datasets and remember your pick."],
          ["Columns", "Lists open with key columns. ⋯ › Columns shows or hides the rest; Default columns resets."],
          ["⤓ Export", "Copy a table for Excel, download CSV, or save a chart as PNG (exports include source and date; chart PNGs carry a small Libre Terminal footer you can turn off in the same menu)."],
          ["⋯ menu", "Plot a table, flip rows and columns (compact tables up to 60 rows), show settings, or remove the card. Drag header to move, double-click header (or ⤢) to maximize, drag corner to resize."]]),
        sec("Desks & comparisons", [["Watchlist & Comps", "Markets Summary › Overview watchlists (click a name to chart); Company › Overview peer comps with peer median."],
          ["Valuation & Risk", "Company › Growth & Ratios (Valuation bands over 3/5/10Y across P/E, EV/EBITDA, EV/Sales, P/S, P/B, plus DuPont ROE & ROIC) and Company › Price & Peers (risk vs peers)."],
          ["Compare chart", "Markets Summary › Chart and Company › Price & Peers: overlay tickers, FRED: series or YIELD: government yields as % change, ratio or spread, with moving averages."],
          ["Credit & Rates", "Credit › Bond Lookup (TRACE by issuer, ticker or CUSIP), Credit › Spreads (CFTC index CDS & OAS), Rates & Curves › Policy Expectations (OIS-implied policy paths)."],
          ["News & Banking", "News › Markets situation room (newest-first monitor & official releases); Money & Banking (credit quality, FDIC failures, FFIEC Bank Lookup); Indices › Valuation (S&P 500 multiples)."]]),
        sec("API keys & services", [["Keyless & free keys", "Runs keyless by default on the main V5 data service. Optional free FRED, BLS, EIA and Congress.gov keys unlock extra cards (Setup-Keys.cmd or local/api_keys.env, then restart)."],
          ["Data status", "Data Explorers › Data status lists configured keys, card counts, sign-up links, runtime fixes, and any source down upstream."],
          ["Libre Chat (experimental)", "The top-bar Chat button opens Libre Chat, off at every launch: a global room, your own named or private rooms, and encrypted direct messages, for Libre Terminal users only. Closed chats download nothing; room messages are permanent and your key stays in local/chat/."]]),
        sec("Python & AI assistants", [["Python", "The same data from scripts: run .venv-v5\\Scripts\\python.exe, then from openbb import obb; obb.equity.price.historical(\"AAPL\", provider=\"yfinance\").to_df()."],
          ["MCP", "Assistants that support MCP can read the terminal's own audited views through the libre-terminal server (launcher.py mcp), or query the same data service through openbb-mcp; scripts can use launcher.py query. Copy config/mcp.example.json into the assistant's MCP settings and set the folder path in it."]]),
        sec("Feedback & issues", [["Wrong number / bug", [link("https://github.com/samlazs/libre-terminal/issues/new?labels=bug&title=Wrong+number%3A+", "Open an issue"), " with the card, symbol and what you expected."]],
          ["Feedback & ideas", [link("https://github.com/samlazs/libre-terminal/discussions", "GitHub Discussions"), " for suggestions and questions."]]])
      ])
    ]);
    var m = T.modal(box);
  }

  async function restartServices() {
    if (S.restarting) return;
    S.restarting = true;
    var btn = $("btn-restart");
    if (btn) { btn.classList.add("busy"); btn.disabled = true; btn.textContent = "Restarting…"; }
    function restoreBtn() {
      S.restarting = false;
      if (btn) { btn.classList.remove("busy"); btn.disabled = false; btn.textContent = "Restart"; }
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
        active.forEach(function (b) { b.service = "stopped"; watchBackend(b); });
        paintStatus();
        return;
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
        return;
      }
      if (!completed) {
        T.toast("Restart status check timed out — data services are responding, reloading widgets", true);
      } else {
        T.toast("Data services restarted — reloading widgets");
      }
      S.cards.slice().forEach(function (c) {
        if (!c.missing && !loadedFresh[c.backend]) c.refresh(true);
      });
    } catch (e) {
      restoreBtn();
      T.toast("Restart failed: " + T.userText(e, { source: "The terminal" }) + " Details are in local/logs.", true);
      active.forEach(function (b) { b.up = false; b.service = "offline"; watchBackend(b); });
      paintStatus();
    }
  }
  T.restartServices = restartServices;

  /** Stop the whole terminal (data services and the page's server), like Stop.cmd. The layout is saved first. */
  async function stopTerminal() {
    if (S.stopping) return;
    var go = await T.confirm("Stop Libre Terminal? The data services and this page stop. Start it again from the Start menu, " +
      "the Desktop icon or Start.cmd.", "Stop");
    if (!go) return;
    S.stopping = true;
    var btn = $("btn-stop");
    if (btn) { btn.disabled = true; btn.textContent = "Stopping…"; }
    T.toast("Stopping Libre Terminal…");                     // the button is in the ... menu on a narrow bar
    if (!await writer.flush() || writer.pending()) {
      S.stopping = false;
      if (btn) { btn.disabled = false; btn.textContent = "Stop"; }
      return;
    }
    try {
      var res = await T.request("/api/services/stop", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      if (!res.ok) throw T.httpError(res.status, await res.text().catch(function () { return ""; }));
    } catch (e) {
      S.stopping = false;
      if (btn) { btn.disabled = false; btn.textContent = "Stop"; }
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
    S.grid = T.grid($("canvas"), $("canvas-wrap"), { away: awayCard, onChange: function () { touch(); checkAll(); } });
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
    $("btn-help").addEventListener("click", openHelp);
    var aiBtn = $("btn-ai"), keysBtn = $("btn-keys");          // not in the static demo page
    var wsHumanBtn = $("btn-ws-human"), wsAiBtn = $("btn-ws-ai");
    if (aiBtn) aiBtn.addEventListener("click", function () { withAI(function (ai) { ai.toggleDrawer(); }); });
    if (keysBtn) keysBtn.addEventListener("click", function () { withAI(function (ai) { ai.openSettings("keys"); }); });
    if (wsAiBtn) wsAiBtn.addEventListener("click", function () { withAI(function (ai) { ai.openWorkspace(); }); });
    if (wsHumanBtn) wsHumanBtn.addEventListener("click", function () { if (T.ai) T.ai.closeWorkspace(); });
    document.addEventListener("keydown", function (e) {
      var typing = /^(INPUT|TEXTAREA|SELECT)$/.test((e.target && e.target.tagName) || "") || (e.target && e.target.isContentEditable);
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && !e.altKey && String(e.key).toLowerCase() === "a" && $("btn-ai")) {
        if (!document.querySelector(".modal-bg")) { e.preventDefault(); withAI(function (ai) { ai.toggleDrawer(); }); }
      }
      else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); if (!document.querySelector(".modal-bg")) openLibrary(); }
      else if (e.key === "Escape") { var mx = document.querySelector(".w.max"); if (mx && !document.querySelector(".modal-bg")) { mx.classList.remove("max"); S.grid.layout(false); } }
      else if (!typing && !e.ctrlKey && !e.metaKey && !e.altKey && !document.querySelector(".modal-bg")) {
        if (e.key === "?") { e.preventDefault(); openHelp(); }
        else if (e.key === "/") { e.preventDefault(); var g = $("goto"); if (g) { g.focus(); g.select(); } }
        else if (e.key.toLowerCase() === "s") {
          var symIn = document.querySelector('#groups input[data-group-param="symbol"]');
          if (symIn) { e.preventDefault(); symIn.focus(); symIn.select(); }
        }
        else if ((e.key === "[" || e.key === "]") && S.cur && S.cur.tabs.length > 1) {      // previous / next tab
          var ts = S.cur.tabs, i = ts.map(function (t) { return t.id; }).indexOf(S.tabId);
          openTab(ts[(i + (e.key === "]" ? 1 : -1) + ts.length) % ts.length].id);
        }
      }
    });
    // narrow windows: the sidebar folds away below 1200 px (the » button brings it back); the grid reflows (grid.js)
    var wasNarrow = null;
    function fitSidebar() {
      var narrow = window.innerWidth < 1200;
      if (narrow === wasNarrow) return;
      wasNarrow = narrow;
      $("sidebar").classList.toggle("collapsed", narrow);
      $("btn-expand").classList.toggle("hidden", !narrow);
    }
    fitSidebar();
    window.addEventListener("resize", T.debounce(fitSidebar, 150));
    try {
      var resps = await Promise.all([T.request("/api/config"), T.patient("/api/state", {}, T.toast), T.request("/api/dashboards", { timeout: 60000 })]);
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
      if (!sr.ok) { stateUnusable(st && st.detail); if (st.missing) recoverMissing(sr.headers.get("X-State-Base")); }                                  // 503: unreadable, nothing restored
      else if (plainObj(st)) S.state = Object.assign({ v: 4, dashboards: {}, last: null }, st);
      T.migratePrivateState(S.state);
      if (sr.ok && plainObj(st)) {
        var baseToken = sr.headers.get("X-State-Base");
        if (baseToken) LAST_KEY += "." + baseToken.split(".")[0];
      }
      var restored = sr.headers.get("X-State-Notice");
      if (restored) { try { notice(decodeURIComponent(restored)); } catch (e) { /* malformed header */ } }
      S.state.ui = S.state.ui || {}; S.state.ui.collapsed = S.state.ui.collapsed || {};
      if (!gr.ok) notice((gen && gen.detail) || "The built-in dashboards could not be loaded.");
      S.generated = gen.dashboards || [];
      S.dashboardsShown = gr.ok && gr.headers.get("X-Dashboards") || "missing";
      S.layoutRev = S.dashboardsShown === "built" ? gen.layoutRev || "" : "";            // the release whose card ids these dashboards use (see applyUidMoves)
      S.concepts = gen.concepts || {};
      S.columns = gen.columns || {};
      T.colSpec = function (wid) { return S.columns[wid] || null; };
      S.titles = gen.titles || {};
      T.titleOf = function (wid) { return S.titles[wid] || null; };     // plain-language card names (build_dashboards TITLES)
      S.sections = (gen.sections || []).concat([{ id: "sources", name: "By data source" }]);
      if (!S.stateBroken) {
        S.state = cloneVal(S.state);
        writer.start(S.state, baseToken);
        if (S.dashboardsShown === "built") migrate();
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
      if (S.dashboardsShown !== "built" || S.stateBroken) return;
      var v0 = S.state.v || 0, converted = {};
      if (v0 < 4) Object.keys(S.state.dashboards || {}).forEach(function (id) {
        var d = S.state.dashboards[id];
        if (id.indexOf("d:") === 0 && d && d.mode !== "overrides") converted[id] = 1;   // full copies migrateOverrides rebuilds
      });
      var m = migrateViewPrefs();
      var m2 = migrateOverrides();
      var m3 = applyUidMoves(converted);
      sanitizeChartPrefs(S.state);
      T.lastMigration = { viewPrefs: m, overrides: m2, uids: m3 };
      if (m.released.length || m2.migrated.length || m2.released.length || m3.save) T.saveState();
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
    safely(function () { paintSidebar(); T.previewInitial(window.location.search); pollWarmStatus(); });
  }
  T.bootReady = boot();
})(window.T);
