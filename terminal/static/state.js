/* The accepted document stays separate from live edits and one-shot import candidates. */
(function (T) {
  "use strict";
  var words = T.stateWords = {
    undo: "Undo last deletion",
    replace: "Replace ", add: "Add ",
    recover: "Restore the latest good copy", fresh: "Start fresh", kept: "Existing copies will be kept.",
    snapshots: "Restore saved work", none: "No saved copies yet.", preview: "Preview", remove: "Remove ",
    unavailable: "Could not list saved copies. Check the folder and try again.",
    earlier: "from an earlier folder", damaged: "Damaged copies", copy: " (restored copy)",
    layouts: " Layouts", personal: " Notes, lists, pins and reviews", missing: "Add what is missing",
    choose: "Choose what to restore", replaceAll: "Replace", replaceHint: "Current layout changes will be replaced.",
    waiting: "Not saved. Reopen when dashboards are ready.",
    saving: "Saving", saved: "Saved", retry: "Not saved, retrying", failed: "Not saved", again: "Retry",
    changed: "Changed in another window: ", review: ". Use your edits here? Cancel keeps the saved version.",
    other: "This is another copy of the app. Reload.",
    root: "The saved workspace changed. Download your draft, then reopen.",
    draft: "Download draft", unreadable: "Saved work is unavailable. Reopen to recover it.",
    damagedFile: "The saved file is damaged or unreadable.", missingFile: "The saved file is missing.",
    reopen: " Download your draft, then reopen to recover your work.",
    large: "Saved work exceeds 5 MB. Download your draft, reduce its size and try again.",
    busy: "Another window is saving. Waiting to try again.",
    unreachable: "The app is not answering. Try again.",
    gone: "This copy was cleaned away to make room for newer ones. Choose another.",
    removed: "Already removed.", last: "This is your only list, so it stays.",
    present: "Already there: ", nothing: "Everything is already there. Nothing was changed.",
    stale: "Saved work changed. Review again.", finish: "Finish saving first.", cancel: "Cancel",
    unmatched: "The layout version, card or list could not be matched safely. Keep the original file.",
    both: " Keep both copies of matching lists and personal dashboards. Clear to replace.",
    private: "Restore private data? Matching entries, pins and reviews will change.", layout: "Import these layout changes?",
    apply: "Apply"
  };
  var copy = function (x) { return JSON.parse(JSON.stringify(x)); };
  var record = function (x) { return x && typeof x === "object" && !Array.isArray(x); };
  var same = function (a, b) { return a === b || JSON.stringify(a) === JSON.stringify(b); };
  T.newStateId = function () {
    return Array.from(crypto.getRandomValues(new Uint8Array(16)), function (b) { return b.toString(16).padStart(2, "0"); }).join("");
  };

  // Assign one owner to each change. Arrays of identified objects merge by id, never by position.
  T.mergeEdits = function (base, mine, saved, keepRemote, touched) {
    var conflicts = [], paths = Object.keys(touched || {}).filter(function (k) { return touched[k] > (base._rev || 0); });
    function join(a, b, c, path) {
      if (same(a, b)) return c;
      if (same(b, c)) return b;
      if (b === undefined && record(c) && !Object.keys(c).length) return b;
      if (c === undefined && record(b) && !Object.keys(b).length) return c;
      if (path === "private.recent" || path === "ui.history") {
        if (!Array.isArray(b) || !Array.isArray(c)) return b;
        var keyOf = function (r) { return path === "private.recent" ? r.s : JSON.stringify(r); };
        var prior = new Set((Array.isArray(a) ? a : []).map(keyOf)), seen = new Set();
        var newest = b.filter(function (r, i) { return !i || !prior.has(keyOf(r)); });
        return newest.concat(c, b).filter(function (r) {
          var k = keyOf(r);
          if (seen.has(k)) return false;
          seen.add(k); return true;
        }).slice(0, path === "private.recent" ? 12 : undefined);
      }
      if (same(a, c) && !paths.some(function (k) {
        return !path || k === path || k.startsWith(path + ".") || path.startsWith(k + ".");
      })) return b;
      if (path === "last") return b;
      if (path === "_rev" || path === "_op") return c;
      var list = path === "private.watchlists", tabs = /^dashboards\.[^.]+\.tabs$/.test(path);
      if ((list || tabs) && Array.isArray(b) && Array.isArray(c) && (a === undefined || Array.isArray(a))) {
        function index(rows) { return Object.fromEntries((rows || []).map(function (r) { return [r.id, r]; })); }
        var old = index(a), local = index(b), remote = index(c);
        var shared = function (row) { return old[row.id] && local[row.id] && remote[row.id]; };
        var order = join((a || []).filter(shared).map(id), b.filter(shared).map(id), c.filter(shared).map(id), path + ".order");
        function id(row) { return row.id; }
        if (Object.keys(old).length === (a || []).length && Object.keys(local).length === b.length &&
            Object.keys(remote).length === c.length) {
          return Array.from(new Set(order.concat(Object.keys(remote), Object.keys(local)))).map(function (key) {
            return join(old[key], local[key], remote[key], path + "." + key);
          }).filter(Boolean);
        }
      }
      var unit = /^private\.(watchlists|checkpoints|peers)\.[^.]+$|^dashboards\.[^.]+\.(tabs|overrides)\.[^.]+$/.test(path);
      if (!unit && record(b) && record(c) && (a === undefined || record(a))) {
        var out = Object.create(null);
        new Set(Object.keys(b).concat(Object.keys(c))).forEach(function (k) {
          var v = join(a && a[k], b[k], c[k], path ? path + "." + k : k);
          if (v !== undefined) out[k] = v;
        });
        return out;
      }
      conflicts.push((b || c || a || {}).name || path);
      return keepRemote ? c : b;
    }
    return { state: join(base, mine, saved, ""), conflicts: conflicts };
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
  // A busy file is never damaged or changed. Say so, wait and ask again.
  T.patient = async function (url, options, waiting) {
    for (var i = 0; ; i++) {
      var r = await T.request(url, options), answer = await r.json();
      if (!answer.busy || i === 3) return { response: r, answer: answer };
      waiting(words.busy);
      await new Promise(function (resolve) { setTimeout(resolve, 250 * (i + 1)); });
    }
  };
  T.putState = function (options, waiting) { return T.patient("/api/state", options, waiting); };
  T.stateWriter = function (api) {
    var base, token, timer, active, dirty = false, attempt = 0, serial = 0, special, uncertain, paused, channel, why = "";
    var S = api.S, signal = api.status, owner;
    function adopt(st, sync) { api.adopt(st, sync); owner = S.state; }
    function stopTimer() { clearTimeout(timer); timer = null; }
    var retryAction;
    function status(key, detail) {
      why = detail || "";
      signal.textContent = words[key];
      if (api.problem) api.problem(detail);
      signal.setAttribute("role", "status");
      if (key === "retry" || key === "failed") {
        var button = document.createElement("button");
        button.className = "btn"; button.textContent = words.again; button.onclick = retryAction || flush;
        if (!paused && !S.stateBroken) signal.append(" ", button);
        var download = button.cloneNode();
        download.textContent = words.draft;
        download.onclick = function () { api.download(JSON.parse(api.serialize())); };
        signal.append(" ", download);
      }
    }
    function accepted(st, tag) {
      base = copy(st); token = tag; attempt = 0;
      S.state._rev = st._rev;
      if (channel) channel.postMessage(st._rev);
    }
    function schedule(ms) { stopTimer(); timer = setTimeout(flush, ms); }
    function provisional() {
      if (S.dashboardsShown === "built") return false;
      status("waiting");
      return true;
    }
    // A closing page delivers at most 64 KB, so a document that may exceed it never waits for more edits.
    var large = false, LARGE = 50000;
    function atOnce() {
      try { return large || new Blob([api.serialize()]).size >= LARGE; } catch (e) { return false; } // The save reports it.
    }
    function mark() {
      if (S.stateBroken || !base || owner !== S.state) return;
      serial++; dirty = true; retryAction = null;
      if (provisional()) return;
      status(paused ? "failed" : "saving");
      if (active || paused) return;
      if (atOnce()) flush(); else schedule(60);
    }
    function retry(detail) {
      status("retry", detail);
      schedule([2000, 5000, 15000, 60000][Math.min(attempt++, 3)]);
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
    async function reconcile(st, tag) {
      if (apart(tag)) return;
      var other = unpack(st), current = JSON.parse(api.serialize());
      var result = T.mergeEdits(base, current, other, false, st._touched);
      if (result.conflicts.length) {
        var before = serial;
        var local = await T.confirm(words.changed + result.conflicts.join(", ") + words.review, "Use mine");
        if (serial !== before) { schedule(0); return; }
        if (!local) result = T.mergeEdits(base, current, other, true, st._touched);
      }
      base = copy(other); token = tag;
      result.state._rev = other._rev;
      adopt(copy(result.state), true);
      schedule(0);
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
      var body = job.body;
      var bytes = new Blob([body]).size;
      if (bytes > 5 * 1024 * 1024) return { failed: true, detail: words.large };
      large = bytes >= LARGE;
      if (large && token && job.kind === "save") {
        var delta = changesSince(base, documentSent);
        if (delta.length < body.length) { body = delta; headers["X-State-Delta"] = "1"; }
      }
      var sent = await T.putState({ method: "PUT", headers: headers, body: body,
        keepalive: (exit || large) && new Blob([body]).size < 60000 }, function (detail) { status("retry", detail); });
      var r = sent.response, answer = sent.answer, next = r.headers.get("X-State-Base");
      if (r.status === 409 && answer.state) {
        if (received(answer.state, job, next)) return { token: next, rev: answer.state._rev, state: answer.state };
        return { changed: answer.state, token: next };
      }
      if (r.ok && answer.ok === true && answer.rev === (base._rev || 0) + 1 &&
          (!token || (answer.op === job.id && next && scope(next) === scope(token)))) return { token: next, rev: answer.rev, state: answer.state };
      return { failed: true, retry: answer.busy || answer.temporary, broken: answer.state_unreadable,
        detail: r.status === 413 ? words.large : answer.detail };
    }
    async function run(exit) {
      var job, result;
      try {
        job = special || uncertain || { id: T.newStateId(), body: api.serialize(), seq: serial, kind: "save" };
        var documentSent = JSON.parse(job.body);
        if (!special) uncertain = job;
        result = await send(job, exit, documentSent);
        uncertain = null;
        if (result.changed) {
          if (special) {
            special = null;
            if (apart(result.token)) return false;
            if (dirty) { await reconcile(result.changed, result.token); return false; }
            token = result.token; base = copy(unpack(result.changed)); adopt(copy(base), true);
            retryAction = job.review;
            status("failed"); return false;
          }
          await reconcile(result.changed, result.token);
          return false;
        }
        if (result.failed) {
          if (result.broken) { special = null; broken(result); }
          else if (special) { special = null; retryAction = job.review; status("failed", result.detail); }
          else if (result.retry) retry(result.detail); else status("failed", result.detail);
          return false;
        }
        documentSent._rev = result.rev;
        dirty = serial !== job.seq;
        if (dirty && (special || result.state)) {
          if (!special) base = documentSent;
          special = null;
          await reconcile(result.state || documentSent, result.token);
          if (paused) return false;
          stopTimer();
          return await run(exit);
        }
        accepted(result.state ? unpack(result.state) : documentSent, result.token);
        if (special || result.state) { adopt(copy(base), !special); special = null; }
        if (dirty) schedule(0); else status("saved");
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
              if (dirty) await reconcile(latest, now);
              else { accepted(unpack(latest), now); adopt(copy(base)); status("saved"); }
              return landed;
            }
          } catch (e) { api.notice(words.unreadable); }
          special = null; retryAction = job.review; status("failed");
        } else retry();
        return false;
      } finally {
        active = null;
      }
    }
    function flush(exit) {
      if (active) return active;
      if (paused || S.stateBroken || (!dirty && !special)) return Promise.resolve(!dirty && !special);
      if (provisional()) return Promise.resolve(false);
      stopTimer();
      active = Promise.resolve().then(function () { return run(exit === true); });
      return active;
    }
    async function refresh(force) {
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
          else if (api.problem) api.problem(why);
          return false;
        }
        if (token !== expected) return;
        if (apart(tag)) return false;
        if (expected === tag) return true;
        var st = unpack(got.answer);
        if (dirty || active || token !== expected || (force !== true && document.querySelector(".modal"))) return;
        token = tag; base = copy(st); adopt(st, true);
        return true;
      } catch (e) { why = words.unreachable; return false; }
    }
    /** Bring this window up to date. Resolves to "" or to the sentence that says why it is not. */
    async function current() {
      if (active) await active;
      if (dirty) await flush();
      if (paused || S.stateBroken) return paused || words.unreadable;
      if (dirty || active || provisional()) return why || words.finish;
      return !token || await refresh(true) === true ? "" : paused || why || words.finish;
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
      stopTimer();
      window.removeEventListener("focus", refresh);
      window.removeEventListener("pagehide", hide);
      document.removeEventListener("visibilitychange", hidden);
      window.removeEventListener("beforeunload", unload);
      if (channel) channel.close();
    }
    return { close: close, start: start, current: current, settle: settle, mark: mark, flush: flush, refresh: refresh, pending: function () { return !!(dirty || special); },
      version: function () { return token; }, accepted: function () { return copy(base); },
      commit: function (candidate, expected, kind, review) {
        if (provisional() || active || dirty || special || S.stateBroken || token !== expected) return Promise.resolve(false);
        retryAction = null;
        special = { id: T.newStateId(), body: JSON.stringify(candidate), seq: serial, kind: kind, review: review };
        status("saving"); return flush();
      } };
  };
})(window.T);
