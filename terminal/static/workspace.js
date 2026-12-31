/* The page while saved work changes under it: take in what another window saved, and bring back what was deleted.
 * app: the page's own parts (state, cards, painters), handed over by app.js. */
(function (T) {
  "use strict";
  var el = T.el;
  var copy = function (x) { return x === undefined ? undefined : JSON.parse(JSON.stringify(x)); };
  var record = function (x) { return !!x && typeof x === "object" && !Array.isArray(x); };
  /** Comparable text: the order of the keys says nothing. */
  var text = function (x) {
    return JSON.stringify(x === undefined ? null : x, function (k, v) {
      return record(v) ? Object.keys(v).sort().reduce(function (o, n) { o[n] = v[n]; return o; }, {}) : v;
    });
  };
  var differ = function (a, b) { return JSON.stringify(a) !== JSON.stringify(b) && text(a) !== text(b); };
  var has = function (o, k) { return !!o && Object.prototype.hasOwnProperty.call(o, k); };
  var BAGS = ["cardview", "srcsel", "viewsel", "colsel", "libsel"];

  /**
   * Bring `host[key]` to `next` without replacing the objects that are already there: an open dialog, a card or a menu
   * holds them, and an edit made through an object that left the saved state would be lost without a word.
   */
  function patch(host, key, next) {
    var now = host[key];
    if (!differ(now, next)) return;
    if (next === undefined) delete host[key];
    else if (record(now) && record(next) && !has(next, "reviewed_at_utc")) {
      Object.keys(now).forEach(function (k) { if (!has(next, k)) delete now[k]; });
      Object.keys(next).forEach(function (k) { patch(now, k, next[k]); });
    } else if (key === "watchlists" && Array.isArray(now) && Array.isArray(next)) {
      host[key] = next.map(function (row) {
        var box = { row: now.find(function (r) { return r.id === row.id; }) };
        patch(box, "row", row);
        return box.row;
      });
    } else host[key] = copy(next);
  }
  /** Give an object the content of another one and keep its identity. */
  function become(item, next) {
    Object.getOwnPropertyNames(item).forEach(function (k) { delete item[k]; });
    return Object.assign(item, next);
  }

  T.workspace = function (app) {
    var S = app.S, docValue = new WeakMap(), asked = null;       // asked: the open question about a dashboard deleted elsewhere
    /** A pick is saved per dashboard in state.groups. The dashboard's own copy keeps the value it was read with. */
    function groupValue(id, g) {
      var picks = S.state.groups && S.state.groups[id];
      return has(picks, g.name) ? picks[g.name] : docValue.has(g) ? docValue.get(g) : g.value;
    }
    // What a card shows, apart from its place: its row in the layout, its settings and the list behind it.
    function rowOf(doc, id, tid, uid) {
      var d = doc.dashboards[id] || {}, ov = (d.overrides || {})[tid] || {}, own = (d.tabs || []).find(function (t) { return t.id === tid; });
      var find = function (rows) { return (rows || []).find(function (r) { return r.uid === uid; }); };
      var row = Object.assign({}, find(own && own.items) || find(ov.added) || (ov.cards || {})[uid]);
      ["x", "y", "w", "h", "sig"].forEach(function (k) { delete row[k]; });
      return row;
    }
    function settingsOf(doc, id, uid) {
      return BAGS.map(function (k) { return ((doc[k] || {})[id] || {})[uid] || null; });
    }
    function lookOf(doc, id, tid, uid) { return text([rowOf(doc, id, tid, uid), settingsOf(doc, id, uid)]); }
    function listOf(card) {
      return card.usesLists && card.usesLists() ? text([T.lists.current(card.item).symbols, card.def.symbolList === "peers" ? T.privateState().peers : 0]) : "";
    }

    /** Put the changed parts of `fresh` into the open tab. Cards that did not change are not touched at all. */
    function graftTab(tab, fresh, looks, next) {
      var id = S.cur.id, was = new Map(tab.items.map(function (it) { return [it.uid, it]; })), moved = false;
      var added = [], changed = [], items = fresh.items.map(function (f) {
        var it = was.get(f.uid);
        if (!it) { added.push(f); return f; }
        was.delete(f.uid);
        if (looks.get(f.uid) !== lookOf(next, id, tab.id, f.uid)) { changed.push(it); moved = true; return become(it, f); }
        ["x", "y", "w", "h"].forEach(function (k) { if (it[k] !== f[k]) { it[k] = f[k]; moved = true; } });
        return it;
      });
      become(tab, Object.assign({}, fresh, { items: items }));
      if (!moved && !added.length && !was.size) return false;
      was.forEach(function (it) {
        S.cards = S.cards.filter(function (c) { if (c.item === it) c.destroy(); return c.item !== it; });
        S.grid.drop(it);
      });
      changed.forEach(app.redraw);
      added.forEach(app.show);
      S.grid.layout(true);
      return true;
    }
    function paint(before, cardsChanged) {
      var now = looksOfPage();
      if (now.title !== before.title) app.paintTitle();
      if (now.side !== before.side) app.paintSidebar();
      if (now.tabs !== before.tabs) app.paintTabs();
      if (now.groups !== before.groups || cardsChanged) app.paintGroups();
      if (cardsChanged) app.paintCards();
    }
    function looksOfPage() {
      var d = S.cur || { tabs: [], groups: [] };
      return {
        title: text([d.name, d.description]),
        side: text([S.cur && S.cur.id, S.state.ui && [S.state.ui.collapsed, S.state.ui.setup], Object.keys(S.state.dashboards).map(function (k) { return [k, S.state.dashboards[k].name]; })]),
        tabs: text([d.tabs.map(function (t) { return [t.id, t.name]; }), S.state.ui && S.state.ui.setup]),
        groups: text(d.groups.map(function (g) { return Object.assign({}, g, { value: 0 }); }))
      };
    }

    /**
     * The accepted document `next` becomes this window's state. Nothing on screen is drawn again unless it changed, and
     * the dashboard, tab, pick, scroll and cursor of this window stay. settled: this window asked for it (own deletion or undo).
     */
    function takeIn(next, settled) {
      var was = JSON.parse(app.serialize()), id = S.cur && S.cur.id, tab = app.tab(), before = looksOfPage();
      var lists = new Map(S.cards.map(function (c) { return [c, listOf(c)]; }));
      var looks = new Map((tab ? tab.items : []).map(function (it) { return [it.uid, lookOf(was, id, tab.id, it.uid)]; }));
      app.keys().concat(["v", "last", "private"]).forEach(function (k) { if (k !== "dashboards") patch(S.state, k, next[k]); });
      S.state._rev = next._rev;
      app.clean(S.state);
      var touched = id && BAGS.some(function (k) { return differ((was[k] || {})[id], (next[k] || {})[id]); });
      new Set(Object.keys(was.dashboards).concat(Object.keys(next.dashboards))).forEach(function (k) {
        if (!differ(was.dashboards[k], next.dashboards[k])) return;
        if (k === id) touched = true;
        else if (next.dashboards[k]) S.state.dashboards[k] = copy(next.dashboards[k]);
        else delete S.state.dashboards[k];
      });
      var cardsChanged = false;
      if (touched) {
        var live = S.cur, own = S.state.dashboards[id] === live;
        if (next.dashboards[id]) S.state.dashboards[id] = copy(next.dashboards[id]); else delete S.state.dashboards[id];
        var fresh = app.find(id);
        if (!fresh) { gone(live, was, settled); return; }
        if (asked && asked.id === id) asked.close("back");       // undone over there: nothing left to ask
        cardsChanged = graft(live, fresh, tab, looks, next);
        if (own || S.state.dashboards[id] === fresh) S.state.dashboards[id] = live;
      }
      if (S.cur && !app.tab()) { if (!settled) T.toast("The tab " + T.quote(tab ? tab.name : "") + " was deleted in the other window."); app.openTab(S.cur.tabs[0].id); app.paintSidebar(); app.paintTitle(); }
      else paint(before, cardsChanged);
      S.cards.forEach(function (c) { if (c.listsChanged && lists.has(c) && lists.get(c) !== listOf(c)) c.listsChanged(); });
      document.dispatchEvent(new CustomEvent("saved-work"));
    }
    function graft(live, fresh, tab, looks, next) {
      var tabs = new Map(live.tabs.map(function (t) { return [t.id, t]; }));
      var picks = new Map(live.groups.map(function (g) { return [g.name, g]; })), cardsChanged = false;
      var groups = fresh.groups.map(function (g) {
        var kept = picks.get(g.name), saved = g.value, value = kept && kept.value;
        if (kept) { become(kept, g); kept.value = value; g = kept; }
        docValue.set(g, saved);
        return g;
      });
      if (!fresh.tabs.length) fresh.tabs.push({ id: "main", name: "Main", items: [] });
      var order = fresh.tabs.map(function (t) {
        T.grid.compact(t.items, null);                         // the grid packs a tab when it opens
        var kept = tabs.get(t.id);
        if (!kept) return t;
        if (kept === tab) cardsChanged = graftTab(kept, t, looks, next); else become(kept, t);
        return kept;
      });
      become(live, Object.assign({}, fresh, { tabs: order, groups: groups }));
      return cardsChanged;
    }
    /** The dashboard on screen is gone. Say so and offer it back before this window moves on. */
    async function gone(live, was, settled) {
      var id = live.id, answer = settled ? "other" : await T.choose("The dashboard " + T.quote(live.name) + " was deleted in the other window.",
        "Undo, bring " + T.quote(live.name) + " back", "Close it here too", function (finish) { asked = { id: id, close: finish }; });
      asked = null;
      if (S.cur !== live) return;
      if (answer === "back") { T.toast("The other window brought " + T.quote(live.name) + " back."); return; }
      if (answer === "mine") {
        if (S.state.dashboards[id]) return;                    // the other window brought it back meanwhile, maybe changed
        S.state.dashboards[id] = live;
        BAGS.concat("groups").forEach(function (k) {
          if ((was[k] || {})[id]) (S.state[k] = S.state[k] || {})[id] = was[k][id];
        });
        var pins = (was.private || {}).wlsel || {}, now = T.privateState();
        Object.keys(pins).forEach(function (k) {
          if (k.slice(0, id.length + 1) === id + ":") (now.wlsel = now.wlsel || {})[k] = pins[k];
        });
        T.saveState(); app.paintSidebar();
        return;
      }
      S.cur = null;
      app.openDefault();
    }

    // ---------- undo ----------
    var done = [], burst = null, bar = null, asking = false, turn = 0;
    function hide() { if (bar) bar.close(); bar = null; }
    /** Drop every deletion that a restore or the other window has already dealt with: undoing it would change nothing. */
    function prune() {
      if (!done.length || !S.state) return;
      var now = JSON.parse(app.serialize());
      done = done.filter(function (d) {
        var r = T.mergeEdits(JSON.parse(d.after), JSON.parse(d.before), now);
        return r.conflicts.length || differ(Object.assign(r.state, { _rev: now._rev, last: now.last }), now);
      });
    }
    function show(lead) {
      hide();
      prune();
      var last = done[done.length - 1];
      if (!last) { if (lead) T.toast(lead); return; }
      var byKey = document.activeElement === document.body && T.byKeyboard;
      bar = T.offer((lead ? lead + ". Before that you deleted " : "Deleted ") + last.what, "Undo", undo, byKey);
    }
    /** what: the words for it. before, after: the whole work on both sides of the deletion. at: where to look again. */
    function offer(what, before, after, at) {
      turn++;
      done.push({ what: what, before: before, after: after, at: at });
      if (done.length > 10) done.shift();
      show();
    }
    /**
     * Put the last deletion back into the work as it is now, so whatever was saved in between stays. What was changed since
     * at the same place is asked about, like every other clash. Closing the question leaves all as it is, and the offer open.
     */
    async function undo() {
      if (asking) return;
      var last = done.pop(), now, decided;
      hide();
      if (!last || S.stateBroken) return;
      var after = JSON.parse(last.after), before = function () { return JSON.parse(last.before); }, mine = ++turn;
      asking = true;
      try {
        do {
          now = app.serialize();
          decided = await T.decideEdits(after, before, JSON.parse(now));
        } while (decided && now !== app.serialize());          // another window saved while the question was open
      } finally { asking = false; }
      if (S.stateBroken) return;
      if (!decided) { done.push(last); show(); return; }
      var live = JSON.parse(now);
      decided.state._rev = live._rev;
      if (!differ(decided.state, live)) { show(); return; }    // the answer was to leave it as it is
      takeIn(copy(decided.state), true);
      T.saveState();
      if (last.at && S.state && (!S.cur || S.cur.id !== last.at[0] || (last.at[1] && S.tabId !== last.at[1]))) app.open(last.at[0], last.at[1]);
      if (!await T.writer.settled()) return;                   // the save line says why
      if (turn === mine) show("Brought back " + last.what); else T.toast("Brought back " + last.what);
    }
    document.addEventListener("keydown", function (e) {
      T.byKeyboard = true;
      if (!bar || !bar.el.isConnected || !(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || String(e.key).toLowerCase() !== "z") return;
      if (/^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) && e.target.value || e.target.isContentEditable) return;
      e.preventDefault(); undo();
    });
    document.addEventListener("pointerdown", function () { T.byKeyboard = false; }, true);

    /** Settings that would be lost with the card. A shipped card as shipped has none. */
    function ownSettings(item) {
      var doc = JSON.parse(app.serialize()), row = rowOf(doc, S.cur.id, S.tabId, item.uid);
      if (settingsOf(doc, S.cur.id, item.uid).some(Boolean) || row.title || (T.privateState().wlsel || {})[S.cur.id + ":" + item.uid]) return true;
      return !!(row.params && Object.keys(row.params).length || row.chart);
    }
    return {
      takeIn: takeIn, groupValue: groupValue,
      /** Before a page shows another value in a picker than its dashboard was read with: what the dashboard itself holds. */
      docHeld: function (g) { if (!docValue.has(g)) docValue.set(g, g.value); },
      offer: offer, undo: undo,
      /** After a restore or an import. all: the work was put back to a copy, so older deletions are no longer on offer. */
      forget: function (all) { if (all) done = []; else prune(); hide(); },
      last: function () { prune(); return done.length ? done[done.length - 1].what : ""; },
      /** Run a deletion on the open dashboard and offer it back. keep: a recovery copy of the state before it. */
      remove: function (what, item, act) {
        var before = app.serialize(), at = [S.cur.id, S.tabId], where = what + " on " + T.quote(S.cur.name), writer = T.writer;
        var going = item && burst && burst.serial === writer.serial() && Date.now() - burst.at < 60000;
        if (!going && (!item || ownSettings(item))) { writer.keep(where); burst = item ? {} : null; } else if (!going) burst = null;
        act();
        if (burst) { burst.serial = writer.serial(); burst.at = Date.now(); }
        offer(what, before, app.serialize(), at);
      }
    };
  };
  /** Say that something was added or changed only once the file has it. The save line speaks when it does not. */
  T.whenSaved = async function (msg) { if (await T.writer.settled()) T.toast(msg); };
})(window.T);

/** Attach the page to its writer once. Keep the same desk through saves, imports and other-window edits. */
window.T.layoutWorkspace = function (page, layouts) {
  "use strict";
  var T = window.T;
  var { S, paintStatus, notice, $, el, findDashboard,
    curTab, openDashboard, openTab, openDefault, paintTitle, paintTabs,
    paintGroups, paintSidebar, paintFold, paintEmpty, checkAll, showItem,
    routeItem, replaceCard, currentFrame, dialog } = page;
  var { sanitizeChartPrefs, applyPrefs, migrateSaved, hasUidPrefs, diffDashboard, sameAsDefault,
    hasOwn, cloneVal, savedDashboards, UID_PREFS, cardSig, remapDashUids,
    cmpRev, applyUidMoves, normJson, mergeDashboard, plainObj, pickSections,
    LAYOUT_KEYS } = layouts;

  /** The saved layout cannot be used: show the defaults, say why, and never save over the file in this window. */
  function stateUnusable(detail, choice) {
    if (S.stateBroken) return;
    S.stateBroken = true;
    S.recovery = choice;
    if (choice) paintStatus(); else
    notice((detail || "Your saved layout could not be read.") + " The default layout is shown and nothing is saved in this window.");
    $("save-status").className = "unsaved"; $("save-status").textContent = T.stateWords.failed;
  }
  /** At start, while another program holds the saved work: say so and wait. The page is not drawn without it. */
  function heldAtStart(detail, blocked) {
    if (S.recovery && S.recovery.textContent.indexOf(detail) === 0) return;
    S.recovery = el("div", null, [detail, " ", blocked ? el("button", { class: "btn", type: "button", onclick: T.askNow }, T.stateWords.again) : null]);
    paintStatus();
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
  var sets = T.dashboardSet({
    S: S, writer: function () { return writer; }, serialize: function () { return T.serializeState(); }, notice: notice, paint: function () { paintStatus(); paintSidebar(); },
    /** Something is open or being typed that a redrawn dashboard would take away. */
    busy: function () {
      var at = document.activeElement;
      return !!document.querySelector(".modal-bg, .menu, .pop") || !!at && /^(INPUT|TEXTAREA|SELECT)$/.test(at.tagName) && !!at.closest("#canvas, #groups");
    },
    definitions: function () { return Promise.all(S.backends.filter(function (b) { return b.up; }).map(page.loadBackend)); },
    migrate: migrateSaved, cardPrefs: function (st) { return hasUidPrefs(st); }, takeIn: function (st) { desk.takeIn(st, true); },
    reopen: function () { if (S.view) return page.again(); var f = S.cur && currentFrame(); if (!f || !openDashboard(f.dash, f.tab, true, f.groups, f, f.refs)) openDefault(); }
  });
  function adoptState(st, how) {
    sets.prepare(st);
    if (how) return desk.takeIn(st, how === "own");
    S.state = Object.assign({ v: 4, dashboards: {}, last: null }, st);
    T.migratePrivateState(S.state);
    S.state.ui = S.state.ui || {}; S.state.ui.collapsed = S.state.ui.collapsed || {};
    if (T.appearance) T.appearance.restore();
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
    waits: sets.waits, why: sets.why, look: sets.look, store: sets.store, notNow: function (text) { T.toast(text, true, 6000); },
    problem: function (detail) {
      if (S.saveProblem !== detail) { S.saveProblem = detail; paintStatus(); }
    },
    notice: notice, saved: function (doc) { T.noteSave(S.stateScope, doc); }, download: function (doc) { T.download("private-draft.json", JSON.stringify(doc), "application/json"); }
  });
  T.saveState = writer.mark;

  /** The user changed the layout or a widget: built-in dashboards save per-card overrides, others keep a full copy. */
  function touch(moved) {
    if (S.cur && S.cur.source === "desk") return T.desks.changed(moved);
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
  /** Ticker / country choices are remembered per dashboard without turning it into a private copy. */
  function rememberGroup(g) {
    if (S.previewing) return;
    if (!S.cur) return;
    var all = S.state.groups = S.state.groups || {}, kept = all[S.cur.id] = all[S.cur.id] || {};
    if (g.name in kept && JSON.stringify(kept[g.name]) === JSON.stringify(g.value)) return;       // saved already, as on the way back to a page
    kept[g.name] = g.value;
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
  function scopeLastKey(token) { LAST_KEY += "." + token.split(".")[0]; }
  function remember() {
    if (S.previewing || S.cur && S.cur.source === "desk") return;
    var v = S.cur ? { id: S.cur.id, tab: S.tabId } : null;
    try { localStorage.setItem(LAST_KEY, JSON.stringify(v)); } catch (e) { }  // lt-allow: private mode: S.lastSeen keeps it in memory
    S.lastSeen = v;
  }
  function lastSeen() {
    if (S.lastSeen !== undefined) return S.lastSeen;
    try { var v = JSON.parse(localStorage.getItem(LAST_KEY) || "null"); if (v && v.id) return v; } catch (e) { }  // lt-allow: unreadable: the saved state says where
    return S.state.last || null;
  }

  // ---------- layout import ----------
  var IMPORT_MAX = 5 * 1024 * 1024;
  var PRIVATE_KEYS = ["watchlists", "watchlist", "wlsel", "recent", "peers", "notes", "checkpoint", "checkpoints"];
  var RESERVED = PRIVATE_KEYS.concat(["private", "reviewed_at_utc", "reviewed_symbols", "research", "activeListId"]);
  var LAYOUT_FORMAT = "libre-terminal-layouts-v1", BACKUP_FORMAT = "libre-terminal-private-v1";
  var BAD_KEYS = ["__proto__", "constructor", "prototype"];
  function privateField(key, value) {
    // "research" also identifies a collapsible sidebar section.
    return /^(?:holdings|portfolio|positions|api[_-]?keys?|keys|secrets?|password|credentials?|reviewed|filingReviews|screens|access_token)$/i.test(key) || RESERVED.indexOf(key) >= 0 && !(key === "research" && typeof value === "boolean");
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
    if (out.ui) out.ui = pickSections(out.ui, ["collapsed", "pngAttribution", "style"]);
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
    if (!backup && !portable && (hasOwn(parsed, "format") || !LAYOUT_KEYS.concat(PRIVATE_KEYS).some(function (k) { return hasOwn(parsed, k); }))) {
      return { ok: false, error: "This file was not made by Libre Terminal, or comes from a newer version." };
    }
    if (backup !== !!restorePrivate) {
      return { ok: false, error: backup ? "This is a private backup. Open it with “Restore…” next to Private backup in Settings › Data."
        : "This file holds layouts, not a private backup. Open it with “Import…” next to Layouts in Settings › Data." };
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
    var st = cloneVal(target), data = cloneVal(incoming), p = data.private, clashes = 0;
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
      if (old && normJson(old) === normJson(l)) return false;
      if (old) clashes++;
      if (old && both) spot = spotFor(lists, knownLists, newLists, "l", from, text);
      else if (!old && knownLists[text]) spot = { id: knownLists[text], there: true };
      if (spot) {
        listTo[from] = spot.id;
        if (spot.there) return false;
        l.id = spot.id;
        if (!l.name.endsWith(w.copy)) l.name += w.copy;
      }
      return true;
    });
    Object.keys(data.dashboards || {}).forEach(function (id) {
      var d = data.dashboards[id], prior = st.dashboards[id], own = d.source === "user", spot;
      var tpl = own ? null : S.generated.find(function (x) { return x.id === id; });
      var name = d.name || (tpl && tpl.name) || id;
      if (prior && normJson(prior) === normJson(d)) return;
      if (prior && own && !adding) clashes++;
      if (prior && (adding || (own && both))) {
        if (!own) {
          if (!tpl) throw Error("missing template");
          d = data.dashboards[id] = cloneVal(mergeDashboard(tpl, d));
          d.source = "user"; d.name = d.name || name;
        }
        spot = spotFor(st.dashboards, knownDesks, newDesks, "user:", id, bare(d));
      } else if (!prior && own && knownDesks[bare(d)]) spot = { id: knownDesks[bare(d)], there: true };
      if (!spot) return;
      deskTo[id] = spot.id;
      delete data.dashboards[id];
      if (spot.there) return;
      d.id = spot.id;
      d.name = name.endsWith(w.copy) ? name : name + w.copy;
      data.dashboards[d.id] = d;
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
    }
    T.mergeLayoutImport(st, data);
    return { state: st, clashes: clashes };
  }
  T.importPlan = importPlan;
  var restore = T.restoreWork({ S: S, writer: writer, dialog: dialog, keys: LAYOUT_KEYS, serialize: function () { return T.serializeState(); },
    pick: function (doc) { return pickSections(doc, LAYOUT_KEYS); }, migrate: migrateCandidate, settled: function (all) { desk.forget(all); if (all) page.forgetPicks(); } });
  T.previewWork = function (data) { return restore.preview(data, "restore"); };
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
          if (Object.keys(data).length) restore.preview(data, "import").then(function (ok) { if (ok) return restore.preview({ private: personal }, "private"); });
          else restore.preview({ private: personal }, "private");
        } else restore.preview(data, restorePrivate ? "private" : "import");
      };
      rd.readAsText(f);
    });
    document.body.appendChild(inp);
    inp.click();
  }

  return {
    rememberGroup, forgetGroup, lastSeen, touch, desk, remember,
    writer, importLayouts, restore, RESERVED, heldAtStart, stateUnusable,
    sets, scopeLastKey
  };
};
