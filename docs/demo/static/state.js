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
    restore: "Replace this layout? Lists, reviews and privacy settings stay here. Some pins may lose their cards.",
    waiting: "Not saved. Reopen when dashboards are ready.",
    saving: "Saving", saved: "Saved", retry: "Not saved, retrying", failed: "Not saved", again: "Retry",
    changed: "Changed in another window: ", review: ". Use your edits here? Cancel keeps the saved version.",
    root: "The saved workspace changed. Download your draft, then reopen.",
    draft: "Download draft", unreadable: "Saved work is unavailable. Reopen to recover it.",
    stale: "Saved work changed. Review again.", finish: "Finish saving first.", cancel: "Cancel",
    unmatched: "The layout version, card or list could not be matched safely. Keep the original file.",
    both: " Keep both copies of matching lists and personal dashboards. Clear to replace.",
    private: "Restore private data? Matching entries, pins and reviews will change.", layout: "Import these layout changes?",
    apply: "Apply", reviewAgain: "Import not confirmed. Review and try again?"
  };
  var copy = function (x) { return JSON.parse(JSON.stringify(x)); };
  var record = function (x) { return x && typeof x === "object" && !Array.isArray(x); };
  var same = function (a, b) { return a === b || JSON.stringify(a) === JSON.stringify(b); };
  T.newStateId = function () {
    return Array.from(crypto.getRandomValues(new Uint8Array(16)), function (b) { return b.toString(16).padStart(2, "0"); }).join("");
  };

  // Assign one owner to each change. Arrays of identified objects merge by id, never by position.
  T.mergeEdits = function (base, mine, saved, keepRemote) {
    var conflicts = [];
    function join(a, b, c, path) {
      if (same(a, b)) return c;
      if (same(a, c) || same(b, c)) return b;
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

  T.stateWriter = function (api) {
    var base, token, timer, active, dirty = false, attempt = 0, serial = 0, special, uncertain, paused, channel;
    var S = api.S, signal = api.status, owner;
    function adopt(st, sync) { api.adopt(st, sync); owner = S.state; }
    function stopTimer() { clearTimeout(timer); timer = null; }
    function status(key) {
      signal.textContent = words[key];
      signal.setAttribute("role", "status");
      if (key === "retry" || key === "failed") {
        var button = document.createElement("button");
        button.className = "btn"; button.textContent = words.again; button.onclick = flush;
        signal.append(" ", button);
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
    function mark() {
      if (S.stateBroken || !base || owner !== S.state) return;
      serial++; dirty = true;
      if (provisional()) return;
      status("saving");
      if (!active && !paused) schedule(60);
    }
    function retry() {
      status("retry");
      schedule([2000, 5000, 15000, 60000][Math.min(attempt++, 3)]);
    }
    function scope(tag) { return (tag || "").split(".")[0]; }
    function unpack(st) {
      var x = Object.assign({ v: 4, dashboards: {}, last: null }, st);
      Object.keys(x).forEach(function (k) { if (k[0] === "_" && k !== "_rev") delete x[k]; });
      T.migratePrivateState(x);
      x.ui = x.ui || {}; x.ui.collapsed = x.ui.collapsed || {};
      if (x.ui.addr === undefined) x.ui.addr = true;
      return x;
    }
    async function reconcile(st, tag) {
      if (scope(token) !== scope(tag)) {
        paused = true; status("failed"); api.notice(words.root); return;
      }
      var other = unpack(st), current = JSON.parse(api.serialize());
      var result = T.mergeEdits(base, current, other);
      if (result.conflicts.length) {
        var before = serial;
        var local = await T.confirm(words.changed + result.conflicts.join(", ") + words.review, "Use mine");
        if (serial !== before) { schedule(0); return; }
        if (!local) result = T.mergeEdits(base, current, other, true);
      }
      base = copy(other); token = tag;
      result.state._rev = other._rev;
      adopt(copy(result.state), true);
      schedule(0);
    }
    async function send(job, exit) {
      var headers = { "Content-Type": "application/json", "X-State-Op": job.id, "X-State-Action": job.kind };
      if (token) headers["X-State-Base"] = token;
      var r = await T.request("/api/state", { method: "PUT", headers: headers, body: job.body,
        keepalive: !!exit && job.body.length < 60000 });
      var answer = await r.json(), next = r.headers.get("X-State-Base");
      if (r.status === 409 && answer.state) {
        if (scope(next) === scope(token) && answer.state._op === job.id && answer.state._rev === (base._rev || 0) + 1) return { token: next, rev: answer.state._rev };
        return { changed: answer.state, token: next };
      }
      if (r.ok && answer.ok === true && answer.rev === (base._rev || 0) + 1 &&
          (!token || (answer.op === job.id && next && scope(next) === scope(token)))) return { token: next, rev: answer.rev };
      return { failed: true, retry: r.status >= 500 && !answer.state_unreadable };
    }
    async function run(exit) {
      var job, result;
      try {
        job = special || uncertain || { id: T.newStateId(), body: api.serialize(), seq: serial, kind: "save" };
        var documentSent = JSON.parse(job.body);
        if (!special) uncertain = job;
        result = await send(job, exit);
        uncertain = null;
        if (result.changed) {
          if (special) { special = null; api.notice(words.stale); status("failed"); return false; }
          await reconcile(result.changed, result.token);
          return false;
        }
        if (result.failed) {
          if (special) { special = null; status("failed"); }
          else if (result.retry) retry(); else status("failed");
          return false;
        }
        documentSent._rev = result.rev;
        accepted(documentSent, result.token);
        if (special) { special = null; adopt(copy(base)); }
        dirty = serial !== job.seq;
        if (dirty) schedule(0); else status("saved");
        return true;
      } catch (err) {
        if (special) {
          try {
            var check = await T.request("/api/state", { cache: "no-store" }), latest = await check.json();
            if (check.ok && latest._op === job.id && latest._rev === (base._rev || 0) + 1 &&
                scope(check.headers.get("X-State-Base")) === scope(token)) {
              accepted(unpack(latest), check.headers.get("X-State-Base"));
              special = null; adopt(copy(base)); status("saved"); return true;
            }
          } catch (e) { api.notice(words.unreadable); }
          special = null; status("failed");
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
    async function refresh() {
      if (S.dashboardsShown !== "built" || !base || !token || S.stateBroken || paused || special || active) return;
      if (dirty) { flush(); return; }
      var expected = token;
      try {
        var r = await T.request("/api/state", { cache: "no-store" });
        var tag = r.headers.get("X-State-Base");
        if (!r.ok || scope(expected) !== scope(tag)) return false;
        if (expected === tag) return true;
        var st = unpack(await r.json());
        if (dirty || active || token !== expected || document.querySelector(".modal")) return;
        token = tag; base = copy(st); adopt(st, true);
        return true;
      } catch (e) { return false; }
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
    }
    function unload(e) {
        if (dirty || special) { e.preventDefault(); e.returnValue = ""; }
    }
    function hide() { if (dirty) flush(true); }
    function close() {
      stopTimer();
      window.removeEventListener("focus", refresh);
      window.removeEventListener("pagehide", hide);
      window.removeEventListener("beforeunload", unload);
      if (channel) channel.close();
    }
    return { close: close, start: start, mark: mark, flush: flush, refresh: refresh, pending: function () { return !!(dirty || special); },
      version: function () { return token; }, accepted: function () { return copy(base); },
      commit: function (candidate, expected, kind) {
        if (provisional() || active || dirty || special || S.stateBroken || token !== expected) return Promise.resolve(false);
        special = { id: T.newStateId(), body: JSON.stringify(candidate), seq: serial, kind: kind };
        status("saving"); return flush();
      } };
  };
})(window.T);
