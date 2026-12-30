/* The accepted document stays separate from live edits and one-shot import candidates. */
(function (T) {
  "use strict";
  var words = T.stateWords = {
    undo: "Undo: deleted ", away: "This was deleted in another window meanwhile.", discard: "Discard your changes to ", reset: "Reset", del: "Delete",
    remove: "Delete ", snapshots: "Restore saved work…", copy: " (restored copy)",
    saving: "Saving", saved: "Saved", retry: "Not saved, retrying", failed: "Not saved", again: "Retry",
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
    unready: "The dashboards could not be prepared, so this is not possible now. Nothing was changed. Press Restart, at the top or in the ⋯ menu, then try again.",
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
      signal.className = /^(retry|failed)$/.test(key) ? "unsaved" : "muted small";
      if (api.problem) api.problem(detail);
      signal.setAttribute("role", "status");
      if (key === "retry" || key === "failed") {
        var button = document.createElement("button");
        button.className = "btn"; button.textContent = words.again; button.onclick = retryAction || function () { T.askNow(); if (api.look) api.look(); flush(); };
        if (!paused && !S.stateBroken) signal.append(" ", button);
        var download = button.cloneNode();
        download.textContent = words.draft;
        download.onclick = function () { api.download(JSON.parse(api.serialize())); };
        signal.append(" ", download);
      }
      if (key === "retry" || key === "failed" && waiting) draft(); else if (key === "saved" && api.store) api.store(null);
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
      status(why.retry ? "retry" : "failed", why.detail);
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
          else if (special) { special = null; retryAction = job.review; status("failed", result.detail); }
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
          special = null; retryAction = job.review; status("failed");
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
    return { close: close, start: start, current: current, settle: settle, settled: settled,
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
