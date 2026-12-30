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
    var S = app.S, docValue = new WeakMap();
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
        side: text([S.cur && S.cur.id, S.state.ui && S.state.ui.collapsed, Object.keys(S.state.dashboards).map(function (k) { return [k, S.state.dashboards[k].name]; })]),
        tabs: text(d.tabs.map(function (t) { return [t.id, t.name]; })),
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
        "Undo, bring " + T.quote(live.name) + " back", "Close it here too");
      if (S.cur !== live) return;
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
    function show(lead) {
      hide();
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
      takeIn: takeIn, groupValue: groupValue, offer: offer, undo: undo,
      last: function () { return done.length ? done[done.length - 1].what : ""; },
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
