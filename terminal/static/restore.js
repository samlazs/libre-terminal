/* Going back to saved work: the list of copies, what a copy or a file would change, and a saved file that is gone. */
(function (T) {
  "use strict";
  var el = T.el;
  var BAGS = ["groups", "cardview", "srcsel", "viewsel", "colsel", "libsel"];
  var w = T.restoreWords = {
    title: "Restore saved work", none: "No saved copies yet.", preview: "Preview", apply: "Apply", missing: "Add what is missing", all: "Replace",
    unavailable: "Could not list saved copies. Check the folder and try again.", unreachable: "The app is not answering. Try again.",
    gone: "This copy was cleaned away to make room for newer ones. Choose another.", choose: "Choose what to restore",
    layouts: " Dashboards", personal: " Lists, notes, pins and reviews",
    both: " When a list or a dashboard differs, keep both. Clear to replace yours.",
    private: "Restore a private backup", layout: "Import layouts", nothing: "Everything is already there. Nothing was changed.",
    unmatched: "The layout version, card or list could not be matched safely. Keep the original file.",
    groups: { replaced: "Will be replaced", removed: "Will be removed", added: "Will be added", stays: "Stays as it is" }
  };
  function count(n, one, many) { return n ? n + " " + (n === 1 ? one : many || one + "s") : ""; }
  function join(parts) { return parts.filter(Boolean).join(", "); }
  function record(x) { return !!x && typeof x === "object" && !Array.isArray(x); }
  function text(x) {
    return JSON.stringify(x === undefined ? null : x, function (k, v) {
      return record(v) ? Object.keys(v).sort().reduce(function (o, n) { o[n] = v[n]; return o; }, {}) : v;
    });
  }
  function keys(a, b) { return Array.from(new Set(Object.keys(a || {}).concat(Object.keys(b || {})))); }

  // ---------- what a change does, from the work before and after it ----------
  /** Everything `a` holds is in `b` as it was: something was added at most. */
  function grows(a, b) {
    return a === undefined || text(a) === text(b) || record(a) && record(b) && Object.keys(a).every(function (k) { return grows(a[k], b[k]); });
  }
  /** The tabs and cards a saved dashboard adds, and the shipped ones it takes off. */
  function inside(d) {
    var out = { tabs: new Map(), cards: new Map(), offTabs: new Set((d || {}).hiddenTabs), off: new Set() };
    ((d || {}).tabs || []).forEach(function (t) {
      out.tabs.set(t.id, t.name);
      (t.items || []).forEach(function (i) { out.cards.set(i.uid, t.id); });
    });
    Object.keys((d || {}).overrides || {}).forEach(function (tid) {
      var o = d.overrides[tid] || {};
      (o.added || []).forEach(function (i) { out.cards.set(i.uid, tid); });
      Object.keys(o.cards || {}).forEach(function (uid) { if (o.cards[uid].hidden) out.off.add(uid); });
      (o.hidden || []).forEach(function (uid) { out.off.add(uid); });
    });
    return out;
  }
  /** What `x` shows and `y` does not, by name: tabs with their cards, then single cards. */
  function lost(id, x, y, docs) {
    var a = inside(x), b = inside(y), tabs = [], cards = [];
    a.tabs.forEach(function (name, tid) { if (!b.tabs.has(tid)) tabs.push(tid); });
    b.offTabs.forEach(function (tid) { if (!a.offTabs.has(tid)) tabs.push(tid); });
    a.cards.forEach(function (tid, uid) { if (!b.cards.has(uid) && tabs.indexOf(tid) < 0) cards.push(uid); });
    b.off.forEach(function (uid) { if (!a.off.has(uid)) cards.push(uid); });
    return some(tabs.map(function (tid) {
      var n = Array.from(a.cards.values()).filter(function (t) { return t === tid; }).length;
      return "the tab " + T.quote(T.names.tab(id, tid, docs)) + (n ? " with " + count(n, "card") : "");
    }).concat(cards.map(function (uid) { return "the card " + T.quote(T.names.item(T.names.card(id, uid, docs))); })));
  }

  /** {replaced, removed, added, stays}: one line in plain words for everything that differs or stays. */
  T.changesOf = function (before, after) {
    var out = { replaced: [], removed: [], added: [], stays: [] }, a = before.private || {}, b = after.private || {}, q = T.quote;
    function each(from, to, name) {
      keys(from, to).forEach(function (k) {
        var x = (from || {})[k], y = (to || {})[k], kind = !x ? "added" : !y ? "removed" : text(x) === text(y) ? "stays" : "replaced";
        if (x || y) out[kind].push(name(k, x, y, kind));
      });
    }
    each(before.dashboards, after.dashboards, function (id, x, y, kind) {
      var now = q(T.names.desk(id, [before, after])), then = q(T.names.desk(id, [after, before]));
      var own = id.slice(0, 2) !== "d:", less = kind === "replaced" || kind === "removed" && !own ? lost(id, x, y, [before, after]) : "";
      var more = kind === "replaced" ? lost(id, y, x, [after, before]) : "";
      return (own ? "Dashboard " : "Your changes to ") + now + (own && kind === "replaced" && now !== then ? ", which is called " + then + " in the copy" : "") +
        (less ? ", loses " + less : "") + (more ? ", gets " + more : "");
    });
    var rows = function (p) { return (p.watchlists || []).reduce(function (o, l) { o[l.id] = l; return o; }, {}); };
    each(rows(a), rows(b), function (id, x, y, kind) {
      if (kind !== "replaced") return "List " + q((y || x).name) + " (" + (count((y || x).symbols.length, "symbol") || "empty") + ")";
      var more = y.symbols.filter(function (s) { return x.symbols.indexOf(s) < 0; }), less = x.symbols.filter(function (s) { return y.symbols.indexOf(s) < 0; });
      return "List " + q(x.name) + (x.name !== y.name ? ", which is called " + q(y.name) + " in the copy" : "") +
        (more.length ? ", gets " + more.join(", ") : "") + (less.length ? ", loses " + less.join(", ") : "") + (!more.length && !less.length && x.name === y.name ? ", other order" : "");
    });
    each(a.notes, b.notes, function (s, x, y, kind) { return "Note on " + s + (kind === "replaced" ? ", your text is overwritten" : ""); });
    each(a.peers, b.peers, function (s) { return "Peers of " + s; });
    each(a.checkpoints, b.checkpoints, function (id) {
      var l = rows(a)[id] || rows(b)[id];
      return "Filing review of " + q(l ? l.name : "a list");
    });
    var boards = {};
    BAGS.forEach(function (k) {
      keys(before[k], after[k]).forEach(function (id) { if (text((before[k] || {})[id]) !== text((after[k] || {})[id])) boards[id] = 1; });
    });
    Object.keys(boards).forEach(function (id) {
      if (text(before.dashboards[id]) !== text(after.dashboards[id])) return;      // said with the dashboard itself
      var more = BAGS.every(function (k) { return grows((before[k] || {})[id], (after[k] || {})[id]); });
      out[more ? "added" : "replaced"].push("Card settings and picks on " + q(T.names.desk(id, [before, after])));
    });
    var was = before.order || [], order = (after.order || []).slice(0, was.length);
    if (text(before.ui) !== text(after.ui) || text(was) !== text(order)) out[grows(before.ui, after.ui) && text(was) === text(order) ? "added" : "replaced"].push("Display settings");
    if (text(a.wlsel) !== text(b.wlsel) || text(a.watchlist) !== text(b.watchlist)) {
      out[grows(a.wlsel, b.wlsel) && grows(a.watchlist, b.watchlist) ? "added" : "replaced"].push("Which list is active and which one a card shows");
    }
    if (text(a.recent) !== text(b.recent)) out.replaced.push("Recent companies");
    return out;
  };
  function paintChanges(box, plan) {
    var any = false;
    Object.keys(w.groups).forEach(function (kind) {
      var lines = plan[kind];
      if (!lines.length) return;
      if (kind !== "stays") any = true;
      box.appendChild(el("div", { class: "rs-group rs-" + kind }, [el("b", null, w.groups[kind]),
        kind === "stays" ? el("div", { class: "muted" }, lines.join(" · ")) : el("ul", null, lines.map(function (s) { return el("li", null, s); }))]));
    });
    if (!any) box.insertBefore(el("div", null, w.nothing), box.firstChild);
  }

  // ---------- what a copy holds ----------
  /** The same summary the service writes with each copy, for the work as it is now. */
  function holdsOf(doc) {
    var rows = [];
    Object.keys(doc.dashboards || {}).forEach(function (id) {
      var d = doc.dashboards[id], tabs = (d.tabs || []).slice();
      Object.keys(d.overrides || {}).forEach(function (t) { if ((d.overrides[t] || {}).added) tabs.push({ id: t, items: d.overrides[t].added }); });
      rows.push([id, d.name || "", tabs.map(function (t) {
        return [t.id, t.name || "", (t.items || []).map(function (i) { return String(i.uid).slice(0, 9); }).join(" ")];
      })]);
    });
    var p = doc.private || {};
    return { dashboards: rows, lists: (p.watchlists || []).map(function (l) { return [l.id, l.name, l.symbols.length]; }), notes: Object.keys(p.notes || {}).length };
  }
  T.holdsOf = holdsOf;
  function contents(h) {
    var own = h.dashboards.filter(function (d) { return d[0].slice(0, 2) !== "d:"; }).length, shipped = h.dashboards.length - own;
    return join([count(own, "dashboard") || "no dashboards of your own", shipped ? "changes to " + count(shipped, "shipped dashboard") : "",
      count(h.lists.length, "list"), count(h.notes, "note")]);
  }
  /** What `h` holds that `now` does not, in words. */
  function lacking(h, now) {
    var boards = new Map(now.dashboards.map(function (d) { return [d[0], d]; })), lists = new Set(now.lists.map(function (l) { return l[0]; })), out = [];
    h.dashboards.forEach(function (d) {
      var there = boards.get(d[0]), name = T.quote(d[1] || T.names.desk(d[0]));
      if (!there) { out.push(d[0].slice(0, 2) === "d:" ? "your changes to " + name : "the dashboard " + name); return; }
      var tabs = new Map(there[2].map(function (t) { return [t[0], t]; })), cards = 0, where = "";
      d[2].forEach(function (t) {
        var old = tabs.get(t[0]);
        if (!old && t[1]) { out.push("the tab " + T.quote(t[1]) + " on " + name); return; }
        var has = new Set((old ? old[2] : "").split(" "));
        var n = t[2].split(" ").filter(function (u) { return u && !has.has(u); }).length;
        if (n) { cards += n; where = name; }
      });
      if (cards) out.push(count(cards, "card") + " on " + where);
    });
    h.lists.forEach(function (l) { if (!lists.has(l[0])) out.push("the list " + T.quote(l[1])); });
    return out;
  }
  function some(list) { return list.slice(0, 4).join(", ") + (list.length > 4 ? " and " + (list.length - 4) + " more" : ""); }

  // ---------- times ----------
  function day(d) { return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime(); }
  function clock(d) { return String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0"); }
  function when(d, small) {
    var back = Math.round((day(new Date()) - day(d)) / 864e5);
    var name = back === 0 ? "Today" : back === 1 ? "Yesterday" : d.getDate() + " " + d.toLocaleString("en", { month: "short" }) + " " + d.getFullYear();
    return (small && back < 2 ? name.toLowerCase() : name) + " " + clock(d);
  }
  function age(d) {
    var m = Math.max(0, Math.round((Date.now() - d) / 6e4));
    return m < 1 ? "less than a minute old" : m < 90 ? count(m, "minute") + " old" : m < 2880 ? count(Math.round(m / 60), "hour") + " old" : count(Math.round(m / 1440), "day") + " old";
  }
  function made(doc) { return new Date(doc.created.replace(" ", "T")); }
  /** What happened right after the copy was made. */
  function reason(doc) {
    var what = doc.what || "";
    return { delete: what.indexOf("your changes") === 0 ? "before you discarded " + what : "before you deleted " + (what || "something"),
      import: "before you imported layouts", private: "before you restored a private backup", layout: "before you restored " + (what || "an older copy"),
      restore: "before you restored " + (what || "an older copy"), undo: "before you took a deletion back",
      update: doc.app ? "as version " + doc.app + " left it" : "as an earlier version left it", newer: "before you went back to an earlier version" }[doc.kind] || "";
  }

  // ---------- known saves, in this browser only ----------
  var KNOWN = "terminal.saved.";
  function known(scope) {
    try { return JSON.parse(localStorage.getItem(KNOWN + scope) || "null"); } catch (e) { return null; }
  }
  /** Remember what the last save held, so that a lost file can be compared with the copy that would replace it. */
  T.noteSave = function (scope, doc) {
    if (!scope) return;
    try { localStorage.setItem(KNOWN + scope, JSON.stringify({ rev: doc._rev, at: Date.now(), holds: holdsOf(doc) })); }
    catch (e) { } // lt-allow: a full or closed browser store, the message then says that nothing newer is known
  };

  T.restoreWork = function (app) {
    var S = app.S, writer = app.writer;
    async function choose() {
      var url = "/api/state/snapshots", docs;
      try {
        var listed = await T.patient(url, {}, T.toast);
        docs = listed.answer;
        if (!listed.response.ok) { T.toast(docs.busy ? docs.detail : w.unavailable, true); return; }
      } catch (e) { T.toast(w.unavailable, true); return; }
      if (!docs.length) { T.toast(w.none); return; }
      var damaged = docs.filter(function (d) { return d.damaged; }).length, now = holdsOf(JSON.parse(app.serialize())), first = true;
      var box = el("div", { class: "rs-list", role: "radiogroup", "aria-label": w.title }), folds = Object.create(null);
      docs.filter(function (d) { return !d.damaged; }).forEach(function (d) {
        var lost = d.holds ? lacking(d.holds, now) : [];
        var row = el("label", { class: "rs-copy" + (lost.length ? " rs-lost" : "") }, [el("input", { type: "radio", name: "copy", value: d.id, checked: first }), el("span", null, [
          el("b", null, when(made(d))), ", " + reason(d) + (d.holds ? " · " + contents(d.holds) : "") + (d.earlier ? " · from an earlier folder" : ""),
          lost.length ? el("span", { class: "rs-has" }, "Holds what is missing today: " + some(lost)) : null])]);
        var fold = d.session && folds[d.session];
        if (first || lost.length || !fold) {
          box.appendChild(row);
          if (d.session && !fold) folds[d.session] = { rows: [], after: row };
          else if (fold && !fold.rows.length) fold.after = row;
        } else fold.rows.push([d, row]);
        first = false;
      });
      Object.keys(folds).forEach(function (k) {
        var f = folds[k];
        if (!f.rows.length) return;
        if (f.rows.length === 1) { f.after.after(f.rows[0][1]); return; }
        var from = made(f.rows[f.rows.length - 1][0]), to = made(f.rows[0][0]);
        f.after.after(el("details", { class: "rs-more" }, [el("summary", null, f.rows.length + " more from the same session, " + when(from, true) + (clock(from) === clock(to) ? "" : " to " + clock(to)))]
          .concat(f.rows.map(function (r) { return r[1]; }))));
      });
      if (damaged) box.appendChild(el("div", { class: "muted small" }, count(damaged, "copy", "copies") + " cannot be read and " + (damaged === 1 ? "is" : "are") + " not listed."));
      var id = await app.dialog(w.title, box, w.preview, false, function () { return (box.querySelector("input:checked") || {}).value; });
      if (!id) return;
      var data, picked = docs.find(function (d) { return d.id === id; });
      try {
        var opened = await T.patient(url + "/" + id + "/work", {}, T.toast);
        if (!opened.response.ok) {
          T.toast(opened.answer.gone ? w.gone : opened.answer.busy ? opened.answer.detail : "This copy is damaged. Choose another.", true);
          return opened.answer.gone ? choose() : undefined;
        }
        data = T.validateLayoutImport(JSON.stringify(opened.answer));
        if (!data.ok) { T.toast(w.unmatched, true); return; }
      } catch (e) { T.toast(w.unreachable, true); return; }
      return preview(data.data, "restore", "the copy of " + when(made(picked), true));
    }

    /** Show what will happen, group by group, and do exactly that on Apply. */
    async function preview(data, kind, what) {
      var why = await writer.current();
      if (why) { T.toast(why, true); return; }
      var tag = writer.version(), original = writer.accepted(), plan, action = kind, mixed = kind === "restore";
      var box = el("div", { class: "rs-preview" });
      var layouts = el("input", { type: "checkbox", checked: true }), personal = el("input", { type: "checkbox" });
      var mode = el("select", { class: "btn", "aria-label": "How to restore dashboards" }, [el("option", { value: "add" }, w.missing), el("option", { value: "replace" }, w.all)]);
      if (mixed) box.appendChild(el("div", { class: "rs-pick" }, [el("label", null, [layouts, w.layouts]), mode, el("label", null, [personal, w.personal])]));
      var both = el("input", { type: "checkbox", checked: true }), keep = el("label", null, [both, w.both]);
      var details = el("div");
      box.appendChild(keep); box.appendChild(details);
      function build() {
        var st = JSON.parse(JSON.stringify(original)), incoming = data;
        if (mixed) {
          if (!layouts.checked && !personal.checked) return null;
          action = !layouts.checked ? "private" : !personal.checked ? "layout" : "restore";
          incoming = layouts.checked ? app.pick(data) : {};
          if (personal.checked) incoming.private = data.private;
        }
        if (action !== "private") incoming = app.migrate(incoming);
        var replacing = mixed && layouts.checked && mode.value === "replace";
        if (replacing) {
          app.keys.forEach(function (k) { if (k !== "ui") delete st[k]; });
          st.dashboards = {};
          delete st.ui.collapsed; delete st.ui.pngAttribution;
        }
        return T.importPlan(st, incoming, both.checked, mixed && layouts.checked && !replacing);
      }
      /** What the copy holds differently and an open box leaves out. */
      function unticked() {
        if (!mixed || personal.checked || !data.private) return "";
        var p = original.private || {}, theirs = data.private, now = (p.watchlists || []).reduce(function (o, l) { o[l.id] = l; return o; }, {});
        var lists = (theirs.watchlists || []).filter(function (l) { return text(now[l.id]) !== text(l); }).map(function (l) { return T.quote(l.name); });
        var notes = Object.keys(theirs.notes || {}).filter(function (k) { return (p.notes || {})[k] !== theirs.notes[k]; });
        if (!lists.length && !notes.length) return "";
        return join([count(lists.length, "list"), count(notes.length, "note")]) + " in this copy " + (lists.length + notes.length === 1 ? "differs" : "differ") + " from today: " +
          some(lists.concat(notes.map(function (n) { return "note on " + n; }))) + ". Tick " + T.quote(w.personal.trim()) + " to bring " + (lists.length + notes.length === 1 ? "it" : "them") + " back.";
      }
      function show() {
        mode.disabled = !layouts.checked;
        details.textContent = ""; keep.hidden = true; plan = null;
        try { plan = build(); } catch (e) { details.textContent = w.unmatched; return; }
        if (!plan) { details.textContent = "Tick what to bring back."; return; }
        plan.changes = T.changesOf(original, plan.state);
        paintChanges(details, plan.changes);
        var left = unticked();
        if (left) details.insertBefore(el("div", { class: "rs-left" }, left), details.firstChild);
        keep.hidden = !plan.clashes;
      }
      mode.onchange = layouts.onchange = personal.onchange = both.onchange = show;
      show();
      var title = mixed ? w.choose : kind === "private" ? w.private : w.layout;
      if (!await app.dialog(title, box, w.apply, true, function () { return !!plan; })) { writer.settle(); return; }
      if (!plan) return;
      if (text(plan.state) === text(original)) { writer.settle(); T.toast(w.nothing); return true; }
      var block = T.modal(el("div", { class: "modal" }, T.stateWords.saving), function () {}), done = plan.changes, ok;
      function review() { return preview(data, kind, what); }
      try { ok = await writer.commit(plan.state, tag, action, review, what); } finally { block.close(); }
      if (ok) {
        app.settled(kind !== "import");
        T.toast("Done: " + join([done.added.length ? done.added.length + " added" : "", done.replaced.length ? done.replaced.length + " replaced" : "",
          done.removed.length ? done.removed.length + " removed" : ""]) + ". The work before this is in " + T.quote(w.title) + ".", false, 8000);
        return true;
      }
      if (tag !== writer.version()) return review();
    }

    /** The saved file is gone or damaged: one message with the copy that would be used, its age and content, and both choices. */
    function lost(answer, tag) {
      var scope = (tag || "").split(".")[0].split("-")[0], saw = known(scope), c = answer.copy, box = el("div", { class: "rs-lost-file" });
      box.appendChild(el("b", null, answer.missing ? "Your saved work file is missing. " : "Your saved work file is damaged. "));
      box.appendChild(document.createTextNode("Nothing is saved until you choose. "));
      if (!c) box.appendChild(el("div", null, "No good copy was found."));
      else {
        var at = made(c);
        box.appendChild(el("div", null, "The latest good copy is from " + when(at, true) + ", " + age(at) + ": " + contents(c.holds) + "."));
        var later = saw && saw.rev > c.rev, more = later ? lacking(saw.holds, c.holds) : [], old = later ? lacking(c.holds, saw.holds) : [];
        box.appendChild(el("div", null, !later ? "This browser knows of no later save." :
          "This browser saved " + (saw.rev - c.rev === 1 ? "once" : saw.rev - c.rev + " times") + " after it, last " + when(new Date(saw.at), true) + ". " +
          (more.length ? "Not in the copy: " + some(more) + ". " : "") + (old.length ? "Back with the copy, though deleted since: " + some(old) + "." : "") +
          (!more.length && !old.length ? "The same dashboards, tabs, cards and lists, but changes inside them may be missing." : "")));
      }
      function button(kind, label, cls) {
        return el("button", { class: "btn" + cls, type: "button", onclick: async function () {
          if (!await T.confirm(label + "? Existing copies are kept" + (answer.missing ? "." : ", and so is the damaged file."), label)) return;
          var op = T.newStateId();
          try {
            var sent = await T.putState({ method: "PUT", body: "{}", headers: {
              "Content-Type": "application/json", "X-State-Action": kind, "X-State-Op": op, "X-State-Base": tag } }, T.toast, 30000);
            if (sent.response.ok && sent.answer.ok && sent.answer.op === op) { window.location.reload(); return; }
            T.toast(sent.answer.detail || T.stateWords.failed, true);
          } catch (e) { T.toast(T.stateWords.failed, true); }
        } }, label);
      }
      box.appendChild(el("div", { class: "rs-acts" }, [c ? button("recover", "Restore this copy", " primary") : null, button("fresh", "Start fresh", "")]));
      return box;
    }
    return { choose: choose, preview: preview, lost: lost };
  };
})(window.T);
