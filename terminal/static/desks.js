/* Desks: pages an answer builds. A desk is an ordinary page of the terminal (id "desk:<key>") whose cards the server keeps
 * (terminal/ai/workspaces.py), so that an answer, this window and another one can change it at the same time.
 * What a person does here is sent as one small change; what the server answers is put on the page without redrawing the rest.
 * The conversation is ai.js, the drawing of texts, charts and tables ai_blocks.js: both load when a desk is opened.
 * app: the page's own parts, handed over by app.js. */
(function (T) {
  "use strict";
  var el = T.el, PLACE = ["x", "y", "w", "h"], BAGS = ["cardview", "srcsel", "viewsel", "colsel"], RECENT = 6;
  var copy = function (x) { return x === undefined ? undefined : JSON.parse(JSON.stringify(x)); };
  function count(n, one, many) { return n + " " + (n === 1 ? one : many || one + "s"); }

  /** The same settings read the same: no empty ones, lists as text. */
  function plainParams(p) {
    var out = {};
    Object.keys(p || {}).sort().forEach(function (k) {
      var v = p[k];
      if (v == null || v === "" || Array.isArray(v) && !v.length || typeof v === "object" && !Array.isArray(v)) return;
      out[k] = v === true ? "yes" : v === false ? "no" : Array.isArray(v) ? v.join(",") : String(v);
    });
    return out;
  }
  function sameParams(a, b) { return JSON.stringify(plainParams(a)) === JSON.stringify(plainParams(b)); }
  /** A block without its place: what is drawn. */
  function look(b) { return JSON.stringify(Object.assign({}, b, { x: 0, y: 0, w: 0, h: 0 })); }
  function shortSig(v) {
    var h = 5381, s = JSON.stringify(v);
    for (var i = 0; i < s.length; i++) h = ((h << 5) + h + s.charCodeAt(i)) >>> 0;
    return h.toString(36);
  }

  T.deskPages = function (app) {
    var S = app.S, cache = {}, list = null, sends = {}, waiting = null, open = false, showAll = false, lost = {}, refreshing = null;
    var channel = null;
    try { channel = new BroadcastChannel("terminal.desks"); } catch (e) { /* the page asks again when it is seen */ }      // lt-allow: an old browser

    function isId(id) { return String(id || "").indexOf("desk:") === 0; }
    function keyOf(id) { return String(id).slice(5); }
    function isDraft(key) { return key.charAt(0) === "_"; }
    function here() { return S.cur && S.cur.source === "desk" ? keyOf(S.cur.id) : null; }
    function onDesk() { return here() !== null; }
    function running(key) { return !!(T.ai && T.ai.busy(key)) || !!(cache[key] && cache[key].writing); }

    // ---------- the server ----------
    async function ask(path, body) {
      var r = await T.request("/api/ai/" + path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      var j = await r.json().catch(function () { return {}; });
      if (r.ok) return j;
      var e = new Error(j.detail || j.error && j.error.message || "The terminal did not answer.");
      e.status = r.status;
      throw e;
    }
    /** All desks, for the list on the left. */
    function load() {
      return ask("workspaces").then(function (j) {
        list = Array.isArray(j.workspaces) ? j.workspaces : [];
        app.paintSidebar();
        return list;
      }, function () { return list || []; });
    }
    function entry(ws) {
      list = list || [];
      var hit = list.find(function (w) { return w.id === ws.id; });
      if (!hit) list.unshift(hit = { id: ws.id });
      Object.assign(hit, { title: ws.title, updated: ws.updated, items: (ws.items || []).length });
    }
    /** A desk as the server has it now. loud: an answer changed it, so what is new is marked for a moment. */
    function take(ws, loud, quiet) {
      if (!ws || !ws.id) return;
      var was = cache[ws.id];
      if (was && ws.rev < was.rev) return;
      cache[ws.id] = ws; delete lost[ws.id];
      entry(ws);
      if (channel && !quiet && (!was || was.rev !== ws.rev)) channel.postMessage({ id: ws.id, rev: ws.rev });
      put(ws.id, loud);
      if (T.ai && T.ai.took) T.ai.took(ws);
    }
    function fetchOne(key) {
      return ask("workspaces/" + encodeURIComponent(key)).then(function (j) { take(j.workspace, false, true); return cache[key]; }, function (e) {
        if (e.status === 404) forget(key);
        throw e;
      });
    }
    /** A desk that is no longer there. */
    function forget(key) {
      lost[key] = true;
      delete cache[key];
      list = (list || []).filter(function (w) { return w.id !== key; });
      if (here() === key) app.gone(key); else app.paintSidebar();
    }
    /** Send one change; changes of one desk go one after the other. Resolves to the desk, or rejects after saying why not. */
    function send(key, path, body, silent) {
      var row = sends[key] = sends[key] || { n: 0, last: Promise.resolve() };
      row.n++;
      var sent = row.last.then(function () { return ask("workspaces/" + encodeURIComponent(key) + "/" + path, body); });
      row.last = sent.then(function (j) { row.n--; take(j.workspace); return j; }, function (e) {
        row.n--;
        if (!silent) T.toast(e.message, true, 6000);
        fetchOne(key).then(function () { put(key, false, true); }, function () { put(key, false, true); });      // the page shows what is kept, not what was meant
      });
      return sent;
    }

    // ---------- the page ----------
    function itemOf(b) {
      var it = { uid: "ai-" + b.id, title: b.title, groups: [], params: {} };
      PLACE.forEach(function (k) { it[k] = b[k]; });
      if (b.kind === "card") return Object.assign(it, { widgetId: b.widgetId, backend: b.backend, params: copy(b.params || {}) });
      return Object.assign(it, { widgetId: "ai_block", backend: "ai", block: b });
    }
    /** The desk as a dashboard, null while it is not here. */
    function build(id) {
      var key = keyOf(id), ws = cache[key];
      if (!ws && !(isDraft(key) && T.ai)) return null;
      return { id: id, name: ws ? ws.title : "New desk", description: "", source: "desk", groups: [], tabs: [{ id: "main", name: "Desk", items: ws ? ws.items.map(itemOf) : [] }] };
    }
    function moving() { return document.body.classList.contains("grid-dragging"); }
    /** Bring the open page to what the server keeps. Cards that did not change are not touched. */
    function put(key, loud, anyway) {
      if (here() !== key || !cache[key]) return app.paintSidebar();
      waiting = { key: key, loud: loud || waiting && waiting.key === key && waiting.loud };
      if (moving() || !anyway && sends[key] && sends[key].n) {                     // under a hand that drags, or while its own change is on the way
        clearTimeout(put.later); put.later = setTimeout(function () { if (waiting) put(waiting.key, waiting.loud); }, 120);
        return;
      }
      loud = waiting.loud; waiting = null;
      var ws = cache[key], tab = S.cur.tabs[0], was = new Map(tab.items.map(function (it) { return [it.uid, it]; })), added = [], changed = [];
      tab.items = ws.items.map(function (b) {
        var f = itemOf(b), it = was.get(f.uid);
        if (!it) { added.push(f); return f; }
        was.delete(f.uid);
        PLACE.forEach(function (k) { it[k] = f[k]; });
        var kept = it.block ? null : T.savedItem(it);
        if (it.block && f.block) {
          if (look(it.block) !== look(f.block)) changed.push(it);
          it.block = f.block; it.title = f.title;
        } else if (it.block || f.block || kept.widgetId !== f.widgetId || kept.backend !== f.backend || !sameParams(kept.params, f.params) || kept.title !== f.title) {
          Object.keys(it).forEach(function (k) { delete it[k]; });
          Object.assign(it, f); changed.push(it);
        }
        return it;
      });
      was.forEach(function (it) {
        S.cards = S.cards.filter(function (c) { if (c.item === it) c.destroy(); return c.item !== it; });
        S.grid.drop(it);
      });
      changed.forEach(function (it) {
        var c = card(it);
        if (c && c.redraw && it.block) c.redraw(); else app.redraw(it);
      });
      added.forEach(app.show);
      S.grid.layout(false);
      S.cur.name = ws.title;
      app.paint();
      S.cards.forEach(function (c) { if (c.restate) c.restate(); });
      if (loud) mark(added.concat(changed));
    }
    function card(it) { return S.cards.find(function (c) { return c.item === it; }); }
    function mark(items) {
      items.forEach(function (it) {
        var c = card(it);
        if (!c) return;
        c.node.classList.add("flash");
        setTimeout(function () { c.node.classList.remove("flash"); }, 2000);
      });
    }
    /** A person moved a card (moved) or changed what one shows. */
    function changed(moved) {
      var key = here(), ws = cache[key];
      if (!ws) return;
      if (moved && moved.uid) {
        var m = { id: moved.uid.slice(3) };
        PLACE.forEach(function (k) { m[k] = moved[k]; });
        send(key, "update", { move: m });
        return;
      }
      S.cur.tabs[0].items.forEach(function (it) {
        var b = !it.block && ws.items.find(function (x) { return "ai-" + x.id === it.uid; }), now = b && T.savedItem(it).params;
        if (!b || sameParams(b.params, now)) return;
        var params = plainParams(now);
        Object.keys(b.params || {}).forEach(function (k) { if (!(k in params)) params[k] = null; });
        send(key, "update", { card: { id: b.id, params: params } });
      });
    }
    function remove(item) {
      var key = here(), c = card(item), name = c && c.node.querySelector(".w-title"), said = name && name.textContent.trim() || item.title || "the card";
      return send(key, "update", { remove: [item.uid.slice(3)] }).then(function (j) {
        // while an answer is written, its own step stays on top: then this Undo would take back the answer
        var top = j.workspace && j.workspace.undo_step;
        if (top && top.by === "you") T.offer("Removed “" + said + "”", "Undo", function () { send(key, "undo", { step: top.id }).catch(function () {}); }, T.byKeyboard); else T.toast("Removed “" + said + "”. Undo brings it back after the answer.");
      }, function () {});
    }
    function add(widgetId, backend, size) {
      var key = here(), body = { add: { widgetId: widgetId, backend: backend, params: {}, w: size.w, h: size.h } };
      function sent(j) {
        var it = S.cur && S.cur.tabs[0].items[S.cur.tabs[0].items.length - 1], c = it && card(it);
        if (c) { c.node.scrollIntoView({ block: "center" }); mark([it]); }
        return j;
      }
      if (!isDraft(key)) return send(key, "update", body).then(sent, function () {});
      return ask("workspaces", {}).then(function (j) { take(j.workspace); T.ai.promote(key, j.workspace.id); return send(j.workspace.id, "update", body); }).then(sent, function (e) { T.toast(e.message, true); });
    }
    /** One step back or forward: what is asked for is the step the reader sees, never one that came in between. */
    function step(way) {
      var key = here(), ws = cache[key], s = ws && ws[way + "_step"];
      if (!s || running(key)) return;
      send(key, way, { step: s.id }).catch(function () {});      // lt-allow: send() has said why
    }
    /** What a step did, in a few words: "last answer: 4 added, 1 changed". */
    function stepWords(s) {
      if (!s) return "";
      var parts = [s.added && s.added.length && count(s.added.length, "block") + " added", s.changed && s.changed.length && count(s.changed.length, "block") + " changed",
        s.removed && s.removed.length && count(s.removed.length, "block") + " removed", s.moved && s.moved.length && !(s.added || []).length && !(s.changed || []).length && !(s.removed || []).length && "blocks moved"].filter(Boolean);
      return (s.by === "answer" ? "the last answer" : "your last change") + (parts.length ? " (" + parts.join(", ") + ")" : "");
    }

    // ---------- the bar and the line above the cards ----------
    function bar(box) {
      var key = here(), ws = cache[key], busy = running(key), full = ws && ws.items.length;
      if (!ws) return;
      function button(way, icon, words) {
        var s = ws[way + "_step"];
        var b = el("button", { class: "btn", type: "button", icon: icon, "aria-label": words, title: busy ? "After the answer" : s ? words + " " + stepWords(s) : "Nothing to " + way, onclick: function () { step(way); } }, way === "undo" ? words : null);
        b.disabled = busy || !s;
        return b;
      }
      box.append(button("undo", "undo", "Undo"), button("redo", "redo", "Redo"));
      if (!full) return;
      var mine = saved(ws.id), clean = mine.length && !fresh(ws, mine[0]);
      var save = el("button", { class: "btn" + (mine.length ? "" : " primary"), type: "button", title: busy ? "After the answer" : mine.length ? "Keep what is new here in the dashboard" : "Keep this page as a dashboard of your own", onclick: function () {
        if (!mine.length) return keep(null);
        T.menu(save, (clean ? [] : mine.slice(0, 5).map(function (d) { return { label: "Update “" + d.name + "”", onClick: function () { keep(d); } }; }))
          .concat(mine.slice(0, 5).map(function (d) { return { label: "Open “" + d.name + "”", onClick: function () { app.openDashboard(d.id); } }; }), ["sep", { label: "Save as a new dashboard", onClick: function () { keep(null); } }]));
      } }, mine.length ? clean ? "Saved" : "Update dashboard" : "Save as dashboard");
      if (mine.length) save.setAttribute("aria-haspopup", "menu");
      save.disabled = busy;
      box.append(save);
    }
    function when(iso) {
      var d = new Date(iso);
      return isNaN(d) ? "" : d.toLocaleString("en-GB", { day: "numeric", month: "short", year: d.getFullYear() === new Date().getFullYear() ? undefined : "numeric", hour: "2-digit", minute: "2-digit" });
    }
    /** What this page is: from when its figures are, and whether something on it is out of date. */
    function line() {
      var key = here(), src = !onDesk() && S.cur && S.cur.aiWorkspace, ws = cache[key];
      if (src) return [el("span", null, "Saved from a desk" + (S.cur.aiSavedAt ? " on " + when(S.cur.aiSavedAt) : "")), el("button", { class: "link-btn", type: "button", onclick: function () { openDesk(src); } }, "Open the desk")];
      if (!onDesk()) return null;
      if (!ws || !ws.items.length) return null;
      var blocks = ws.items.filter(function (b) { return b.rows || b.tiles; }), cards = ws.items.filter(function (b) { return b.kind === "card"; }).length, out = [];
      if (running(key)) out.push(el("span", { class: "desk-writing", role: "status" }, [el("i", { class: "ai-stream-dot" }), " An answer is being written. You can move and change blocks meanwhile."]));
      else {
        var read = blocks.map(function (b) { return b.read_at || ""; }).filter(Boolean).sort();
        if (blocks.length) out.push(el("span", null, count(blocks.length, "saved block") + (read.length ? ", read " + when(read[0]) : "")));
        if (cards) out.push(el("span", null, count(cards, "live card")));
      }
      var stale = S.cur.tabs[0].items.filter(function (it) { return it.block && T.deskStale(it, S.cur.tabs[0].items).length; }).length;
      if (stale) out.push(el("span", { class: "warn-text" }, count(stale, "text") + " older than the figures beside it"));
      if (ws.items.length >= 20) out.push(el("span", null, ws.items.length + " of 24 blocks used"));
      return out;
    }

    // ---------- the list on the left ----------
    function sidebar(box, q) {
      if (!document.getElementById("btn-ai")) return;
      var rows = (list || []).filter(function (w) { return !q || String(w.title || "").toLowerCase().indexOf(q) >= 0; }).sort(function (a, b) { return String(b.updated).localeCompare(String(a.updated)); });
      if (q && !rows.length) return;
      var cur = here(), drafts = T.ai ? T.ai.drafts() : [], few = q || showAll ? rows : rows.filter(function (w, i) { return i < RECENT || w.id === cur; });
      box.appendChild(el("div", { class: "dash-sec" }, [el("span", null, "Desks"), el("button", { class: "icon-btn", type: "button", icon: "plus", title: "New desk: a page that an answer builds", onclick: function () { openDesk(null); } })]));
      drafts.forEach(function (k) { row(k, T.ai.draftTitle(k)); });
      few.forEach(function (w) { row(w.id, w.title || "Untitled desk"); });
      if (few.length < rows.length || showAll && rows.length > RECENT && !q)
        box.appendChild(el("button", { class: "dash-item desk-all", type: "button", onclick: function () { showAll = !showAll; app.paintSidebar(); } }, el("span", { class: "nm" }, showAll ? "Fewer desks" : "All " + rows.length + " desks")));
      if (!rows.length && !drafts.length) box.appendChild(el("button", { class: "dash-item desk-first", type: "button", onclick: function () { openDesk(null); } }, el("span", { class: "nm" }, "Ask a question, get a page")));
      function row(key, title) {
        var st = T.ai ? T.ai.deskState(key) : cache[key] && cache[key].writing ? "running" : "", on = key === cur;
        var words = { running: "An answer is being written", queued: "Waiting for another answer to finish", unread: "A new answer" }[st];
        box.appendChild(el("button", { class: "dash-item desk-item" + (on ? " active" : ""), type: "button", "aria-current": on ? "page" : null, "data-desk": key, title: words ? title + " · " + words : title,
          onclick: function (e) { if (!app.beside(e, "desk:" + key, "main")) openDesk(key); }, onauxclick: function (e) { app.beside(e, "desk:" + key, "main"); } },
          [el("span", { class: "nm" }, title), words ? el("span", { class: "desk-dot " + st, role: "img", "aria-label": words }) : null]));
      }
    }

    // ---------- going there ----------
    /** key: a desk, a draft, or nothing for a new one. */
    function openDesk(key) {
      return T.loadAI().then(function (ai) {
        if (key && !isDraft(key) && !cache[key]) return fetchOne(key).then(function () { return app.openDashboard("desk:" + key); }, function (e) { T.toast(e.status === 404 ? "This desk was deleted." : e.message, true); return false; });
        return app.openDashboard("desk:" + (key || ai.newDraft()));
      }, function () { T.toast("Desks could not be loaded. Restart the terminal and try again.", true); return false; });
    }
    /** An address names a desk that is not here yet: get it, then the page opens by itself. */
    function wait(id) {
      var key = keyOf(id);
      if (lost[key]) return false;
      if (build(id)) return true;
      if (wait.on === key) return true;
      wait.on = key;
      T.loadAI().then(function () { return isDraft(key) ? null : fetchOne(key); }).catch(function () { lost[key] = true; }).then(function () { wait.on = null; app.again(); });
      return true;
    }
    function rename() {
      var key = here(), ws = cache[key];
      if (ws) T.ask("Rename desk", ws.title, "Rename").then(function (v) { if (v) send(key, "update", { title: v }).catch(function () {}); });      // lt-allow: send() has said why
    }
    function del() {
      var key = here(), name = S.cur.name, kept = saved(key).length;
      T.confirm("Delete the desk “" + name + "” with its conversation?" + (kept ? " The " + (kept === 1 ? "dashboard" : "dashboards") + " saved from it stay." : "")).then(function (yes) {
        if (!yes) return;
        ask("workspaces/" + encodeURIComponent(key) + "/delete", {}).then(function () {
          if (channel) channel.postMessage({ id: key, gone: true });
          if (T.ai) T.ai.forget(key);
          prune(key); lost[key] = true; delete cache[key];
          list = (list || []).filter(function (w) { return w.id !== key; });
          app.paintSidebar();
          if (here() === key) app.leave();
        }, function (e) { T.toast(e.message, true); });
      });
    }
    /** How its cards were set (a source, columns): kept with the page's other choices, gone with the desk. */
    function prune(key) {
      var id = "desk:" + key, any = false;
      BAGS.forEach(function (k) { if (S.state[k] && S.state[k][id]) { delete S.state[k][id]; any = true; } });
      if (any) T.saveState();
    }
    function menu() {
      var key = here(), ws = cache[key], items = [{ label: "New desk", onClick: function () { openDesk(null); } }];
      if (ws) items.push("sep", { label: "Rename desk…", onClick: rename }, { label: "Open this desk in a new window", onClick: function () { T.popOut(); } }, "sep", { label: "Delete desk…", danger: true, onClick: del });
      return items;
    }

    // ---------- a dashboard from a desk ----------
    function saved(key) {
      return Object.keys(S.state.dashboards).map(function (k) { return S.state.dashboards[k]; }).filter(function (d) { return d.source === "user" && d.aiWorkspace === key && d.aiSaved; })
        .sort(function (a, b) { return String(b.aiSavedAt).localeCompare(String(a.aiSavedAt)); });
    }
    /** What a card shows, without its place: to tell what changed here or there since it was saved. */
    function contentOf(it) {
      if (!it.block) return shortSig([it.widgetId, it.backend, plainParams(it.params), it.title || ""]);
      var b = it.block;
      return shortSig([b.kind, b.title || "", b.markdown || "", b.sig || "", b.chart_type || "", b.columns || "", b.read_at || ""]);
    }
    /** Is there something on the desk that the dashboard does not have? */
    function fresh(ws, d) {
      var there = new Set([].concat.apply([], d.tabs.map(function (t) { return t.items.map(function (it) { return it.uid; }); })));
      return ws.items.map(itemOf).some(function (it) { return d.aiSaved[it.uid] ? d.aiSaved[it.uid] !== contentOf(it) && there.has(it.uid) : true; });
    }
    /** The settings of cards that live beside the layout (their source, their columns), from one page to another. */
    function carry(from, to, uids) {
      BAGS.forEach(function (k) {
        var src = S.state[k] && S.state[k][from];
        uids.forEach(function (uid) {
          if (!src || !src[uid]) return;
          S.state[k] = S.state[k] || {};
          (S.state[k][to] = S.state[k][to] || {})[uid] = copy(src[uid]);
        });
      });
    }
    /** Save the desk as a dashboard (d: null) or bring what is new here into one saved before. What was changed, moved or removed there stays. */
    async function keep(d) {
      var key = here(), res;
      if (S.stateBroken) return T.toast(T.stateWords.failed, true);
      try { res = await ask("workspaces/" + encodeURIComponent(key) + "/to_dashboard", {}); } catch (e) { return T.toast("Not saved: " + e.message, true); }
      var made = res.dashboard, items = made.tabs[0].items, before = T.serializeState(), id = d ? d.id : "user:" + T.newStateId(), kept = [], news = 0, changedN = 0, uids = [];
      if (!d) {
        d = Object.assign({}, made, { id: id, source: "user", aiSaved: {} });
        items.forEach(function (it) { d.aiSaved[it.uid] = contentOf(it); uids.push(it.uid); });
        S.state.dashboards[id] = d;
      } else {
        var tab = d.tabs[0], all = [].concat.apply([], d.tabs.map(function (t) { return t.items; }));
        items.forEach(function (it) {
          var mine = all.find(function (x) { return x.uid === it.uid; }), was = d.aiSaved[it.uid], now = contentOf(it);
          if (!mine && was) return;                              // taken off there
          if (mine && was === now) return;
          if (mine && was !== contentOf(T.savedItem(mine))) { kept.push(mine.title || "a text"); return; }
          if (mine) { ["widgetId", "backend", "params", "title", "block"].forEach(function (k) { if (it[k] === undefined) delete mine[k]; else mine[k] = it[k]; }); changedN++; }
          else { tab.items.push(Object.assign(it, { y: it.y + bottom(tab.items) })); T.grid.compact(tab.items, null); news++; }
          d.aiSaved[it.uid] = now; uids.push(it.uid);
        });
      }
      d.aiSavedAt = new Date().toISOString();
      carry("desk:" + key, id, uids);
      T.saveState();
      app.paintSidebar(); app.paintGroups();
      if (!await T.writer.settled()) return;                     // the save line says why
      var words = res.left && res.left.length ? " Not in it: " + res.left.join(", ") + "." : "";
      if (res.thinned && res.thinned.length) words += " Saved with fewer points: " + res.thinned.join(", ") + ".";
      if (kept.length) words += " Yours stayed as you changed it there: " + kept.join(", ") + ".";
      app.offer(uids.length || !kept.length ? (news || changedN ? "Updated “" + d.name + "”" : "Saved as “" + d.name + "”") + "." + words : "Nothing new to save." + words, "Open dashboard", function () { app.openDashboard(id); });
      return before;
    }
    function bottom(items) { return items.reduce(function (m, it) { return Math.max(m, it.y + it.h); }, 0); }

    // ---------- a text, chart, table or row of figures in the frame of a card ----------
    function blockCard(item, takeOff) {
      var title = el("span", { class: "w-title" }, item.title || "Summary"), tools = el("div", { class: "w-tools" });
      var c = { item: item, node: el("div", { class: "w ai-block", "data-uid": item.uid }), title: title, tools: tools, body: el("div", { class: "w-body" }, el("div", { class: "msg center" }, el("div", { class: "spin" }))),
        foot: el("div", { class: "w-foot" }), resize: el("div", { class: "w-resize", title: "Resize" }), def: null, backend: "ai", onRemove: takeOff,
        refresh: function () {}, check: function () {}, retryIfFailed: function () {}, redrawParams: function () {}, hasParam: function () { return false; }, setParamValue: function () {}, destroy: function () { gone = true; } };
      var gone = false;
      c.head = el("div", { class: "w-head" }, [title, tools]);
      c.node.append(c.head, c.body, c.foot, c.resize);
      c.head.addEventListener("dblclick", function (e) { if (!e.target.closest("button,input,select,a")) c.max(); });
      c.max = function () { c.node.classList.toggle("max"); app.relayout(); if (c.tooled) c.tooled(); };
      T.loadAI().then(function () { if (!gone) T.aiBlocks.fill(c, host); }, function () { c.body.textContent = "This block could not be drawn. Reload the page."; });
      return c;
    }
    /** What a block may do on the page it is on: a desk (the server keeps it) or a dashboard (the page does). */
    var host = {
      onDesk: onDesk, items: function () { var t = app.tab(); return t ? t.items : []; }, when: when,
      /** Read its data again. On a desk several at once are one step to undo. */
      refresh: function (c) {
        if (!onDesk()) return ask("block-refresh", { block: Object.assign({}, c.item.block, { rows: undefined }) }).then(function (j) { set(c, j.block); });
        var key = here();
        if (!refreshing) {
          refreshing = { ids: [] };
          refreshing.done = new Promise(function (r) { setTimeout(r, 30); }).then(function () { var ids = refreshing.ids; refreshing = null; return send(key, "refresh", { items: ids }, true); });
        }
        refreshing.ids.push(c.item.uid.slice(3));
        var id = c.item.uid.slice(3);
        return refreshing.done.then(function (j) { if (j.failed && j.failed[id]) throw new Error(j.failed[id]); });
      },
      /** Keep a text the reader changed. Rejects when it was changed meanwhile; what was typed stays in the box. */
      write: function (c, markdown, was) {
        var b = c.item.block;
        if (onDesk()) return send(here(), "update", { text: { id: b.id, markdown: markdown, was: was } }, true);
        return ask("block-text", { block: b, markdown: markdown }).then(function (j) { set(c, j.block); });
      }
    };
    function set(c, block) {
      // A second dashboard or desk can have a block with this very same uid.
      if (S.cards.indexOf(c) < 0) throw new Error("The page changed. Open the original block and try again.");
      var now = c;
      now.item.block = block; now.item.title = block.title;
      T.touch();
      if (now.redraw) now.redraw();
      S.cards.forEach(function (x) { if (x.restate) x.restate(); });
    }

    /** The empty page of a desk. */
    function empty(box) {
      var key = here();
      if (cache[key] && cache[key].items.length) return false;
      T.loadAI().then(function (ai) { if (here() === key) ai.landing(box, key); });
      return true;
    }

    if (channel) channel.onmessage = function (e) {
      var m = e.data || {};
      if (!m.id) return;
      if (m.gone) return forget(m.id);
      if (cache[m.id] && cache[m.id].rev < m.rev) return void fetchOne(m.id).catch(function () {});      // lt-allow: asked again when the page is seen
      clearTimeout(load.soon); load.soon = setTimeout(load, 400);
    };
    document.addEventListener("visibilitychange", function () {
      if (document.hidden || !list) return;
      load();
      var key = here();
      if (key && !isDraft(key)) fetchOne(key).catch(function () {});      // lt-allow: the page keeps what it has; the status line says when the server is gone
    });
    document.addEventListener("keydown", function (e) {
      if (!onDesk() || e.altKey || !(e.ctrlKey || e.metaKey) || String(e.key).toLowerCase() !== "z" && String(e.key).toLowerCase() !== "y") return;
      if (document.querySelector(".modal-bg") || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable) return;
      e.preventDefault(); e.stopImmediatePropagation();
      step(e.shiftKey || String(e.key).toLowerCase() === "y" ? "redo" : "undo");
    }, true);

    var api = T.desks = {
      isId: isId, on: onDesk, key: here, get: function (key) { return cache[key] || null; }, list: function () { return list || []; }, load: load, fetch: fetchOne, take: take, send: send, forget: forget,
      /** A draft has its place on the server now: the same page goes on under its own address. */
      become: function (old, key) { if (here() !== old) return; S.cur.id = "desk:" + key; put(key, true, true); },
      find: build, has: function (id) { return !!build(id); }, wait: wait, open: openDesk, changed: changed, remove: remove, add: add, step: step, bar: bar, line: line, sidebar: sidebar, menu: menu, rename: rename, block: blockCard, empty: empty, keep: keep,
      stepWords: stepWords, ask: ask, paint: function () { if (onDesk()) app.paint(); else app.paintSidebar(); }, put: put
    };
    return api;
  };

  /** What changed since a text was written: the names of the blocks it was written from that show something else now. items: the cards of its page. */
  T.deskStale = function (item, items) {
    var b = item.block, basis = b && b.kind === "brief" && b.basis;
    if (!basis) return [];
    return Object.keys(basis).filter(function (id) {
      var was = basis[id], it = items.find(function (x) { return x.uid === "ai-" + id; });
      if (!it) return true;
      return it.block ? it.block.sig !== was.sig : !sameParams(T.savedItem(it).params, was.params);
    }).map(function (id) {
      var it = items.find(function (x) { return x.uid === "ai-" + id; }), now = it && (it.block ? it.block.title : it.title);
      return { title: basis[id].title, now: now && now !== basis[id].title ? now : "", gone: !it };
    });
  };
})(window.T);
