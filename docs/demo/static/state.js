/* The accepted document stays separate from live edits and one-shot import candidates. */
(function (T) {
  "use strict";
  var words = T.stateWords = {
    undo: "Undo: deleted ", away: "This was deleted in another window meanwhile.", discard: "Discard your changes to ", reset: "Reset", del: "Delete",
    remove: "Delete ", snapshots: "Restore saved work…", copy: " (restored copy)",
    saving: "Saving", saved: "Saved", retry: "Not saved, retrying", yet: "Not saved yet", failed: "Not saved", again: "Retry",
    undecided: "Both windows changed the same thing. Your edit is still here: choose which one to keep.",
    other: "This is another copy of the app. Reload.",
    root: "The saved workspace changed. Download your draft, then reopen.",
    draft: "Download draft", unreadable: "Saved work is unavailable. Reopen to recover it.",
    damagedFile: "Your saved work file is damaged.", missingFile: "Your saved work file is missing.",
    reopen: " Download your draft, then reopen to recover your work.",
    large: "Saved work exceeds 5 MB. Download your draft, reduce its size and try again.",
    busy: "Another program is using your saved work. Trying again.",
    blocked: " cannot be used: another program or its rights block it. Close that program or allow writing to the file.",
    unreachable: "The app is not answering. Try again.",
    removed: "Already removed.", last: "This is your only list, so it stays.",
    early: "The dashboards are still being prepared. Nothing was changed. Try again in a minute.",
    unready: "The dashboards could not be prepared, so this is not possible now. Nothing was changed. Press Restart, at the foot of the sidebar or in the menu of the top bar, then try again.",
    stale: "Saved work changed. Review again.", finish: "Finish saving first.",
    unmatched: "The layout version, card or list could not be matched safely. Keep the original file."
  };
  var copy = function (x) { return JSON.parse(JSON.stringify(x)); };
  var record = function (x) { return x && typeof x === "object" && !Array.isArray(x); };
  var same = function (a, b) { return a === b || JSON.stringify(a) === JSON.stringify(b); };
  /** What saved work says about cards by their id. Card ids are places in a set of dashboards (start_state.BY_ID on the service). */
  T.CARD_KEYS = ["v", "uidrev", "dashboards", "cardview", "srcsel", "viewsel", "colsel", "libsel"];
  /** Comparable text of it: the order of the keys says nothing, and an empty entry is none. */
  T.cardText = function (doc) {
    function bare(x) {
      if (!record(x)) return x;
      var out = {};
      Object.keys(x).sort().forEach(function (k) {
        var y = bare(x[k]);
        if (!(y == null || (typeof y === "object" && !Object.keys(y).length))) out[k] = y;
      });
      return out;
    }
    var out = { pins: (doc.private || {}).wlsel };
    T.CARD_KEYS.concat("x").forEach(function (k) { out[k] = doc[k]; });
    return JSON.stringify(bare(out));
  };
  T.newStateId = function () {
    return Array.from(crypto.getRandomValues(new Uint8Array(16)), function (b) { return b.toString(16).padStart(2, "0"); }).join("");
  };

  function changesSince(base, current) {
    var edits = [];
    function walk(a, b, path) {
      if (same(a, b)) return;
      if (record(a) && record(b)) {
        new Set(Object.keys(a).concat(Object.keys(b))).forEach(function (k) {
          if (path.length || k[0] !== "_") walk(a[k], b[k], path.concat(k));
        });
      } else edits.push(b === undefined ? [path] : [path, b]);
    }
    walk(base, current, []);
    return JSON.stringify({ _rev: current._rev, changes: edits });
  }
  var BLOCKED = 30000, held = Object.create(null), wake = function () {};
  /** How long the service has answered "busy" to this request without a break. A minute without asking starts anew. */
  function busyFor(key, busy) {
    var now = Date.now(), h = held[key];
    if (!busy) { delete held[key]; return 0; }
    if (!h || now - h.last > 60000) h = held[key] = { since: now };
    h.last = now;
    return now - h.since;
  }
  /**
   * A busy file is never damaged or changed. Say so, wait and ask again: four times, or for `keepOn` milliseconds.
   * After half a minute the reason names the file, since rights can look the same as a program that holds it.
   */
  T.patient = async function (url, options, waiting, keepOn) {
    var key = (options && options.method || "GET") + url, start = Date.now();
    for (var i = 0; ; i++) {
      var r = await T.request(url, options), answer = await r.json(), blocked = busyFor(key, answer.busy) >= BLOCKED;
      if (!answer.busy) return { response: r, answer: answer };
      if (blocked) answer.detail = "The file " + (answer.file || "local/state/state.json") + words.blocked;
      if (keepOn ? Date.now() - start >= keepOn : i >= 3) return { response: r, answer: answer };
      waiting(answer.detail || words.busy, blocked);
      await new Promise(function (resolve) {
        var timer = setTimeout(resolve, Math.min(250 * (i + 1), 2000));
        wake = function () { clearTimeout(timer); resolve(); };
      });
    }
  };
  /** Ask again now instead of after the pause. */
  T.askNow = function () { wake(); };
  T.putState = function (options, waiting, keepOn) { return T.patient("/api/state", options, waiting, keepOn); };
  T.stateWriter = function (api) {
    var base, token, timer, active, keeping = null, dirty = false, attempt = 0, serial = 0, special, uncertain, paused, channel, why = "";
    var S = api.S, signal = api.status, owner;
    /** how: "sync" (another window's work), "own" (a deletion here) or nothing: open the restored work afresh. */
    function adopt(st, how) { api.adopt(st, how); owner = S.state; }
    function stopTimer() { clearTimeout(timer); timer = null; }
    var retryAction, session = T.newStateId();
    function status(key, detail) {
      why = detail || "";
      signal.textContent = words[key];
      signal.className = /^(retry|yet|failed)$/.test(key) ? "unsaved" : "muted small";
      if (api.problem) api.problem(detail);
      signal.setAttribute("role", "status");
      if (/^(retry|yet|failed)$/.test(key)) {
        var button = document.createElement("button");
        button.className = "btn"; button.textContent = words.again; button.onclick = retryAction || function () { T.askNow(); if (api.look) api.look(); flush(); };
        if (!paused && !S.stateBroken && key !== "yet") signal.append(" ", button);
        var download = button.cloneNode();
        download.textContent = words.draft;
        download.onclick = function () { api.download(JSON.parse(api.serialize())); };
        signal.append(" ", download);
      }
      if (key === "retry" || key === "yet" || key === "failed" && waiting) draft(); else if (key === "saved" && api.store) api.store(null);
    }
    /** What is not saved yet, for a reload of this tab. */
    function draft() {
      if (!api.store) return;
      try { api.store({ token: token, base: base, doc: JSON.parse(api.serialize()) }); } catch (e) { /* the save itself reports it */ }   // lt-allow: this copy only helps a reload
    }
    function accepted(st, tag) {
      base = copy(st); token = tag; attempt = 0;
      S.state._rev = st._rev;
      if (channel) channel.postMessage(st._rev);
      if (api.saved) api.saved(st);
    }
    function schedule(ms) { stopTimer(); timer = setTimeout(flush, ms); }
    // Until the dashboards built on this computer are on the page, what is changed on cards stays here, shown like a save
    // that waits for its file. Everything else is saved.
    var waiting = false;
    function provisional() { return S.dashboardsShown !== "built"; }
    function early() { return !api.why || api.why().retry ? words.early : words.unready; }
    function cardsWait(doc) { return provisional() && (!api.waits || api.waits(base, doc)); }
    function sendable(doc) {
      var out = copy(doc), pins = (base.private || {}).wlsel;
      T.CARD_KEYS.concat("last").forEach(function (k) { if (base[k] === undefined) delete out[k]; else out[k] = copy(base[k]); });
      out.private = out.private || {};
      if (pins === undefined) delete out.private.wlsel; else out.private.wlsel = copy(pins);
      Object.keys(out.groups || {}).forEach(function (id) { if (/^user:/.test(id) && !(out.dashboards || {})[id]) delete out.groups[id]; });
      return JSON.parse(changesSince(base, out)).changes.length ? out : null;
    }
    /** All that can be saved now is saved. True when nothing waits. */
    function hold(doc) {
      dirty = waiting = cardsWait(doc);
      if (!waiting) { status("saved"); return true; }
      var why = api.why ? api.why() : { retry: true };
      status(why.retry ? "yet" : "failed", why.detail);
      return false;
    }
    // A closing page delivers at most 64 KB, so a document that may exceed it never waits for more edits.
    var large = false, LARGE = 50000;
    function atOnce() {
      try { return large || new Blob([api.serialize()]).size >= LARGE; } catch (e) { return false; } // The save reports it.
    }
    function mark() {
      if (S.stateBroken || !base || owner !== S.state) return;
      serial++; dirty = true; retryAction = null;
      if (!waiting || paused) status(paused ? "failed" : "saving");
      if (active || paused) return;
      if (atOnce()) flush(); else schedule(60);
    }
    function retry(detail, busy) {
      status("retry", detail);
      schedule([2000, 5000, 15000, 60000][Math.min(attempt++, busy ? 1 : 3)]);
    }
    /** A reviewed action did not happen. What was edited meanwhile is saved by itself all the same. */
    function dropped(job, detail, busy) {
      special = null;
      if (dirty) { retryAction = null; retry(detail, busy); return; }
      retryAction = job.review; status("failed", detail);
    }
    function scope(tag) { return (tag || "").split(".")[0]; }
    /** The folder or its history is not the one this window opened: write nothing, adopt nothing. */
    function apart(tag) {
      if (scope(token) === scope(tag)) return false;
      paused = scope(token).split("-")[0] === scope(tag).split("-")[0] ? words.root : words.other;
      stopTimer(); status("failed"); api.notice(paused);
      return true;
    }
    function unpack(st) {
      var x = Object.assign({ v: 4, dashboards: {}, last: null }, st);
      Object.keys(x).forEach(function (k) { if (k[0] === "_" && k !== "_rev") delete x[k]; });
      T.migratePrivateState(x);
      if (api.project) x = api.project(x);
      x.ui = x.ui || {}; x.ui.collapsed = x.ui.collapsed || {};
      if (x.ui.addr === undefined) x.ui.addr = true;
      if (x.ui.setup !== undefined && T.pageRules && !(x.ui.setup = T.pageRules.clean(x.ui.setup))) delete x.ui.setup;      // what a person sees is never decided by a damaged answer
      return x;
    }
    /** Merge the edits made here into what the file holds now. False when a question stayed open: nothing changes then. */
    async function reconcile(st, tag) {
      if (apart(tag)) return false;
      var other = unpack(st);
      var decided = await T.decideEdits(base, function () { return JSON.parse(api.serialize()); }, other, st._touched);
      if (!decided) { status("failed", words.undecided); return false; }
      base = copy(other); token = tag;
      decided.state._rev = other._rev;
      adopt(copy(decided.state), decided.answers["dashboards." + (S.cur && S.cur.id)] ? "own" : "sync");
      if (decided.said && api.notNow) api.notNow(decided.said);
      return true;
    }
    function received(st, job, tag) {
      var rev = (base._rev || 0) + 1;
      return scope(tag) === scope(token) && ((st._op === job.id && st._rev === rev) ||
        (Array.isArray(st._ops) && st._ops.some(function (row) { return row && row[0] === job.id && row[1] === rev; })));
    }
    function broken(answer) {
      S.stateBroken = true;
      var detail = answer.missing || /missing/i.test(answer.detail) ? words.missingFile : words.damagedFile;
      status("failed"); api.notice(detail + words.reopen);
    }
    async function send(job, exit, documentSent) {
      var headers = { "Content-Type": "application/json", "X-State-Op": job.id, "X-State-Action": job.kind };
      if (token) headers["X-State-Base"] = token;
      if (S.dashboardsShown) headers["X-Dashboards"] = S.dashboardsShown;      // the card set this page was built from
      if (job.what) headers["X-State-What"] = encodeURIComponent(job.what);
      if (job.keep) headers["X-State-Keep"] = "1";
      headers["X-State-Session"] = session;
      var body = job.body;
      var bytes = new Blob([body]).size;
      if (bytes > 5 * 1024 * 1024) return { failed: true, detail: words.large };
      large = bytes >= LARGE;
      if (large && token && job.kind === "save") {
        var delta = changesSince(base, documentSent);
        if (delta.length < body.length) { body = delta; headers["X-State-Delta"] = "1"; }
      }
      var sent = await T.putState({ method: "PUT", headers: headers, body: body,
        keepalive: (exit || large) && new Blob([body]).size < 60000 }, function (detail) { status("retry", detail); },
        job.kind === "save" ? 0 : BLOCKED);          // an edit is sent again later by itself, a reviewed action is not
      var r = sent.response, answer = sent.answer, next = r.headers.get("X-State-Base");
      if (r.status === 409 && answer.state) {
        if (received(answer.state, job, next)) return { token: next, rev: answer.state._rev, state: answer.state };
        return { changed: answer.state, token: next };
      }
      if (r.ok && answer.ok === true && answer.rev === (base._rev || 0) + 1 &&
          (!token || (answer.op === job.id && next && scope(next) === scope(token)))) return { token: next, rev: answer.rev, state: answer.state };
      return { failed: true, busy: answer.busy, retry: answer.busy || answer.temporary, broken: answer.state_unreadable,
        detail: r.status === 413 ? words.large : answer.detail };
    }
    /** One attempt. Undefined: the work was merged with what another window saved, so send it again. */
    async function attemptOnce(exit) {
      var job, result;
      try {
        job = special || uncertain;
        if (!job) {
          var body = api.serialize(), kept = !provisional() && keeping;
          if (provisional()) {
            var part = sendable(JSON.parse(body));
            if (!part) return hold(JSON.parse(body));
            body = JSON.stringify(part);
          } else if (waiting) { waiting = false; status("saving"); }
          job = { id: T.newStateId(), body: body, seq: serial, kind: "save", what: kept, keep: !!kept };
        }
        var documentSent = JSON.parse(job.body);
        if (!special) uncertain = job;
        result = await send(job, exit, documentSent);
        uncertain = null;
        if (result.changed) {
          if (special) {
            special = null;
            if (apart(result.token)) return false;
            if (dirty) { if (await reconcile(result.changed, result.token)) schedule(0); return false; }
            token = result.token; base = copy(unpack(result.changed)); adopt(copy(base), "sync");
            retryAction = job.review;
            status("failed"); return false;
          }
          return await reconcile(result.changed, result.token) ? undefined : false;
        }
        if (result.failed) {
          if (result.broken) { special = null; broken(result); }
          else if (special) dropped(job, result.detail, result.busy);
          else if (result.retry) retry(result.detail, result.busy); else status("failed", result.detail);
          return false;
        }
        if (job.keep && job.what === keeping) keeping = null;
        documentSent._rev = result.rev;
        dirty = serial !== job.seq || (!special && cardsWait(JSON.parse(api.serialize())));
        if (dirty && (special || result.state)) {
          if (!special) base = documentSent;
          special = null;
          return await reconcile(result.state || documentSent, result.token) ? undefined : false;
        }
        accepted(result.state ? unpack(result.state) : documentSent, result.token);
        if (special || result.state) { adopt(copy(base), !special ? "sync" : /^(delete|undo)$/.test(special.kind) ? "own" : ""); special = null; }
        if (dirty && provisional()) return undefined;
        if (dirty) schedule(0); else { waiting = false; status("saved"); }
        return true;
      } catch (err) {
        if (special) {
          try {
            var check = await T.patient("/api/state", { cache: "no-store" }, function () {});
            var latest = check.answer, now = check.response.headers.get("X-State-Base");
            if (check.response.ok && apart(now)) { special = null; return false; }
            var landed = check.response.ok && received(latest, job, now);
            // The history may no longer hold the operation. Showing what is saved now settles it either way.
            if (landed || (check.response.ok && now !== token)) {
              special = null;
              if (dirty) { if (await reconcile(latest, now)) schedule(0); }
              else { accepted(unpack(latest), now); adopt(copy(base)); status("saved"); }
              return landed;
            }
          } catch (e) { api.notice(words.unreadable); }
          dropped(job);
        } else retry();
        return false;
      }
    }
    async function run(exit) {
      try {
        for (;;) {
          stopTimer();
          var ended = await attemptOnce(exit);
          if (ended !== undefined) return ended;
        }
      } finally { active = null; }
    }
    /** True once everything done here is in the file. False when it is not and the save line says why. */
    async function settled() {
      while (dirty || special || active) {
        if (paused || S.stateBroken || !await flush()) return false;
      }
      return true;
    }
    function flush(exit) {
      if (active) return active;
      if (paused || S.stateBroken || (!dirty && !special)) return Promise.resolve(!dirty && !special);
      stopTimer();
      active = Promise.resolve().then(function () { return run(exit === true); });
      return active;
    }
    var later, told = false;
    async function refresh() {
      if (S.dashboardsShown !== "built" || !base || !token || S.stateBroken || paused || special || active) return;
      if (dirty) { flush(); return; }
      var expected = token;
      why = "";
      try {
        var got = await T.patient("/api/state", { cache: "no-store" }, function () {});
        var tag = got.response.headers.get("X-State-Base");
        if (!got.response.ok) {
          var error = got.answer;
          why = error.detail || words.unreachable;
          if (error.state_unreadable && error.missing !== undefined) broken(error);
          else if (api.problem) { api.problem(why); told = true; }
          if (error.busy) { clearTimeout(later); later = setTimeout(refresh, 2000); }
          return false;
        }
        if (told && api.problem) api.problem();
        told = false;
        if (token !== expected) return;
        if (apart(tag)) return false;
        if (expected === tag) return true;
        var st = unpack(got.answer);
        if (dirty || active || token !== expected) return;
        token = tag; base = copy(st); adopt(st, "sync");
        return true;
      } catch (e) { why = words.unreachable; return false; }
    }
    /** Bring this window up to date. Resolves to "" or to the sentence that says why it is not. */
    async function current() {
      if (active) await active;
      if (dirty) await settled();
      if (paused || S.stateBroken) return paused || words.unreadable;
      if (provisional()) return early();
      if (dirty || active) return why || words.finish;
      return !token || await refresh() === true ? "" : paused || why || words.finish;
    }
    /** A refused action was cancelled or is moot, and nothing is waiting to be saved. */
    function settle() {
      if (dirty || special || active || paused || S.stateBroken) return;
      retryAction = null; status("saved");
    }
    /** The reader goes on: "Saved" was about the page before. */
    function rest() { if (signal.textContent === words.saved && !dirty && !special) signal.textContent = ""; }
    function start(st, tag) {
      owner = S.state; token = tag; base = copy(unpack(st));
      // Stable across saves and fresh starts. The revision and generation stay in the write token.
      S.stateScope = scope(tag).split("-")[0] || null;
      if (tag && typeof BroadcastChannel === "function") {
        try {
          channel = new BroadcastChannel("terminal.state." + scope(tag));
          channel.onmessage = refresh;
        } catch (e) { channel = null; } // Focus and the next save still reconcile.
      }
      window.addEventListener("focus", refresh);
      window.addEventListener("beforeunload", unload);
      window.addEventListener("pagehide", hide);
      document.addEventListener("visibilitychange", hidden);
    }
    function unload(e) {
        if (dirty || special) { e.preventDefault(); e.returnValue = ""; }
    }
    function hide() { if (dirty) flush(true); }
    function hidden() { if (document.hidden) hide(); }
    function close() {
      stopTimer(); clearTimeout(later);
      window.removeEventListener("focus", refresh);
      window.removeEventListener("pagehide", hide);
      document.removeEventListener("visibilitychange", hidden);
      window.removeEventListener("beforeunload", unload);
      if (channel) channel.close();
    }
    return { close: close, start: start, rest: rest, current: current, settle: settle, settled: settled,
      /** The next save leaves a recovery copy of the work before it, named by what happened. */
      keep: function (what) { keeping = keeping || what; }, serial: function () { return serial; },
      /** Why something was refused before it began. */
      refusal: function () { return provisional() ? early() : words.finish; },
      idle: async function () { while (active) await active; },
      mark: mark, flush: flush, refresh: refresh, pending: function () { return !!(dirty || special); },
      version: function () { return token; }, accepted: function () { return copy(base); },
      commit: function (candidate, expected, kind, review, what) {
        if (active || dirty || special || S.stateBroken || token !== expected) return Promise.resolve(false);
        if (provisional() && T.cardText(candidate) !== T.cardText(base)) { if (api.notNow) api.notNow(early()); return Promise.resolve(false); }
        retryAction = null;
        special = { id: T.newStateId(), body: JSON.stringify(candidate), seq: serial, kind: kind, review: review, what: what };
        status("saving"); return flush();
      } };
  };
})(window.T);

/** Saved fields and built-in overrides. Read this window's current group and tab only when saving. */
window.T.savedLayouts = function (page) {
  "use strict";
  var T = window.T;
  var { S, groupValue, lastSeen } = page;
  var LAYOUT_KEYS = ["uidrev", "dashboards", "ui", "cardview", "srcsel", "viewsel", "colsel", "libsel", "groups", "collapsed", "order"];
  function plainObj(v) { return !!v && typeof v === "object" && !Array.isArray(v); }
  function pickSections(st, keys) {
    var out = {};
    keys.forEach(function (k) { if (hasOwn(st, k)) out[k] = st[k]; });
    return out;
  }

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
        if (id.indexOf("d:") === 0) delete c.value; else if ("value" in g) c.value = groupValue(id, g);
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
  /** Bring saved work to today's form, against the dashboards of this page. True when that is to be saved. */
  function migrateSaved(st) {
    var live = S.state;
    S.state = st;
    try {
      migrate();
      var converted = {};
      if ((st.v || 0) < 4) Object.keys(st.dashboards || {}).forEach(function (id) {
        var d = st.dashboards[id];
        if (id.indexOf("d:") === 0 && d && d.mode !== "overrides") converted[id] = 1;   // full copies migrateOverrides rebuilds
      });
      var m = migrateViewPrefs();
      var m2 = migrateOverrides();
      var m3 = applyUidMoves(converted);
      sanitizeChartPrefs(st);
      T.lastMigration = { viewPrefs: m, overrides: m2, uids: m3 };
      return !!(m.released.length || m2.migrated.length || m2.released.length || m3.save);
    } finally { S.state = live; }
  }

  return {
    cloneVal, markLegacy, mergeDashboard, diffDashboard, hasOwn, userTab,
    applyPrefs, setPref, UID_PREFS, cardSig, migrateSaved, plainObj,
    sanitizeChartPrefs, hasUidPrefs, sameAsDefault, savedDashboards, remapDashUids, cmpRev,
    applyUidMoves, normJson, pickSections, LAYOUT_KEYS
  };
};
