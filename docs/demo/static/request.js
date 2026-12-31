/* One request wrapper for the whole page (the only place fetch() is called), the error object every non-2xx answer
   carries ({error: {kind, message, retryable, retry_after}, detail, sources}), and the one error renderer. */
window.T = window.T || {};
(function (T) {
  "use strict";
  var DEFAULT_TIMEOUT = 30000;

  // A browser opens six connections to one address and lets everything else wait. Cards and streams (an answer of the assistant, the
  // chat's open question for news) share four of the terminal's own, so saving, search and service status always find one free.
  // A data service has its own six: five for cards, because bursts make sources (Yahoo especially) return nothing.
  var OWN = 4, SERVICE = 5, STREAMS = 3, STREAM = /^\/api\/(ai\/chat|chat\/feed\?.*)$/, STREAMED = {};
  var slots = {};
  /**
   * A place for one request to `host` ("self": this server). rank() is read each time a place comes free: 0 = the user looks at it or
   * asked for it, 1 = loaded ahead, 2 = a refresh by the clock. The last two leave one place for the first.
   * Returns {lease} at once, or {wait: Promise<lease>}; an abort leaves the queue.
   */
  function take(host, rank, signal) {
    var s = slots[host] = slots[host] || { n: 0, low: 0, streams: 0, q: [] }, entry = { rank: rank };
    if (signal && signal.aborted) return { wait: Promise.reject(aborted()) };
    var lease = !s.q.some(function (e) { return fits(host, s, e); }) && fits(host, s, entry) ? start(s, entry) : null;
    if (lease) return { lease: lease };
    return { wait: new Promise(function (res, rej) {
      function gone() { var i = s.q.indexOf(entry); if (i >= 0) s.q.splice(i, 1); rej(aborted()); }
      entry.run = function (l) { if (signal) signal.removeEventListener("abort", gone); res(l); };
      if (signal) signal.addEventListener("abort", gone, { once: true });
      s.q.push(entry);
    }) };
  }
  function aborted() { var e = new Error("aborted"); e.name = "AbortError"; return e; }
  function rankOf(entry) { return entry.rank === STREAMED ? 0 : typeof entry.rank === "function" ? entry.rank() : 0; }
  function fits(host, s, entry) {
    var most = host === "self" ? OWN : SERVICE;
    if (s.n >= most) return false;
    return entry.rank === STREAMED ? s.streams < STREAMS : rankOf(entry) === 0 || s.low < most - 1;
  }
  function start(s, entry) {
    var lease = { stream: entry.rank === STREAMED, low: rankOf(entry) > 0 };
    s.n++; if (lease.stream) s.streams++; if (lease.low) s.low++;
    return lease;
  }
  function release(host, lease) {
    var s = slots[host], best;
    s.n--; if (lease && lease.stream) s.streams--; if (lease && lease.low) s.low--;
    do {
      best = null;
      s.q.forEach(function (e) { if (fits(host, s, e) && (!best || rankOf(e) < rankOf(best))) best = e; });
      if (best) { s.q.splice(s.q.indexOf(best), 1); best.run(start(s, best)); }
    } while (best);
  }
  /** take() as a promise, for a request that waits for its turn before its time limit begins. */
  function acquire(host, signal, rank) { var p = take(host, rank, signal); return p.lease ? Promise.resolve(p.lease) : p.wait; }
  T.places = { acquire: acquire, release: release, slots: slots, max: SERVICE, own: OWN };
  function hostOf(url) { var m = /^https?:\/\/[^/]+/.exec(url); return m ? m[0] : "self"; }
  T.places.hostOf = hostOf;
  /** One request of a card and its text, in turn with the others: {response, text}. */
  T.inTurn = async function (url, opts, rank) {
    var host = hostOf(url), lease = await acquire(host, opts && opts.signal, rank);
    try { var r = await T.request(url, opts); return { response: r, text: await r.text() }; } finally { release(host, lease); }
  };

  var READS = ["text", "json", "blob", "arrayBuffer", "formData", "bytes"];

  /**
   * fetch() with a bounded wait. opts: {method, body, headers, timeout (ms; 0 = the caller bounds it), signal, mode,
   * cache, credentials}. Resolves to the Response; a timeout rejects with name "TimeoutError" (e.timedOut = true),
   * an abort from opts.signal with name "AbortError". Both hold until the body has been read (text(), json(), ... or a
   * reader of r.body), not only until the headers: a source that stalls halfway ends in the same two errors, and the
   * connection is closed. A body nobody reads is closed at the timeout.
   */
  T.request = function (url, opts) {
    if (!STREAM.test(String(url))) return send(url, opts || {});
    var signal = opts && opts.signal, place = take("self", STREAMED, signal), go = function (lease) {
      return send(url, opts || {}, function () { release("self", lease); });
    };
    return place.lease ? go(place.lease) : place.wait.then(go);
  };
  /** ended: called once, when the connection is free again. */
  function send(url, opts, ended) {
    var ms = opts.timeout == null ? DEFAULT_TIMEOUT : +opts.timeout;
    var ctl = new AbortController(), timedOut = false, timer = null, outer = opts.signal;
    function relay() { ctl.abort(); }
    function done() {
      if (ended) { ended(); ended = null; }
      if (timer) clearTimeout(timer);
      if (outer) outer.removeEventListener("abort", relay);
    }
    function fail(e) {
      done();
      if (!timedOut) throw e;
      var t = new Error("No answer after " + Math.round(ms / 1000) + " seconds. The source is slow or not responding.");
      t.name = "TimeoutError"; t.timedOut = true; t.errorKind = "timeout";
      throw t;
    }
    if (outer) { if (outer.aborted) ctl.abort(); else outer.addEventListener("abort", relay); }
    if (ms > 0) timer = setTimeout(function () { timedOut = true; ctl.abort(); }, ms);
    var init = { method: opts.method || "GET", signal: ctl.signal };
    ["body", "headers", "mode", "cache", "credentials", "keepalive"].forEach(function (k) { if (opts[k] != null) init[k] = opts[k]; });
    return fetch(url, init).then(function (r) {
      if (!r || r.body === null) { done(); return r; }           // 204, 304, HEAD, no-cors: there is no body to wait for
      READS.forEach(function (m) {
        if (typeof r[m] !== "function") return;
        var read = r[m];
        r[m] = function () { return Promise.resolve(read.call(r)).then(function (v) { done(); return v; }, fail); };
      });
      if (r.body && typeof r.body.getReader === "function") watchReader(r.body, done, fail);
      return r;
    }, fail);
  }
  /** A reader of the body ends the wait when the stream does: at its end, on an error, or when the caller cancels it. */
  function watchReader(body, done, fail) {
    var get = body.getReader;
    body.getReader = function () {
      var reader = get.apply(body, arguments), read = reader.read, cancel = reader.cancel;
      reader.read = function () {
        return read.apply(reader, arguments).then(function (x) { if (x.done) done(); return x; }, fail);
      };
      reader.cancel = function () { done(); return cancel.apply(reader, arguments); };
      return reader;
    };
  }

  /** The raw text of an error for logs and bug reports only (never shown as is). */
  T.errDetail = function (e) { return String(e && e.message != null ? e.message : e); };

  /** The footer's date: the data's own as_of from the envelope, else when it was fetched. {text, title} */
  T.asOfText = function (env, fetchedAt) {
    var a = env && typeof env.as_of === "string" ? env.as_of.trim() : "";
    var m = /^(\d{4}-\d{2}(?:-\d{2})?)(?:[T ](\d{2}:\d{2}))?/.exec(a);
    if (m && m[2] && /Z$|[+-]\d{2}:?\d{2}$/.test(a)) {
      var instant = Date.parse(a.replace(" ", "T"));
      if (Number.isFinite(instant)) {
        var utc = new Date(instant).toISOString().slice(0, 16).replace("T", " ");
        return { text: "data as of " + utc + " UTC", title: "Fetched " + fetchedAt };
      }
      m = null;
    }
    if (m) return { text: "data as of " + m[1] + (m[2] ? " " + m[2] : ""), title: "Fetched " + fetchedAt };
    var na = env && typeof env.as_of_na === "string" ? env.as_of_na : "";
    return { text: "updated " + fetchedAt, title: na || "When this answer was fetched" };
  };

  /** An Error for a non-2xx answer, carrying the envelope's kind, retry_after, sources and user_message flag. */
  T.httpError = function (status, bodyTxt, message) {
    var j = null;
    try { j = JSON.parse(bodyTxt); } catch (e) { /* not JSON */ }
    var msg = message || (j && j.error && j.error.message) || (j && typeof j.detail === "string" && j.detail) || ("HTTP " + status);
    var err = new Error(String(msg));
    err.status = status;
    if (j && typeof j === "object") {
      err.userMessage = j.user_message === true;
      if (typeof j.waits_for === "string") err.waitsFor = j.waits_for;       // the service this answer needs and did not reach
      if (Array.isArray(j.sources)) err.sources = j.sources;
      if (j.error && typeof j.error.kind === "string") { err.errorKind = j.error.kind; err.retryAfter = +j.error.retry_after || 0; err.retryable = j.error.retryable === true; }
    }
    if (!err.errorKind && status >= 400 && !(j && j.error)) err.rawBackend = true;
    return err;
  };

  /** GET/POST and parse JSON; a non-2xx answer throws T.httpError. An empty body is null. */
  T.requestJSON = function (url, opts) {
    return T.request(url, opts).then(function (r) {
      return r.text().then(function (txt) {
        if (!r.ok) throw T.httpError(r.status, txt);
        if (!txt || !txt.trim()) return null;
        return JSON.parse(txt);
      });
    });
  };

  /** How a failed request reads to the user: by error.kind when the answer had one, else by the message classifier. */
  T.classifyFailure = function (e, ctx) {
    ctx = ctx || {};
    var msg = e && e.message != null ? e.message : String(e);
    if (e && e.timedOut) return T.classifyKind("timeout", msg, ctx, e);
    if (e && e.errorKind) return T.classifyKind(e.errorKind, msg, ctx, e);
    if (/Failed to fetch|NetworkError|Load failed/i.test(String(msg))) return T.classifyKind("unavailable", msg, ctx, e);
    return T.classifyError(msg, e && e.status, ctx);
  };

  /** Plain text for a failed request (toasts, menus): never a URL, a traceback or an exception name. */
  T.userText = function (e, ctx) {
    var c = T.classifyFailure(e, Object.assign({ userMessage: true }, ctx || {}));
    return c.text + (c.hint && c.kind === "err" ? " " + c.hint : "");
  };

  // A successful empty result has no known cause. Only label classified failures.
  T.emptyReason = function (box, reason) {
    var state = { key: "", upstream: "No answer right now", covered: "Not covered" }[reason];
    if (state == null) return;
    box.dataset.empty = reason;
    if (!state) return;                                            // the text itself names the key
    var heading = document.createElement("b");
    heading.textContent = state;
    box.appendChild(heading);
  };
  /** Render a non-2xx answer by error.kind and return the classification for retry and key hints. */
  T.renderError = function (target, e, ctx) {
    var c = T.classifyFailure(e, ctx);
    if (target && target.appendChild) {
      target.textContent = "";
      var box = document.createElement("div");
      box.className = "msg " + (c.kind === "err" ? "err" : "info");
      box.setAttribute("data-error-kind", (e && e.errorKind) || c.cls || "");
      T.emptyReason(box, c.cls);
      var b = document.createElement("b"); b.textContent = c.text; box.appendChild(b);
      if (c.hint) { var h = document.createElement("div"); h.className = "hint"; h.textContent = c.hint; box.appendChild(h); }
      target.appendChild(box);
    }
    return c;
  };
})(window.T);
