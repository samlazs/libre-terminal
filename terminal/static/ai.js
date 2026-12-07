/*
 * Analyst Workspace: side drawer, full workspace canvas, saved workspace blocks and the Settings modal (API keys and
 * AI connection). Loaded on demand by app.js (T.loadAI); never part of the page's cold start.
 *
 * Every piece of text that comes from a model, a tool or the server is placed with createElement / textContent only:
 * no HTML string is ever parsed, no markdown library, no images, frames or embeds. Links are https only and
 * must be on the turn's allowlist or a known public-data host. The workspace never touches the saved layout: nothing
 * here saves the layout, edits a card, changes a selection or writes T.S.state. The one exception is the
 * explicit "Save as Dashboard" button, which hands the exported dashboard to T.saveExportedDashboard.
 */
(function (T) {
  "use strict";
  if (T.ai) return;
  var el = T.el;
  function noop() { /* isolated: no layout edits */ }

  // ---------- safe links ----------
  var SAFE_HOSTS = ["sec.gov", "stlouisfed.org", "federalreserve.gov", "treasury.gov", "treasurydirect.gov", "fiscaldata.treasury.gov",
    "bls.gov", "bea.gov", "eia.gov", "census.gov", "ecb.europa.eu", "europa.eu", "imf.org", "worldbank.org", "oecd.org", "bis.org",
    "finra.org", "cftc.gov", "fdic.gov", "ffiec.gov", "newyorkfed.org", "usda.gov", "congress.gov", "data.gov", "bankofcanada.ca",
    "bankofengland.co.uk", "boj.or.jp", "nasdaq.com", "cboe.com", "nyse.com", "investor.gov", "yahoo.com", "multpl.com"];
  /** The https URL to use for a link, or null. allowed: the turn's allowed_urls (exact match), else the public-data hosts. */
  function safeUrl(url, allowed) {
    var s = String(url == null ? "" : url).trim();
    if (!/^https:\/\/[^\s<>"'`\\]+$/i.test(s)) return null;
    var u;
    try { u = new URL(s); } catch (e) { return null; }
    if (u.protocol !== "https:" || u.username || u.password || !u.hostname) return null;
    if (Array.isArray(allowed) && (allowed.indexOf(s) >= 0 || allowed.indexOf(u.href) >= 0)) return u.href;
    var host = u.hostname.toLowerCase();
    var known = SAFE_HOSTS.some(function (h) { return host === h || host.slice(-(h.length + 1)) === "." + h; });
    return known ? u.href : null;
  }
  function linkNode(label, url, allowed) {
    var href = safeUrl(url, allowed);
    if (!href) return document.createTextNode(String(label || ""));
    var a = document.createElement("a");
    a.href = href; a.target = "_blank"; a.rel = "noopener noreferrer";
    a.textContent = String(label || href);
    return a;
  }

  // ---------- DOM-only markdown ----------
  /** Unverified spans: exact [start, end) ranges where they match the text, else the raw strings to look for. */
  function unverifiedOf(text, verification) {
    var list = verification && Array.isArray(verification.unverified) ? verification.unverified : [];
    var ranges = [], raws = [];
    list.forEach(function (u) {
      if (!u) return;
      var raw = String(u.raw == null ? (u.value == null ? "" : u.value) : u.raw);
      if (typeof u.start === "number" && typeof u.end === "number" && u.end > u.start && text.slice(u.start, u.end) === raw) ranges.push([u.start, u.end]);
      else if (raw.trim()) raws.push(raw.trim());
    });
    raws.sort(function (a, b) { return b.length - a.length; });
    return { ranges: ranges, raws: raws, count: list.length };
  }
  function flag(str) {
    var s = document.createElement("span");
    s.className = "ai-unverified";
    s.title = "Not traced to any tool answer in this turn";
    s.textContent = str;
    return s;
  }
  function emitRaw(parent, str, raws) {
    if (!raws.length || !str) { if (str) parent.appendChild(document.createTextNode(str)); return; }
    var best = -1, hit = "";
    raws.forEach(function (r) { var i = str.indexOf(r); if (i >= 0 && (best < 0 || i < best)) { best = i; hit = r; } });
    if (best < 0) { parent.appendChild(document.createTextNode(str)); return; }
    if (best > 0) parent.appendChild(document.createTextNode(str.slice(0, best)));
    parent.appendChild(flag(hit));
    emitRaw(parent, str.slice(best + hit.length), raws);
  }
  /** Plain text at absolute offset abs of the source, with unverified figures wrapped. */
  function emitText(parent, str, abs, uv) {
    if (!str) return;
    var cuts = [];
    uv.ranges.forEach(function (r) {
      var a = Math.max(r[0], abs), b = Math.min(r[1], abs + str.length);
      if (b > a) cuts.push([a - abs, b - abs]);
    });
    cuts.sort(function (x, y) { return x[0] - y[0]; });
    var pos = 0;
    cuts.forEach(function (c) {
      if (c[0] < pos) return;
      emitRaw(parent, str.slice(pos, c[0]), uv.raws);
      parent.appendChild(flag(str.slice(c[0], c[1])));
      pos = c[1];
    });
    emitRaw(parent, str.slice(pos), uv.raws);
  }
  var INLINE = /(`+)([^`]+?)\1|\*\*([^*]+?)\*\*|__([^_]+?)__|\*([^*\s][^*]*?)\*|(!?)\[([^\]]*)\]\(([^)\s]*)(?:\s+"[^"]*")?\)/g;
  function inline(parent, s, base, uv, allowed) {
    var rx = new RegExp(INLINE.source, "g"), last = 0, m;
    while ((m = rx.exec(s))) {
      emitText(parent, s.slice(last, m.index), base + last, uv);
      var at = base + m.index, node;
      if (m[2] != null) { node = document.createElement("code"); emitText(node, m[2], at + m[1].length, uv); }
      else if (m[3] != null) { node = document.createElement("strong"); inline(node, m[3], at + 2, uv, allowed); }
      else if (m[4] != null) { node = document.createElement("strong"); inline(node, m[4], at + 2, uv, allowed); }
      else if (m[5] != null) { node = document.createElement("em"); inline(node, m[5], at + 1, uv, allowed); }
      else {
        var img = m[6] === "!", label = m[7], off = at + (img ? 2 : 1);
        var href = img ? null : safeUrl(m[8], allowed);
        if (href) {
          node = document.createElement("a");
          node.href = href; node.target = "_blank"; node.rel = "noopener noreferrer";
          inline(node, label || href, off, uv, allowed);
        } else {                                   // images and links off the allowlist: their label as plain text
          node = document.createElement("span");
          node.className = img ? "ai-dropped" : "ai-unlinked";
          if (!href && !img && m[8]) node.title = "Link not shown: not on the source allowlist";
          emitText(node, label, off, uv);
        }
      }
      parent.appendChild(node);
      last = m.index + m[0].length;
    }
    emitText(parent, s.slice(last), base + last, uv);
  }
  /**
   * The model's markdown as DOM nodes: headings, lists, paragraphs, code, bold, italic and allowlisted links; unverified
   * figures highlighted. Returns a <div class="ai-md">.
   */
  function renderMarkdownSafe(text, verification, allowedUrls) {
    text = String(text == null ? "" : text);
    var uv = unverifiedOf(text, verification);
    var root = document.createElement("div");
    root.className = "ai-md";
    var lines = text.split("\n"), offs = [], o = 0;
    lines.forEach(function (l) { offs.push(o); o += l.length + 1; });
    var para = null, list = null, listKind = "", pre = null;
    function close() { para = null; list = null; listKind = ""; }
    for (var i = 0; i < lines.length; i++) {
      var raw = lines[i], line = raw.replace(/\r$/, ""), at = offs[i], m;
      if (pre) {
        if (/^\s*```/.test(line)) { pre = null; continue; }
        pre.firstChild.appendChild(document.createTextNode((pre.firstChild.childNodes.length ? "\n" : "") + line));
        continue;
      }
      if (/^\s*```/.test(line)) { close(); pre = document.createElement("pre"); pre.appendChild(document.createElement("code")); root.appendChild(pre); continue; }
      if (!line.trim()) { close(); continue; }
      if ((m = /^(\s*)(#{1,6})\s+(.*)$/.exec(line))) {
        close();
        var h = document.createElement("h" + Math.min(5, m[2].length + 2));
        inline(h, m[3], at + line.length - m[3].length, uv, allowedUrls);
        root.appendChild(h);
        continue;
      }
      if ((m = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/.exec(line))) {
        var kind = /\d/.test(m[2]) ? "ol" : "ul";
        if (!list || listKind !== kind) { para = null; list = document.createElement(kind); listKind = kind; root.appendChild(list); }
        var li = document.createElement("li");
        inline(li, m[3], at + line.length - m[3].length, uv, allowedUrls);
        list.appendChild(li);
        continue;
      }
      if (/^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(line)) { close(); root.appendChild(document.createElement("hr")); continue; }
      if (list && /^\s{2,}\S/.test(line)) {          // continuation of a list item
        var lastLi = list.lastChild;
        lastLi.appendChild(document.createTextNode(" "));
        var lead = line.length - line.replace(/^\s+/, "").length;
        inline(lastLi, line.slice(lead), at + lead, uv, allowedUrls);
        continue;
      }
      list = null; listKind = "";
      if (!para) { para = document.createElement("p"); root.appendChild(para); }
      else para.appendChild(document.createElement("br"));
      inline(para, line, at, uv, allowedUrls);
    }
    if (uv.count > 0) {
      root.insertBefore(el("div", { class: "ai-verify-note", title: "These numbers were not found in any tool answer of this turn: check them before relying on them" },
        uv.count + " unverified figure" + (uv.count === 1 ? "" : "s") + " flagged — not traced to tool data"), root.firstChild);
    }
    return root;
  }

  // ---------- server calls ----------
  function apiErr(r, j) {
    var msg = (j && j.error && j.error.message) || (j && typeof j.detail === "string" && j.detail) || ("HTTP " + r.status);
    var e = new Error(String(msg)); e.status = r.status; return e;
  }
  function getJSON(url) {
    return T.request(url, { timeout: 30000 }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) { if (!r.ok) throw apiErr(r, j); return j || {}; });
    });
  }
  function postJSON(url, body, ms) {
    return T.request(url, { method: "POST", timeout: ms == null ? 30000 : ms, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (j) { if (!r.ok) throw apiErr(r, j); return j || {}; }); });
  }
  function errText(e) { return String(e && e.message || e || "Something went wrong").slice(0, 300); }

  // ---------- server-sent events ----------
  /** An incremental SSE parser: push(text) as chunks arrive, end() at the close. onEvent(name, dataText). */
  function sseParser(onEvent) {
    var buf = "", name = "", data = [];
    function line(l) {
      if (l === "") {
        if (data.length) onEvent(name || "message", data.join("\n"));
        name = ""; data = [];
        return;
      }
      if (l.charAt(0) === ":") return;                // comments (": ping", ": stream open")
      var i = l.indexOf(":"), field = i < 0 ? l : l.slice(0, i), val = i < 0 ? "" : l.slice(i + 1);
      if (val.charAt(0) === " ") val = val.slice(1);
      if (field === "event") name = val;
      else if (field === "data") data.push(val);
    }
    return {
      push: function (text) {
        buf += text;
        var i;
        while ((i = buf.search(/\r\n|\r|\n/)) >= 0) {
          if (buf.charAt(i) === "\r" && i === buf.length - 1) break;       // a CR at the end may be half of CRLF
          var len = buf.substr(i, 2) === "\r\n" ? 2 : 1;
          line(buf.slice(0, i));
          buf = buf.slice(i + len);
        }
      },
      end: function () { if (buf) { line(buf); buf = ""; } line(""); }
    };
  }

  // ---------- shared state ----------
  var A = {
    status: null, list: [], ws: null, wsId: null,
    chats: {},                 // workspace id -> messages [{role, text, tools, final, error, live}]
    turn: null,                // {id, ctl, wsId, msg}
    ctx: true,                 // include the active screen context
    drawer: null, view: null, panels: []
  };
  function limits() { return (A.status && A.status.limits) || { cards: 8, items: 16 }; }
  function cardsOf(ws) { return ws ? (ws.items || []).filter(function (it) { return it && it.kind === "card"; }).length : 0; }
  function msgsFor(id) {
    var k = id || "_new";
    if (!A.chats[k]) {
      var ws = A.ws && A.ws.id === id ? A.ws : null;
      A.chats[k] = ((ws && ws.chat) || []).filter(function (m) { return m && (m.role === "user" || m.role === "assistant") && m.text; })
        .map(function (m) {
          var v = m.verification || (Array.isArray(m.unverified) && m.unverified.length
            ? { verified: [], unverified: m.unverified.map(function (r) { return { raw: String(r) }; }), checked: m.unverified.length } : null);
          return { role: m.role, text: String(m.text), tools: [], final: m.role === "assistant" ? { text: String(m.text), verification: v, allowed_urls: m.allowed_urls || [], sources: m.sources || [] } : null };
        });
    }
    return A.chats[k];
  }
  function loadStatus() {
    return getJSON("/api/ai/status").then(function (s) { A.status = s; return s; }, function () { return A.status; });
  }
  function loadList() {
    return getJSON("/api/ai/workspaces").then(function (j) { A.list = Array.isArray(j.workspaces) ? j.workspaces : []; return A.list; }, function () { return A.list; });
  }
  function setWorkspace(ws) {
    if (!ws || !ws.id) return;
    var was = A.wsId;
    A.ws = ws; A.wsId = ws.id;
    var hit = A.list.filter(function (w) { return w.id === ws.id; })[0];
    if (hit) { hit.title = ws.title; hit.items = (ws.items || []).length; hit.updated = ws.updated; }
    else A.list.unshift({ id: ws.id, title: ws.title, updated: ws.updated, items: (ws.items || []).length });
    repaintAll(was !== ws.id);
  }
  function selectWorkspace(id) {
    if (!id) { A.ws = null; A.wsId = null; repaintAll(true); return Promise.resolve(null); }
    return getJSON("/api/ai/workspaces/" + encodeURIComponent(id)).then(function (j) { setWorkspace(j.workspace); return j.workspace; },
      function (e) { T.toast("Could not open the workspace: " + errText(e)); return null; });
  }
  function newWorkspace() {
    return postJSON("/api/ai/workspaces", {}).then(function (j) { delete A.chats[j.workspace && j.workspace.id]; setWorkspace(j.workspace); return j.workspace; },
      function (e) { T.toast("Could not create a workspace: " + errText(e)); return null; });
  }
  function wsAction(path, body) {
    if (!A.wsId) return Promise.resolve(null);
    return postJSON("/api/ai/workspaces/" + encodeURIComponent(A.wsId) + "/" + path, body || {}).then(function (j) { if (j.workspace) setWorkspace(j.workspace); return j; },
      function (e) { T.toast(errText(e)); return null; });
  }
  function removeItem(id) { return wsAction("update", { remove: [id] }); }

  function repaintAll(switched) {
    A.panels.forEach(function (p) { p.paint(switched); });
  }
  function paintChats() { A.panels.forEach(function (p) { p.paintChat(); }); }
  function paintLast() { A.panels.forEach(function (p) { p.paintLast(); }); }

  // ---------- one turn ----------
  function contextText() {
    var c = T.getScreenContext ? T.getScreenContext() : null;
    if (!c || !c.dashboard) return "";
    var parts = ["Screen: " + c.dashboard.name + (c.tab ? " › " + c.tab.name : "")];
    var g = Object.keys(c.params || {}).map(function (k) { return k + "=" + c.params[k]; });
    if (g.length) parts.push("Selections: " + g.join(", "));
    if (c.cards && c.cards.length) parts.push("Cards: " + c.cards.slice(0, 20).map(function (x) { return (x.title || x.widgetId) + " [" + x.backend + ":" + x.widgetId + "]"; }).join("; "));
    return "\n\n[Active screen context]\n" + parts.join("\n");
  }
  function send(text) {
    text = String(text || "").trim();
    if (!text || A.turn) return false;
    var wsId = A.wsId, msgs = msgsFor(wsId);
    msgs.push({ role: "user", text: text, tools: [] });
    var msg = { role: "assistant", text: "", tools: [], live: true };
    msgs.push(msg);
    var ctl = new AbortController();
    var turn = A.turn = { id: null, ctl: ctl, wsId: wsId, msg: msg };
    paintChats();
    var body = { message: text + (A.ctx ? contextText() : "") };
    if (wsId) body.workspace_id = wsId;
    function finish() {
      msg.live = false;
      if (A.turn === turn) A.turn = null;
      paintChats();
    }
    function handle(name, raw) {
      var d;
      try { d = JSON.parse(raw); } catch (e) { return; }
      if (!d || typeof d !== "object") return;
      if (name === "turn") {
        turn.id = d.turn_id || null;
        if (d.workspace_id && d.workspace_id !== A.wsId) {
          if (!A.wsId && A.chats._new) { A.chats[d.workspace_id] = A.chats._new; delete A.chats._new; }
          A.wsId = d.workspace_id;
          turn.wsId = d.workspace_id;
          selectWorkspace(d.workspace_id);
        }
      } else if (name === "tool") {
        var key = d.tool_call_id || null, chip = null;
        if (key) chip = msg.tools.filter(function (t) { return t.id === key; })[0];
        if (!chip) chip = msg.tools.filter(function (t) { return !t.id && t.name === d.name && (t.status === "running" || t.status === "pending"); })[0];
        if (!chip) { chip = { id: key, name: String(d.name || "tool"), status: "running" }; msg.tools.push(chip); }
        chip.status = /^(running|done|error|pending)$/.test(d.status) ? d.status : "running";
        if (key) chip.id = key;
        chip.message = d.message ? String(d.message) : "";
        paintLast();
      } else if (name === "workspace") {
        if (d.workspace) setWorkspace(d.workspace);
      } else if (name === "text") {
        msg.text += String(d.delta || "");
        paintLast();
      } else if (name === "final") {
        msg.final = d; msg.text = String(d.text || msg.text);
        if (d.workspace) setWorkspace(d.workspace);
        paintLast();
      } else if (name === "error") {
        msg.error = String(d.message || "The analyst could not answer.");
        paintLast();
      } else if (name === "done") {
        if (d.cancelled) msg.cancelled = true;
      }
    }
    T.request("/api/ai/chat", { method: "POST", timeout: 0, signal: ctl.signal, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .then(function (r) {
        if (!r.ok) return r.json().catch(function () { return {}; }).then(function (j) { throw apiErr(r, j); });
        var p = sseParser(handle);
        if (!r.body || !r.body.getReader) return r.text().then(function (t) { p.push(t); p.end(); });
        var reader = r.body.getReader(), dec = new TextDecoder("utf-8");
        function pump() {
          return reader.read().then(function (x) {
            if (x.done) { p.push(dec.decode()); p.end(); return; }
            p.push(dec.decode(x.value, { stream: true }));
            return pump();
          });
        }
        return pump();
      })
      .catch(function (e) {
        if (e && e.name === "AbortError") msg.cancelled = true;
        else msg.error = errText(e);
      })
      .then(finish);
    return true;
  }
  function cancelTurn() {
    var t = A.turn;
    if (!t) return;
    A.turn = null;
    t.msg.cancelled = true; t.msg.live = false;
    try { t.ctl.abort(); } catch (e) { /* already closed */ }
    if (t.id) postJSON("/api/ai/cancel", { turn_id: t.id }).catch(noop);
    paintChats();
  }

  // ---------- chat panel (drawer and workspace rail share it) ----------
  function sourcePills(list) {
    var box = el("div", { class: "ai-sources" });
    (Array.isArray(list) ? list : []).slice(0, 12).forEach(function (s) {
      if (!s) return;
      var name = typeof s === "string" ? s : String(s.name || s.source || "");
      if (!name) return;
      var pill = el("span", { class: "ai-src-pill", title: typeof s === "object" && s.detail ? String(s.detail) : name });
      pill.appendChild(typeof s === "object" && s.url ? linkNode(name, s.url, [String(s.url)]) : document.createTextNode(name));
      box.appendChild(pill);
    });
    return box.childNodes.length ? box : null;
  }
  function verifyPill(v) {
    if (!v) return null;
    var n = Array.isArray(v.unverified) ? v.unverified.length : 0, ok = Array.isArray(v.verified) ? v.verified.length : 0;
    return n ? el("span", { class: "ai-pill warn", title: "Figures not found in any tool answer of the turn" }, n + " unverified")
      : el("span", { class: "ai-pill ok", title: (v.checked || ok) + " figures checked against tool answers" }, ok || v.checked ? "Figures traced" : "No figures");
  }
  function messageNode(m) {
    var box = el("div", { class: "ai-msg " + (m.role === "user" ? "user" : "bot") });
    if (m.role === "user") { box.appendChild(el("div", { class: "ai-msg-text" }, m.text)); return box; }
    if (m.tools.length) {
      var chips = el("div", { class: "ai-tools" });
      m.tools.forEach(function (t) {
        chips.appendChild(el("span", { class: "ai-tool-chip " + t.status, title: t.message || (t.name + ": " + t.status) },
          [el("i", { class: "dot" }), t.name.replace(/_/g, " ")]));
      });
      box.appendChild(chips);
    }
    if (m.final) {
      box.appendChild(renderMarkdownSafe(m.final.text != null ? m.final.text : m.text, m.final.verification, m.final.allowed_urls));
      var foot = el("div", { class: "ai-msg-foot" }, [verifyPill(m.final.verification)]);
      var src = sourcePills(m.final.sources);
      if (src) foot.appendChild(src);
      if (m.final.links_removed) foot.appendChild(el("span", { class: "muted small" }, m.final.links_removed + " link" + (m.final.links_removed === 1 ? "" : "s") + " removed"));
      if (Array.isArray(m.final.denied) && m.final.denied.length) foot.appendChild(el("span", { class: "muted small" }, m.final.denied.length + " tool call" + (m.final.denied.length === 1 ? "" : "s") + " refused"));
      if (m.final.stopped) foot.appendChild(el("span", { class: "muted small" }, "stopped: " + String(m.final.stopped)));
      box.appendChild(foot);
    } else if (m.text) {
      box.appendChild(el("div", { class: "ai-msg-text live" }, m.text));
    } else if (m.live) {
      box.appendChild(el("div", { class: "ai-msg-text muted" }, "Working…"));
    }
    if (m.error) box.appendChild(el("div", { class: "ai-error" }, m.error));
    if (m.cancelled && !m.final) box.appendChild(el("div", { class: "muted small" }, "Cancelled"));
    return box;
  }
  /** The transcript and the prompt box. Registered in A.panels while mounted. */
  function chatPanel(opts) {
    var log = el("div", { class: "ai-log", "aria-live": "polite" });
    var input = el("textarea", { class: "ai-input", rows: "3", placeholder: "Ask about a company, a market or the data on screen…  (Enter to send, Shift+Enter for a new line)" });
    var sendBtn = el("button", { class: "btn primary", type: "button" }, "Send");
    var cancelBtn = el("button", { class: "btn", type: "button" }, "Cancel");
    var lastNode = null;
    function doSend() { if (send(input.value)) input.value = ""; }
    sendBtn.addEventListener("click", doSend);
    cancelBtn.addEventListener("click", cancelTurn);
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); doSend(); }
    });
    var node = el("div", { class: "ai-chat" + (opts && opts.rail ? " rail" : "") }, [log,
      el("div", { class: "ai-compose" }, [input, el("div", { class: "ai-compose-bar" }, [opts && opts.extra ? opts.extra : null, el("span", { class: "spacer" }), cancelBtn, sendBtn])])]);
    function paintButtons() {
      var busy = !!A.turn;
      sendBtn.disabled = busy; cancelBtn.disabled = !busy;
      cancelBtn.classList.toggle("hidden", !busy);
    }
    var panel = {
      node: node, input: input,
      paintChat: function () {
        log.textContent = "";
        var msgs = msgsFor(A.wsId);
        if (!msgs.length) log.appendChild(el("div", { class: "ai-empty muted" }, "Ask a question. Answers cite the terminal's own data; figures that cannot be traced to a tool answer are flagged."));
        lastNode = null;
        msgs.forEach(function (m) { lastNode = messageNode(m); log.appendChild(lastNode); });
        log.scrollTop = log.scrollHeight;
        paintButtons();
      },
      paintLast: function () {
        var msgs = msgsFor(A.wsId), m = msgs[msgs.length - 1];
        if (!m || !lastNode) return panel.paintChat();
        var n = messageNode(m);
        log.replaceChild(n, lastNode); lastNode = n;
        log.scrollTop = log.scrollHeight;
        paintButtons();
      },
      paint: function () { if (opts && opts.onPaint) opts.onPaint(); panel.paintChat(); },
      destroy: function () { var i = A.panels.indexOf(panel); if (i >= 0) A.panels.splice(i, 1); node.remove(); }
    };
    A.panels.push(panel);
    return panel;
  }
  function wsSelect(onPick) {
    var sel = el("select", { class: "ai-ws-select", title: "Workspace" });
    function paint() {
      sel.textContent = "";
      if (!A.wsId) sel.appendChild(el("option", { value: "" }, "New workspace"));
      A.list.forEach(function (w) { sel.appendChild(el("option", { value: w.id }, (w.title || "Untitled") + " (" + (w.items || 0) + ")")); });
      sel.value = A.wsId || "";
    }
    sel.addEventListener("change", function () { if (A.turn) { sel.value = A.wsId || ""; T.toast("Wait for the answer, or cancel it, before switching workspaces"); return; } (onPick || selectWorkspace)(sel.value); });
    return { node: sel, paint: paint };
  }

  // ---------- drawer ----------
  function btnAI() { return document.getElementById("btn-ai"); }
  function buildDrawer() {
    var sel = wsSelect();
    var preview = el("div", { class: "ai-preview" });
    var ctxBox = el("input", { type: "checkbox" });
    ctxBox.checked = A.ctx;
    ctxBox.addEventListener("change", function () { A.ctx = ctxBox.checked; });
    var ctxLabel = el("label", { class: "ai-ctx", title: "Adds the dashboard, tab, selections and card names on screen to the question (no keys, no saved data)" }, [ctxBox, " Include active screen context"]);
    var panel = chatPanel({ extra: ctxLabel, onPaint: function () { sel.paint(); paintPreview(); } });
    function paintPreview() {
      preview.textContent = "";
      var ws = A.ws, n = ws ? (ws.items || []).length : 0;
      preview.appendChild(el("span", null, ws ? n + " item" + (n === 1 ? "" : "s") + " · " + cardsOf(ws) + " / " + limits().cards + " live cards" : "No workspace yet: the first question starts one."));
      if (ws) preview.appendChild(el("button", { class: "btn jump", type: "button", onclick: function () { openWorkspace(A.wsId); } }, "Open ›"));
    }
    var node = el("aside", { id: "ai-drawer", class: "ai-drawer", role: "dialog", "aria-label": "Analyst" }, [
      el("div", { class: "ai-head" }, [
        el("span", { class: "ai-title" }, "Analyst"), sel.node,
        el("button", { class: "btn jump", type: "button", title: "New workspace", onclick: function () { if (!A.turn) newWorkspace(); } }, "+ New"),
        el("span", { class: "spacer" }),
        el("button", { class: "btn jump", type: "button", title: "Open the full workspace", onclick: function () { openWorkspace(A.wsId); } }, "Open Full Workspace"),
        el("button", { class: "icon-btn", type: "button", title: "Settings: API keys & AI connection", onclick: function () { openSettings("ai"); } }, "⚙"),
        el("button", { class: "icon-btn ai-close", type: "button", title: "Close", onclick: closeDrawer }, "✕")
      ]),
      preview, panel.node
    ]);
    document.body.appendChild(node);
    return { node: node, panel: panel };
  }
  function openDrawer() {
    if (!A.drawer) A.drawer = buildDrawer();
    A.drawer.node.classList.add("open");
    var b = btnAI(); if (b) b.setAttribute("aria-expanded", "true");
    A.drawer.panel.paint();
    Promise.all([loadStatus(), loadList()]).then(function () {
      if (!A.wsId && A.list.length) return selectWorkspace(A.list[0].id);
      if (A.drawer) A.drawer.panel.paint();
    });
    setTimeout(function () { if (A.drawer) A.drawer.panel.input.focus(); }, 0);
  }
  function closeDrawer() {
    if (!A.drawer) return;
    if (A.turn && !A.view) cancelTurn();
    A.drawer.panel.destroy();
    A.drawer.node.remove();
    A.drawer = null;
    var b = btnAI(); if (b) b.setAttribute("aria-expanded", "false");
  }
  function toggleDrawer() { if (A.drawer) closeDrawer(); else openDrawer(); }

  // ---------- block renderers (workspace and saved dashboards) ----------
  function fmtCell(v) {
    if (typeof v === "number" && isFinite(v)) {
      var a = Math.abs(v);
      return v.toLocaleString("en-US", { maximumFractionDigits: a >= 1000 ? 0 : a >= 1 ? 2 : 4 });
    }
    if (v == null) return "";
    if (typeof v === "object") return JSON.stringify(v).slice(0, 200);
    return String(v);
  }
  function plain(s) { return String(s == null ? "" : s).replace(/[<>]/g, "").slice(0, 200); }     // Plotly reads tags in labels
  function dataFoot(it) {
    var foot = el("div", { class: "ai-foot" });
    var src = sourcePills(it.sources);
    foot.appendChild(el("span", { class: "k" }, "Source: "));
    if (src) foot.appendChild(src); else foot.appendChild(el("span", { class: "muted" }, it.source_tool ? String(it.source_tool) : "tool data"));
    if (it.as_of) foot.appendChild(el("span", null, " · as of " + String(it.as_of).slice(0, 25)));
    if (it.currency) foot.appendChild(el("span", null, " · " + String(it.currency).slice(0, 12)));
    return foot;
  }
  function blockHead(label, it, extra, onRemove) {
    return el("div", { class: "ai-block-head" }, [el("span", { class: "ai-block-title", title: label }, label)].concat(extra || [])
      .concat([el("span", { class: "spacer" }), onRemove ? el("button", { class: "icon-btn", type: "button", title: "Remove from the workspace", onclick: function () { onRemove(it); } }, "✕") : null]));
  }
  function renderBrief(it, onRemove) {
    var node = el("div", { class: "ai-block ai-brief" });
    node.appendChild(blockHead("Analyst Brief", it, [verifyPill(it.verification)], onRemove));
    node.appendChild(el("div", { class: "ai-block-body" }, renderMarkdownSafe(it.markdown, it.verification, it.allowed_urls)));
    return { node: node, destroy: noop };
  }
  function renderTable(it, onRemove) {
    var node = el("div", { class: "ai-block ai-table" });
    node.appendChild(blockHead(String(it.title || "Table"), it, null, onRemove));
    var rows = Array.isArray(it.rows) ? it.rows : [];
    var cols = Array.isArray(it.columns) && it.columns.length ? it.columns.map(String) : Object.keys(rows[0] || {});
    var table = document.createElement("table"), thead = document.createElement("thead"), tr = document.createElement("tr");
    cols.forEach(function (c) {
      var th = document.createElement("th"); th.textContent = T.prettyField ? T.prettyField(c) : c; th.title = c;
      if (rows.some(function (r) { return r && typeof r[c] === "number"; })) th.className = "num";
      tr.appendChild(th);
    });
    thead.appendChild(tr); table.appendChild(thead);
    var tb = document.createElement("tbody");
    rows.slice(0, 500).forEach(function (r) {
      var row = document.createElement("tr");
      cols.forEach(function (c) {
        var td = document.createElement("td"), v = r ? r[c] : null;
        td.textContent = fmtCell(v);
        if (typeof v === "number") td.className = "num" + (v < 0 ? " neg" : "");
        row.appendChild(td);
      });
      tb.appendChild(row);
    });
    table.appendChild(tb);
    node.appendChild(el("div", { class: "ai-block-body scroll" }, table));
    node.appendChild(dataFoot(it));
    return { node: node, destroy: noop };
  }
  function renderChart(it, onRemove) {
    var node = el("div", { class: "ai-block ai-chart" });
    node.appendChild(blockHead(String(it.title || "Chart"), it, null, onRemove));
    var plot = el("div", { class: "ai-plot" });
    node.appendChild(el("div", { class: "ai-block-body" }, plot));
    node.appendChild(dataFoot(it));
    var rows = Array.isArray(it.rows) ? it.rows : [], xf = String(it.x_field || ""), ys = Array.isArray(it.y_fields) ? it.y_fields.map(String) : [];
    var bar = it.chart_type === "bar", drawn = false;
    var palette = T.PALETTE || ["#3987e5", "#d95926", "#199e70", "#c98500"];
    function draw() {
      if (drawn || !node.isConnected) return;
      if (!window.Plotly || !rows.length || !ys.length) { plot.textContent = rows.length ? "Chart library not available." : "No data rows."; drawn = true; return; }
      drawn = true;
      var x = rows.map(function (r) { var v = r ? r[xf] : null; return typeof v === "number" ? v : plain(v); });
      var traces = ys.map(function (f, i) {
        return { type: bar ? "bar" : "scatter", mode: bar ? undefined : "lines", name: plain(T.prettyField ? T.prettyField(f) : f), x: x,
          y: rows.map(function (r) { var v = r ? r[f] : null; return typeof v === "number" && isFinite(v) ? v : null; }),
          marker: { color: palette[i % palette.length] }, line: { color: palette[i % palette.length], width: 1.6 }, hoverinfo: "x+y+name" };
      });
      var css = getComputedStyle(document.documentElement);
      function v(n, d) { return (css.getPropertyValue(n) || "").trim() || d; }
      var layout = {
        paper_bgcolor: v("--surface-1", "#1a1a19"), plot_bgcolor: v("--surface-1", "#1a1a19"),
        font: { family: v("--font", "system-ui"), size: 11, color: v("--text-2", "#c3c2b7") },
        margin: { l: 52, r: 12, t: ys.length > 1 ? 24 : 8, b: 32 }, showlegend: ys.length > 1,
        legend: { orientation: "h", x: 0, y: 1.02, yanchor: "bottom", bgcolor: "rgba(0,0,0,0)" },
        hovermode: "x unified", hoverlabel: { bgcolor: v("--surface-2", "#222220"), font: { color: v("--text", "#f0efec") } },
        xaxis: { showgrid: false, linecolor: v("--axis", "#383835"), tickcolor: v("--axis", "#383835"), automargin: true },
        yaxis: { gridcolor: v("--hair", "#2c2c2a"), zerolinecolor: v("--axis", "#383835"), automargin: true },
        barmode: "group"
      };
      try { window.Plotly.newPlot(plot, traces, layout, { responsive: true, displaylogo: false, displayModeBar: false }); }
      catch (e) { plot.textContent = "The chart could not be drawn."; }
    }
    return { node: node, draw: draw, destroy: function () { if (drawn && window.Plotly && plot.data) { try { window.Plotly.purge(plot); } catch (e) { /* gone */ } } } };
  }
  /** A live terminal card inside the workspace: the real widget with a context that never edits the layout. */
  function isolatedCtx(it, def, backend, scroller, onRemove) {
    var view = {}, cols = null, wItem = { uid: "ai-" + it.id, backend: it.backend, widgetId: it.widgetId, params: Object.assign({}, it.params || {}), title: it.title || undefined, groups: [] };
    var ctx = {
      item: wItem, def: def, backend: backend, scroller: scroller,
      groupOf: function () { return null; }, groupsOf: function () { return []; },
      setGroup: noop, broadcast: noop, siblings: function () { return []; }, swapChoice: noop, pickSource: noop,
      backendDown: function (bid) { if (T.backendDown) T.backendDown(bid); },
      setPref: function (item, k, v) { item[k] = v; if (ctx.card && ctx.card.rerender) ctx.card.rerender(); },
      alternatives: function () { return []; },
      overrides: function () { return Object.assign({}, view); },
      setView: function (item, param, value, also) {             // this card only, in memory
        if (value == null) delete view[param]; else view[param] = value;
        Object.keys(also || {}).forEach(function (k) { if (also[k] == null) delete view[k]; else view[k] = also[k]; });
        var c = ctx.card; if (!c) return;
        if (param.charAt(0) === "_" && c.rerender) c.rerender(); else { c.redrawParams(); c.refresh(false); }
      },
      colsel: function () { return cols; }, setCols: function (item, f) { cols = f && f.length ? f : null; },
      member: function () { return null; }, hasFreeOnTab: function () { return false; }, conceptTitle: function () { return null; },
      onChange: noop, onRemove: function () { onRemove(it); }, relayout: noop
    };
    return ctx;
  }
  function renderCard(it, onRemove, scroller) {
    var b = T.S && T.S.byId ? T.S.byId[it.backend] : null, def = b && T.resolveDef ? T.resolveDef(it.backend, it.widgetId) : null;
    var wrap = el("div", { class: "ai-block ai-card" }), card;
    if (!def || !b) card = T.missingWidget({ title: it.title, widgetId: it.widgetId, backend: it.backend }, function () { onRemove(it); }, b);
    else {
      var ctx = isolatedCtx(it, def, b, scroller, onRemove);
      card = T.widget(ctx);
      ctx.card = card;
    }
    wrap.appendChild(card.node);
    return { node: wrap, card: card, check: function () { if (card.check) card.check(); }, destroy: function () { try { card.destroy(); } catch (e) { /* gone */ } } };
  }
  function renderItem(it, onRemove, scroller) {
    if (!it || typeof it !== "object") return null;
    if (it.kind === "brief") return renderBrief(it, onRemove);
    if (it.kind === "table") return renderTable(it, onRemove);
    if (it.kind === "chart") return renderChart(it, onRemove);
    if (it.kind === "card") return renderCard(it, onRemove, scroller);
    return null;
  }
  function place(node, it, i) {
    var w = Math.max(4, Math.min(40, +it.w || 20)), x = Math.max(0, Math.min(40 - w, +it.x || 0)), h = Math.max(4, +it.h || 10);
    node.style.gridColumn = (x + 1) + " / span " + w;
    if (it.y != null && isFinite(+it.y)) node.style.gridRow = (+it.y + 1) + " / span " + h;
    else node.style.gridRow = "auto / span " + h;
    node.dataset.item = String(it.id || i);
  }
  /** Brief, chart and table blocks of a dashboard saved from a workspace. Returns {destroy}. */
  function renderSavedBlocks(container, blocks, wsId) {
    if (!container) return { destroy: noop };
    if (container._aiView) container._aiView.destroy();
    container.textContent = "";
    var parts = [];
    var head = el("div", { class: "ai-saved-head" }, [el("span", { class: "muted small" }, "From an Analyst Workspace · data as captured when saved")]);
    if (wsId) head.appendChild(el("button", { class: "btn jump", type: "button", onclick: function () { openWorkspace(wsId); } }, "Open source workspace"));
    container.appendChild(head);
    var grid = el("div", { class: "ai-grid saved" });
    container.appendChild(grid);
    (Array.isArray(blocks) ? blocks : []).forEach(function (it, i) {
      if (!it || it.kind === "card") return;                  // live cards are the tab's own items
      var r = renderItem(it, null, container);
      if (!r) return;
      place(r.node, it, i);
      grid.appendChild(r.node);
      parts.push(r);
    });
    parts.forEach(function (p) { if (p.draw) p.draw(); });
    var view = { destroy: function () { parts.forEach(function (p) { p.destroy(); }); parts = []; if (container._aiView === view) container._aiView = null; } };
    container._aiView = view;
    return view;
  }

  // ---------- full workspace ----------
  function buildWorkspace() {
    var mounted = [], railOpen = true;
    var sel = wsSelect();
    var title = el("input", { class: "ai-ws-title", type: "text", maxlength: "120", placeholder: "Untitled workspace", "data-own-esc": "" });
    title.addEventListener("change", function () { if (A.wsId && title.value.trim()) wsAction("update", { title: title.value.trim() }); });
    title.addEventListener("keydown", function (e) { if (e.key === "Enter") title.blur(); });
    var count = el("span", { class: "ai-count" });
    var undo = el("button", { class: "btn", type: "button", title: "Undo the last workspace change", onclick: function () { wsAction("undo"); } }, "Undo");
    var redo = el("button", { class: "btn", type: "button", title: "Redo", onclick: function () { wsAction("redo"); } }, "Redo");
    var del = el("button", { class: "btn danger", type: "button", title: "Delete this workspace", onclick: function () {
      if (!A.wsId) return;
      T.confirm("Delete the workspace “" + (A.ws && A.ws.title || "Untitled") + "”? Dashboards already saved from it are kept.", "Delete").then(function (yes) {
        if (!yes) return;
        var id = A.wsId;
        postJSON("/api/ai/workspaces/" + encodeURIComponent(id) + "/delete", {}).then(function () {
          A.list = A.list.filter(function (w) { return w.id !== id; }); delete A.chats[id];
          A.ws = null; A.wsId = null;
          if (A.list.length) selectWorkspace(A.list[0].id); else repaintAll(true);
        }, function (e) { T.toast(errText(e)); });
      });
    } }, "Delete");
    var save = el("button", { class: "btn primary", type: "button", title: "Save the live cards, brief, charts and tables as a dashboard of your own", onclick: function () {
      if (!A.wsId) return;
      save.disabled = true;
      postJSON("/api/ai/workspaces/" + encodeURIComponent(A.wsId) + "/to_dashboard", {}).then(function (res) {
        save.disabled = false;
        if (!res || !res.id || !res.dashboard || String(res.id).indexOf("user:") !== 0) throw new Error("The workspace could not be exported.");
        closeWorkspace();
        if (T.saveExportedDashboard) T.saveExportedDashboard(res.id, res.dashboard);
        T.toast("Saved as the dashboard “" + (res.dashboard.name || res.id) + "”");
      }).catch(function (e) { save.disabled = false; T.toast("Save failed: " + errText(e)); });
    } }, "Save as Dashboard");
    var railBtn = el("button", { class: "btn", type: "button", title: "Show or hide the chat" }, "Chat");
    var grid = el("div", { class: "ai-grid" });
    var canvas = el("div", { class: "ai-ws-canvas" }, grid);
    var empty = el("div", { class: "ai-ws-empty muted hidden" }, "Nothing here yet. Ask a question in the chat: briefs, charts, tables and live terminal cards appear here as the analyst works.");
    canvas.appendChild(empty);
    var panel = chatPanel({ rail: true, onPaint: paintCanvas });
    railBtn.addEventListener("click", function () { railOpen = !railOpen; panel.node.classList.toggle("hidden", !railOpen); railBtn.classList.toggle("on", railOpen); });
    railBtn.classList.add("on");
    var node = el("div", { id: "ai-ws", class: "ai-ws", role: "dialog", "aria-label": "Analyst Workspace" }, [
      el("div", { class: "ai-ws-bar" }, [
        el("b", { class: "ai-title" }, "Analyst Workspace"), sel.node, title, count,
        el("span", { class: "spacer" }), undo, redo, del, save, railBtn,
        el("button", { class: "icon-btn", type: "button", title: "Settings: API keys & AI connection", onclick: function () { openSettings("ai"); } }, "⚙"),
        el("button", { class: "btn", type: "button", title: "Back to the terminal (Esc)", onclick: closeWorkspace }, "Back to Terminal")
      ]),
      el("div", { class: "ai-ws-main" }, [canvas, panel.node])
    ]);
    var lastSig = null;
    function unmount() { mounted.forEach(function (m) { m.destroy(); }); mounted = []; grid.textContent = ""; }
    function paintCanvas() {
      sel.paint();
      var ws = A.ws, items = ws ? ws.items || [] : [];
      if (document.activeElement !== title) title.value = ws ? ws.title || "" : "";
      title.disabled = !ws;
      count.textContent = items.length + " / " + limits().items + " items · " + cardsOf(ws) + " / " + limits().cards + " live cards";
      undo.disabled = !(ws && ws.can_undo); redo.disabled = !(ws && ws.can_redo);
      del.disabled = save.disabled = !ws;
      empty.classList.toggle("hidden", items.length > 0);
      var sig = ws ? ws.id + "|" + (ws.v || "") + "|" + JSON.stringify(items) : "";
      if (sig === lastSig) return;
      lastSig = sig;
      unmount();
      items.forEach(function (it, i) {
        var r = renderItem(it, function (x) { removeItem(x.id); }, canvas);
        if (!r) return;
        place(r.node, it, i);
        grid.appendChild(r.node);
        mounted.push(r);
      });
      mounted.forEach(function (m) { if (m.draw) m.draw(); if (m.check) m.check(); });
    }
    var lazy = T.debounce(function () { mounted.forEach(function (m) { if (m.check) m.check(); }); }, 80);
    canvas.addEventListener("scroll", lazy, { passive: true });
    function key(e) {
      if (e.key === "Escape" && !document.querySelector(".modal-bg") && !(e.target && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName))) { e.preventDefault(); closeWorkspace(); }
    }
    document.addEventListener("keydown", key);
    document.body.appendChild(node);
    return {
      node: node, panel: panel, paint: function () { panel.paint(); },
      mounted: function () { return mounted.slice(); },
      destroy: function () { document.removeEventListener("keydown", key); unmount(); panel.destroy(); node.remove(); }
    };
  }
  function openWorkspace(wsId) {
    if (!A.view) A.view = buildWorkspace();
    A.view.paint();
    var p = Promise.all([loadStatus(), loadList()]);
    return p.then(function () {
      if (wsId && wsId !== A.wsId) return selectWorkspace(wsId);
      if (!A.wsId && A.list.length) return selectWorkspace(A.list[0].id);
      if (A.view) A.view.paint();
    }).then(function () { return A.view; });
  }
  function closeWorkspace() {
    if (!A.view) return;
    if (A.turn && !A.drawer) cancelTurn();
    var v = A.view;
    A.view = null;
    v.destroy();
  }

  // ---------- settings ----------
  var settingsOpen = null;
  function badge(on, last4, offText) {
    return el("span", { class: "key-badge " + (on ? "on" : "off") }, on ? "Configured" + (last4 ? " ••••" + String(last4).slice(-4) : "") : offText || "Not set");
  }
  function keysTab(host, goAI) {
    host.textContent = "";
    host.appendChild(el("div", { class: "muted" }, "Loading keys…"));
    var restarting = false;
    function render(j) {
      host.textContent = "";
      var keys = Array.isArray(j.keys) ? j.keys : [], aik = Array.isArray(j.ai_keys) ? j.ai_keys : [];
      var restart = !!j.restart_needed || keys.some(function (k) { return k && k.needs_restart; });
      if (restart) {
        var rb = el("button", { class: "btn primary", type: "button" }, restarting ? "Restarting…" : "Restart data services now");
        rb.disabled = restarting;
        rb.addEventListener("click", function () {
          if (!T.restartServices) return;
          restarting = true; rb.disabled = true; rb.textContent = "Restarting…";
          Promise.resolve(T.restartServices()).catch(noop).then(function () { restarting = false; load(); });
        });
        host.appendChild(el("div", { class: "ai-banner" }, [el("span", null, "Some key changes take effect after the data services restart."), rb]));
      }
      var note = el("div", { class: "key-note" });
      function row(label, desc, url, on, last4, field, isSecret, kind, current) {
        var input;
        if (kind === "select") {
          input = el("select", { class: "key-input" }, [el("option", { value: "" }, "Default"), el("option", { value: "sandbox" }, "sandbox"), el("option", { value: "live" }, "live")]);
          input.value = current || "";
        } else {
          input = el("input", { class: "key-input", type: isSecret ? "password" : "text", autocomplete: "off", spellcheck: "false", placeholder: on ? "Enter a new value to replace" : "Paste the key" });
          if (!isSecret && current) input.value = String(current);
        }
        var msg = el("span", { class: "key-msg small" });
        function post(val) {
          var body = field.ai ? { ai_updates: {} } : { updates: {} };
          (field.ai ? body.ai_updates : body.updates)[field.name] = val;
          msg.textContent = "Saving…"; msg.className = "key-msg small muted";
          postJSON("/api/keys", body).then(function (res) {
            render(res);
            T.toast(val ? label + " saved" : label + " cleared");
          }, function (e) { msg.textContent = errText(e); msg.className = "key-msg small err"; });
        }
        var link = url ? linkNode("Get a key", url, [String(url)]) : null;
        if (link && link.tagName === "A") link.className = "key-link";
        else link = null;
        return el("div", { class: "key-row" }, [
          el("div", { class: "key-info" }, [el("div", { class: "key-label" }, [el("b", null, label), badge(on, last4, kind === "select" ? (current ? String(current) : "Default") : null)]),
            desc ? el("div", { class: "muted small" }, desc) : null, link]),
          el("div", { class: "key-ctl" }, [input,
            el("button", { class: "btn", type: "button", onclick: function () { var v = String(input.value || "").trim(); if (!v && kind !== "select") { msg.textContent = "Enter a value first"; msg.className = "key-msg small err"; return; } post(v); } }, "Save"),
            el("button", { class: "btn", type: "button", disabled: !on && !current, onclick: function () { post(""); } }, "Clear"), msg])
        ]);
      }
      function group(title, list, make) {
        if (!list.length) return;
        host.appendChild(el("h4", { class: "key-group" }, title));
        list.forEach(function (k) { host.appendChild(make(k)); });
      }
      function dataRow(k) {
        var sel = !k.is_secret && k.env_name === "TRADIER_ACCOUNT_TYPE";
        return row(String(k.label || k.env_name), k.description ? String(k.description) : "", k.signup_url, !!k.configured, k.last4,
          { name: String(k.env_name) }, k.is_secret !== false, sel ? "select" : "text", k.is_secret === false ? k.value : null);
      }
      group("Free Data Keys", keys.filter(function (k) { return k && k.tier === "free"; }), dataRow);
      group("Paid / Other Data Keys", keys.filter(function (k) { return k && k.tier !== "free"; }), dataRow);
      group("AI Provider Keys (sealed locally)", aik.filter(Boolean), function (k) {
        return row(String(k.label || k.provider), "Sealed with Windows DPAPI under your user account; used only in Bring Your Own Key mode.", null, !!k.configured, k.last4,
          { name: String(k.provider), ai: true }, true, "text", null);
      });
      note.appendChild(document.createTextNode("Keys are stored on this computer only. Values are never shown again after saving; the badge shows the last four characters."));
      host.appendChild(note);
      if (goAI) host.appendChild(el("button", { class: "btn jump", type: "button", onclick: goAI }, "AI connection settings ›"));
    }
    function load() {
      getJSON("/api/keys").then(render, function (e) { host.textContent = ""; host.appendChild(el("div", { class: "ai-error" }, "Keys could not be read: " + errText(e))); });
    }
    load();
  }
  var MODES = [
    { id: "acp", label: "Local CLI (ACP / print mode)", tip: "An assistant command-line tool already installed and signed in on this computer." },
    { id: "local", label: "Local Model Server", tip: "A model server on this computer (Ollama or LM Studio). Nothing leaves the machine in private mode." },
    { id: "byok", label: "Bring Your Own Cloud Key (BYOK)", tip: "A cloud model through your own API key. Questions and tool data are sent to that provider." }
  ];
  var LOCAL_LABEL = { ollama: "Ollama", lmstudio: "LM Studio" };
  function aiTab(host, goKeys) {
    host.textContent = "";
    host.appendChild(el("div", { class: "muted" }, "Loading AI connection…"));
    var st = null, cfg = null, probed = false;
    function render() {
      host.textContent = "";
      var modes = el("div", { class: "ai-modes", role: "radiogroup" });
      MODES.forEach(function (m) {
        if (st.modes && st.modes.indexOf(m.id) < 0) return;
        var r = el("input", { type: "radio", name: "ai-mode", value: m.id });
        r.checked = cfg.mode === m.id;
        r.addEventListener("change", function () { cfg.mode = m.id; if (m.id === "local" && !probed) probe(); else render(); });
        modes.appendChild(el("label", { class: "ai-mode" + (cfg.mode === m.id ? " on" : ""), title: m.tip }, [r, el("span", null, [el("b", null, m.label), el("div", { class: "muted small" }, m.tip)])]));
      });
      host.appendChild(modes);
      var sec = el("div", { class: "ai-mode-body" });
      host.appendChild(sec);
      if (cfg.mode === "acp") {
        var clis = Array.isArray(st.clis) ? st.clis : [];
        if (!clis.length) sec.appendChild(el("div", { class: "muted" }, "No command-line assistants are known to this version."));
        clis.forEach(function (c) {
          var r = el("input", { type: "radio", name: "ai-cli", value: c.id });
          r.checked = cfg.cli === c.id;
          r.addEventListener("change", function () { cfg.cli = c.id; });
          sec.appendChild(el("label", { class: "cli-row" }, [r, el("b", null, String(c.label || c.id)),
            el("span", { class: "key-badge " + (c.available ? "on" : "off") }, c.available ? "Installed" : "Not found on PATH"),
            c.command ? el("code", null, String(c.command)) : null, c.note ? el("span", { class: "muted small" }, String(c.note)) : null]));
        });
      } else if (cfg.mode === "local") {
        var prov = el("select", null, (st.local_providers || ["ollama", "lmstudio"]).map(function (p) { return el("option", { value: p }, LOCAL_LABEL[p] || p); }));
        prov.value = cfg.local_provider || "ollama";
        prov.addEventListener("change", function () { cfg.local_provider = prov.value; cfg.local_endpoint = ""; render(); });
        var info = st.local && Array.isArray(st.local.providers) ? st.local.providers.filter(function (p) { return p.id === prov.value; })[0] : null;
        var ep = el("input", { type: "text", spellcheck: "false", placeholder: info && info.endpoint ? String(info.endpoint) : "http://127.0.0.1:11434" });
        ep.value = cfg.local_endpoint || "";
        ep.addEventListener("input", function () { cfg.local_endpoint = ep.value.trim(); });
        var priv = el("input", { type: "checkbox" });
        priv.checked = cfg.private_only !== false;
        priv.addEventListener("change", function () { cfg.private_only = priv.checked; });
        var models = info && Array.isArray(info.models) ? info.models : [];
        var model = el("input", { type: "text", spellcheck: "false", placeholder: "Model name" });
        model.value = cfg.local_model || "";
        model.addEventListener("input", function () { cfg.local_model = model.value.trim(); });
        var pick = models.length ? el("select", null, [el("option", { value: "" }, "Detected models…")].concat(models.map(function (m) { return el("option", { value: String(m) }, String(m)); }))) : null;
        if (pick) pick.addEventListener("change", function () { if (pick.value) { model.value = pick.value; cfg.local_model = pick.value; } });
        sec.appendChild(el("div", { class: "ai-field" }, [el("label", null, "Server"), prov]));
        sec.appendChild(el("div", { class: "ai-field" }, [el("label", null, "Endpoint"), ep]));
        sec.appendChild(el("label", { class: "ai-check" }, [priv, el("span", null, [el("b", null, "Local-Only Private Mode"),
          el("div", { class: "muted small" }, "On: the model must run on this computer (a loopback address), so your questions and the data on screen never leave the machine. Turn off only to use a model server elsewhere on your network.")])]));
        sec.appendChild(el("div", { class: "ai-field" }, [el("label", null, "Model"), model, pick,
          el("button", { class: "btn", type: "button", onclick: probe }, "Detect local models")]));
        if (info) sec.appendChild(el("div", { class: "small " + (info.available ? "muted" : "err") }, info.available ? (LOCAL_LABEL[info.id] || info.id) + " answered: " + models.length + " model" + (models.length === 1 ? "" : "s") + " found"
          : (LOCAL_LABEL[info.id] || info.id) + " did not answer" + (info.error ? ": " + String(info.error).slice(0, 160) : "")));
        if (st.local_note || (st.local && st.local.note)) sec.appendChild(el("div", { class: "muted small" }, String(st.local_note || st.local.note)));
      } else if (cfg.mode === "byok") {
        var plist = Array.isArray(st.byok_providers) ? st.byok_providers : [];
        var bp = el("select", null, plist.map(function (p) { return el("option", { value: p }, String(p)); }));
        bp.value = cfg.byok_provider || plist[0] || "";
        cfg.byok_provider = bp.value;
        bp.addEventListener("change", function () { cfg.byok_provider = bp.value; render(); });
        var bm = el("input", { type: "text", spellcheck: "false", placeholder: "Model id" });
        bm.value = cfg.byok_model || "";
        bm.addEventListener("input", function () { cfg.byok_model = bm.value.trim(); });
        sec.appendChild(el("div", { class: "ai-field" }, [el("label", null, "Provider"), bp]));
        sec.appendChild(el("div", { class: "ai-field" }, [el("label", null, "Model"), bm]));
        if (cfg.byok_provider === "custom") {
          var bu = el("input", { type: "text", spellcheck: "false", placeholder: "https://…/v1" });
          bu.value = cfg.byok_base_url || "";
          bu.addEventListener("input", function () { cfg.byok_base_url = bu.value.trim(); });
          sec.appendChild(el("div", { class: "ai-field" }, [el("label", null, "Base URL"), bu]));
        }
        var k = (Array.isArray(st.keys) ? st.keys : []).filter(function (x) { return x && x.provider === cfg.byok_provider; })[0];
        sec.appendChild(el("div", { class: "ai-field" }, [el("label", null, "Key"), badge(!!(k && k.configured), k && k.last4),
          el("button", { class: "btn jump", type: "button", onclick: goKeys }, k && k.configured ? "Manage key" : "Add key in API Keys")]));
        var accept = el("input", { type: "checkbox" });
        accept.checked = !!cfg.cloud_notice_accepted;
        accept.addEventListener("change", function () { cfg.cloud_notice_accepted = accept.checked; });
        sec.appendChild(el("div", { class: "ai-notice" }, [el("b", null, "Cloud Privacy Notice"), el("div", null, String(st.cloud_notice || "Questions, the data the tools return and the screen context are sent to the cloud provider you pick.")),
          el("label", { class: "ai-check" }, [accept, el("span", null, "I understand and accept")])]));
      }
      var err = el("div", { class: "ai-error hidden" });
      var saveBtn = el("button", { class: "btn primary", type: "button" }, "Save");
      saveBtn.addEventListener("click", function () {
        err.classList.add("hidden");
        if (cfg.mode === "byok" && !cfg.cloud_notice_accepted) { err.textContent = "Accept the cloud privacy notice to use a cloud key."; err.classList.remove("hidden"); return; }
        if (cfg.mode === "byok" && cfg.byok_provider === "custom" && cfg.byok_base_url && !/^https:\/\//i.test(cfg.byok_base_url)) { err.textContent = "The base URL must start with https://"; err.classList.remove("hidden"); return; }
        saveBtn.disabled = true;
        postJSON("/api/ai/config", { config: cfg }).then(function (j) {
          saveBtn.disabled = false;
          if (j.config) { cfg = Object.assign({}, j.config); st.config = j.config; }
          if (A.status) A.status.config = st.config;
          T.toast("AI connection saved");
          render();
        }, function (e) { saveBtn.disabled = false; err.textContent = errText(e); err.classList.remove("hidden"); });
      });
      host.appendChild(err);
      host.appendChild(el("div", { class: "ai-save-row" }, [saveBtn]));
    }
    function probe() {
      probed = true;
      return getJSON("/api/ai/status?probe=1").then(function (s) { st = s; A.status = s; render(); }, function (e) { T.toast("Detection failed: " + errText(e)); render(); });
    }
    getJSON("/api/ai/status").then(function (s) {
      st = s; A.status = s; cfg = Object.assign({}, s.config || {});
      if (cfg.mode === "local") return probe();
      render();
    }, function (e) { host.textContent = ""; host.appendChild(el("div", { class: "ai-error" }, "AI connection status could not be read: " + errText(e))); });
  }
  function openSettings(tab) {
    if (settingsOpen) settingsOpen.close();
    var body = el("div", { class: "ai-settings-body" });
    var tabs = {}, cur = tab === "ai" ? "ai" : "keys";
    function show(id) {
      cur = id;
      Object.keys(tabs).forEach(function (k) { tabs[k].classList.toggle("on", k === id); tabs[k].setAttribute("aria-selected", k === id ? "true" : "false"); });
      if (id === "keys") keysTab(body, function () { show("ai"); }); else aiTab(body, function () { show("keys"); });
    }
    tabs.keys = el("button", { class: "ai-tab", type: "button", role: "tab", onclick: function () { show("keys"); } }, "API Keys");
    tabs.ai = el("button", { class: "ai-tab", type: "button", role: "tab", onclick: function () { show("ai"); } }, "AI Connection");
    var m;
    var box = el("div", { class: "modal ai-settings" }, [
      el("div", { class: "ai-settings-head" }, [el("b", null, "Settings"), el("div", { class: "ai-tabs", role: "tablist" }, [tabs.keys, tabs.ai]), el("span", { class: "spacer" }),
        el("button", { class: "icon-btn", type: "button", title: "Close (Esc)", onclick: function () { m.close(); } }, "✕")]),
      body
    ]);
    m = T.modal(box, function () { if (settingsOpen === m) settingsOpen = null; });
    settingsOpen = m;
    show(cur);
    return m;
  }

  T.ai = {
    openDrawer: openDrawer, closeDrawer: closeDrawer, toggleDrawer: toggleDrawer,
    openWorkspace: openWorkspace, closeWorkspace: closeWorkspace,
    openSettings: openSettings, renderSavedBlocks: renderSavedBlocks, renderMarkdownSafe: renderMarkdownSafe,
    _test: {
      safeUrl: safeUrl, sseParser: sseParser, isolatedCtx: isolatedCtx, renderItem: renderItem,
      state: function () { return A; }, send: send, cancel: cancelTurn,
      view: function () { return A.view; }, reset: function () { cancelTurn(); closeWorkspace(); closeDrawer(); A.ws = null; A.wsId = null; A.list = []; A.chats = {}; A.status = null; }
    }
  };
})(window.T);
