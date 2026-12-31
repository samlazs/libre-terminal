/* The set of dashboards on screen, and the change to the set built on this computer once it is there. Card ids are places in a set
 * (terminal/start_state.py), so what the user changes on cards before that waits on this page and is saved by itself afterwards.
 * app: the page's own parts, handed over by app.js. */
(function (T) {
  "use strict";
  var copy = function (x) { return x === undefined ? undefined : JSON.parse(JSON.stringify(x)); };
  var DRAFT = "terminal.unsaved";
  var words = T.dashboardWords = {
    preparing: "The dashboards are still being prepared, which takes about a minute. Your changes are kept on this page and saved as soon as that is done.",
    failed: ["The dashboards could not be prepared", ". Your changes are kept on this page, but not saved. Press Restart, at the foot of the sidebar or in the menu of the top bar, to try again."],
    changed: ["The dashboards turned out different from the ones on this page, so your changes to ", " cannot be saved. Download your draft, then reload the page."],
    lost: "Changes made before the page was reloaded could not be kept: ", cards: "the dashboards are different now.", work: "the saved work is another one now."
  };

  T.dashboardSet = function (app) {
    var S = app.S, timer = null, looking = null, job = {}, stuck = "", pristine = {}, rev = "";
    var LOOK_AGAIN = 60000;                                 // the built set is on screen: a newer one comes after a change of keys or packages

    /** The release whose card ids a set has, "" when it does not say. The built set says it only if saved work is to follow it. */
    function revOf(gen, source) { return source === "built" ? gen.layoutRev || "" : gen.cardRev || ""; }
    /** Use this set from now on. source: "built", "bundled", "earlier" or "missing" (the header X-Dashboards). tag: its ETag. */
    function show(gen, source, tag) {
      rev = String(tag || "").replace(/^W\//, "").replace(/-gz"$/, '"');      // compressed, the tag says so
      S.generated = gen.dashboards || [];
      S.dashboardsShown = source;
      S.cardRev = revOf(gen, source);
      S.layoutRev = source === "built" ? S.cardRev : "";                // what saved work is moved to (applyUidMoves)
      S.guide = gen.guide || {};                                       // what each page is about (pages.js)
      S.concepts = gen.concepts || {};
      S.columns = gen.columns || {};
      S.titles = gen.titles || {};
      S.sections = (gen.sections || []).concat([{ id: "sources", name: "By data source" }]);
      pristine = {};
    }

    /**
     * Saved work as this set shows it. The bundled set has the ids that the built one will have, so older work is moved to them here, on
     * the page only. On an earlier set nothing is moved. New work takes the ids of what is on screen.
     */
    function prepare(st) {
      if (S.dashboardsShown === "built") return st;
      if (S.dashboardsShown === "bundled") {
        S.layoutRev = S.cardRev;
        try { app.migrate(st); } finally { S.layoutRev = ""; }
      } else if (st.uidrev == null && S.cardRev && !app.cardPrefs(st)) st.uidrev = S.cardRev;
      return st;
    }
    /** The saved work without anything the user changed on this page. */
    function untouched(base) {
      var key = JSON.stringify(base);
      if (pristine.key !== key) pristine = { key: key, doc: prepare(copy(base)) };
      return pristine.doc;
    }
    /** The dashboards whose cards the user changed. */
    function edited(base, doc) {
      var was = untouched(base), out = {};
      T.CARD_KEYS.slice(2).forEach(function (k) {
        Object.keys(Object.assign({}, was[k], doc[k])).forEach(function (id) {
          if (T.cardText({ x: (was[k] || {})[id] }) !== T.cardText({ x: (doc[k] || {})[id] })) out[id] = 1;
        });
      });
      var a = (was.private || {}).wlsel || {}, b = (doc.private || {}).wlsel || {};
      Object.keys(Object.assign({}, a, b)).forEach(function (k) { if (a[k] !== b[k]) out[k.slice(0, k.lastIndexOf(":"))] = 1; });
      return Object.keys(out);
    }
    function idsOf(generated, id) {
      var out = {}, d = generated.find(function (x) { return x.id === id; });
      (d && d.tabs || []).forEach(function (t) { (t.items || []).forEach(function (it) { out[it.uid] = it.backend + ":" + it.widgetId; }); });
      return out;
    }
    /** What the changed cards were on the set they were changed on. */
    function mark(base, doc) {
      var ids = {};
      edited(base, doc).forEach(function (id) { if (id.indexOf("d:") === 0) ids[id] = idsOf(S.generated, id); });
      return { ids: ids, rev: S.cardRev, uidrev: doc.uidrev };
    }
    /** The changed dashboards on which a card id means another card in `gen`. Older ids move along like any older layout, if all of the work has them. */
    function strangers(m, gen, to) {
      return Object.keys(m.ids).filter(function (id) {
        if (to && m.uidrev !== to) return !m.rev || m.uidrev !== m.rev;
        var now = idsOf(gen.dashboards || [], id);
        return Object.keys(m.ids[id]).some(function (uid) { return m.ids[id][uid] !== now[uid]; });
      });
    }

    /** The built set is there. Nothing on screen is drawn again unless it changed. */
    function arrive(gen, tag) {
      var writer = app.writer(), base = writer.accepted(), doc = JSON.parse(app.serialize()), mine = edited(base, doc);
      var wrong = strangers(mark(base, doc), gen, revOf(gen, "built"));
      if (wrong.length) {
        if (S.dashboardsShown === "built") { writer.flush(); return false; }         // saved on the set they were made on; the newer one comes after that
        stuck = words.changed[0] + wrong.map(function (id) { return T.quote(T.names.desk(id, [doc])); }).join(", ") + words.changed[1];
        writer.flush();
        return;
      }
      if (!mine.length) {                                      // as it is in the file, not as the set before showed it
        T.CARD_KEYS.forEach(function (k) { if (base[k] === undefined) delete doc[k]; else doc[k] = copy(base[k]); });
        if (base.private.wlsel) doc.private.wlsel = copy(base.private.wlsel); else delete doc.private.wlsel;
      }
      var id = S.cur && S.cur.id, find = function () { return JSON.stringify(S.generated.find(function (d) { return d.id === id; })); }, was = find();
      show(gen, "built", tag);
      var moved = app.migrate(doc);
      if (id) app.takeIn(doc);
      if (!id || find() !== was) app.reopen();
      S.notices = (S.notices || []).filter(function (text) { return text !== S.noSet; });
      app.paint();
      if (moved || mine.length) T.saveState(); else writer.flush();
    }
    function next(ms) { clearTimeout(timer); timer = setTimeout(look, ms); }
    /** Ask whether the built set is there, or a newer one than the page has, and take it. */
    function look() {
      if (looking || stuck || S.stateBroken) return looking;
      clearTimeout(timer);
      var had = S.dashboardsShown === "built", wait = LOOK_AGAIN;
      if (had && (!rev || document.hidden)) return looking;             // asked again when the page is seen
      looking = (async function () {
        try {
          var r = await T.request("/api/services", { timeout: 4000 }), before = why();
          job = r.ok && (await r.json()).dashboards || job;
          if (had && job.shown === "built" && job.rev && job.rev !== rev && app.busy()) { wait = 5000; return; }
          if (job.shown === "built" && (!had || job.rev && job.rev !== rev)) {
            var g = await T.request("/api/dashboards", { timeout: 60000 }), gen = g.ok && g.headers.get("X-Dashboards") === "built" && await g.json();
            if (gen && had) await app.definitions();                      // a card of the newer set may be new to this page
            if (gen) { await app.writer().idle(); if (arrive(gen, g.headers.get("ETag")) === false) wait = 1000; return; }
          }
          if (why() !== before && app.writer().pending()) app.writer().flush();
        } catch (e) { /* asked again below */ }   // lt-allow: the page server is away or starting
      })().finally(function () {
        looking = null;
        if (!stuck) next(S.dashboardsShown === "built" ? wait : preparing() ? 2000 : 15000);
      });
      return looking;
    }
    function preparing() { return !job.state || /^(none|waiting|building)$/.test(job.state) || job.shown === "built"; }
    /** Why changes to cards are not saved now. */
    function why() { return stuck || (preparing() ? words.preparing : words.failed.join(job.state === "failed" && job.why ? " (" + job.why + ")" : "")); }

    // A reload of this tab keeps what is not saved yet. It is gone with the tab.
    function store(draft) {
      try {
        if (draft) sessionStorage.setItem(DRAFT, JSON.stringify(Object.assign(mark(draft.base, draft.doc), draft)));
        else sessionStorage.removeItem(DRAFT);
      } catch (e) { /* the browser asks before it leaves the page */ }   // lt-allow: no storage, or too large for it
    }
    /** What this tab had not saved when it was reloaded, for the same saved work and the same cards; else null. */
    function kept(tag, gen, source) {
      var d = null;
      try { d = JSON.parse(sessionStorage.getItem(DRAFT) || "null"); } catch (e) { return null; }
      if (!d) return null;
      var same = tag && d.token && d.base && d.doc && d.ids && d.token.split(".")[0] === tag.split(".")[0];
      if (same && !strangers(d, gen, revOf(gen, source)).length) return d;
      store(null);
      app.notice(words.lost + (same ? words.cards : words.work));
      return null;
    }
    return { show: show, prepare: prepare, look: look, store: store, kept: kept,
      /** Did the user change something about cards that waits for the built set? */
      waits: function (base, doc) { return edited(base, doc).length > 0; },
      why: function () { return { retry: preparing() && !stuck, detail: why() }; } };
  };
})(window.T);
