/* One request wrapper for the whole page (the only place fetch() is called), the error object every non-2xx answer
   carries ({error: {kind, message, retryable, retry_after}, detail, sources}), and the one error renderer. */
window.T = window.T || {};
(function (T) {
  "use strict";
  var DEFAULT_TIMEOUT = 30000;

  var READS = ["text", "json", "blob", "arrayBuffer", "formData", "bytes"];

  /**
   * fetch() with a bounded wait. opts: {method, body, headers, timeout (ms; 0 = the caller bounds it), signal, mode,
   * cache, credentials}. Resolves to the Response; a timeout rejects with name "TimeoutError" (e.timedOut = true),
   * an abort from opts.signal with name "AbortError". Both hold until the body has been read (text(), json(), ... or a
   * reader of r.body), not only until the headers: a source that stalls halfway ends in the same two errors, and the
   * connection is closed. A body nobody reads is closed at the timeout.
   */
  T.request = function (url, opts) {
    opts = opts || {};
    var ms = opts.timeout == null ? DEFAULT_TIMEOUT : +opts.timeout;
    var ctl = new AbortController(), timedOut = false, timer = null, outer = opts.signal;
    function relay() { ctl.abort(); }
    function done() {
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
  };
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
    var state = { key: "Missing optional API key", upstream: "Upstream failure", covered: "Out-of-coverage instrument" }[reason];
    if (!state) return;
    box.dataset.empty = reason;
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
