/*
 * Agent Workspace: side drawer, full workspace (desk sidebar, canvas, chat), saved workspace blocks and the Settings modal (API keys and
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

  // ---------- clipboard ----------
  /** Copy text; a button given shows "Copied" for a moment, else a toast confirms. */
  function copyToClipboard(text, btn, what) {
    var s = String(text == null ? "" : text);
    if (!s) return;
    what = what || "Text";
    function done() {
      if (!btn) { if (T.toast) T.toast(what + " copied"); return; }
      if (btn._label == null) btn._label = btn.textContent;
      btn.textContent = "Copied"; btn.classList.add("copied");
      clearTimeout(btn._copyT);
      btn._copyT = setTimeout(function () { btn.textContent = btn._label; btn.classList.remove("copied"); }, 1500);
    }
    function fallback() { if (T.copyText) Promise.resolve(T.copyText(s, what)).then(function (copied) { if (btn && copied !== false) done(); }); else if (T.toast) T.toast("Could not copy " + what.toLowerCase(), true); }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      try { navigator.clipboard.writeText(s).then(done, fallback); } catch (e) { fallback(); }
    } else fallback();
  }

  // ---------- DOM-only markdown ----------
  /** Unverified spans: exact [start, end) ranges where they match the text, else the raw strings to look for. */
  function unverifiedOf(text, verification) {
    var list = verification && Array.isArray(verification.unverified) ? verification.unverified : [];
    var ranges = [], raws = [];
    list.forEach(function (u) {
      if (u == null || u === "") return;
      if (typeof u !== "object") u = { raw: String(u) };               // persisted chat keeps raw strings only
      var raw = String(u.raw == null ? (u.value == null ? "" : u.value) : u.raw);
      if (typeof u.start === "number" && typeof u.end === "number" && u.end > u.start && text.slice(u.start, u.end) === raw) ranges.push([u.start, u.end]);
      else if (raw.trim()) raws.push(raw.trim());
    });
    raws.sort(function (a, b) { return b.length - a.length; });
    return { ranges: ranges, raws: raws, count: list.length, pipe: false };
  }
  /** A text node; inside a table cell an escaped pipe shows as a pipe (offsets are taken before this). */
  function txt(s, uv) { return document.createTextNode(uv && uv.pipe ? s.replace(/\\\|/g, "|") : s); }
  function flag(str, uv) {
    var s = document.createElement("span");
    s.className = "ai-unverified";
    s.title = "Flag from an earlier check. No source row saved.";
    s.appendChild(txt(str, uv));
    return s;
  }
  function emitRaw(parent, str, uv) {
    var raws = uv.raws;
    if (!raws.length || !str) { if (str) parent.appendChild(txt(str, uv)); return; }
    var best = -1, hit = "";
    raws.forEach(function (r) { var i = str.indexOf(r); if (i >= 0 && (best < 0 || i < best)) { best = i; hit = r; } });
    if (best < 0) { parent.appendChild(txt(str, uv)); return; }
    if (best > 0) parent.appendChild(txt(str.slice(0, best), uv));
    parent.appendChild(flag(hit, uv));
    emitRaw(parent, str.slice(best + hit.length), uv);
  }
  /** Plain text at absolute offset abs of the source, with unverified figures wrapped. */
  function emitText(parent, str, abs, uv) {
    if (!str) return;
    var cuts = [];
    uv.ranges.forEach(function (r) {
      var a = Math.max(r[0], abs), b = Math.min(r[1], abs + str.length);
      if (b > a) cuts.push([a - abs, b - abs, r[2]]);
    });
    cuts.sort(function (x, y) { return x[0] - y[0]; });
    var pos = 0;
    cuts.forEach(function (c) {
      if (c[0] < pos) return;
      emitRaw(parent, str.slice(pos, c[0]), uv);
      var part = str.slice(c[0], c[1]);
      parent.appendChild(uv.mark ? uv.mark(c[2], part) : flag(part, uv));
      pos = c[1];
    });
    emitRaw(parent, str.slice(pos), uv);
  }
  function anchor(href) {
    var a = document.createElement("a");
    a.href = href; a.target = "_blank"; a.rel = "noopener noreferrer";
    return a;
  }
  // 1-2 code, 3-4 bold, 5 strikethrough, 6 italic, 7-9 image / link, 10 bare https URL
  var INLINE = /(`+)([^`]+?)\1|\*\*([^*]+?)\*\*|__([^_]+?)__|~~([^~]+?)~~|\*([^*\s][^*]*?)\*|(!?)\[([^\]]*)\]\(([^)\s]*)(?:\s+"[^"]*")?\)|(https:\/\/[^\s<>"'`\\|)\]]+)/g;
  function inline(parent, s, base, uv, allowed, inLink) {
    var rx = new RegExp(INLINE.source, "g"), last = 0, m;
    while ((m = rx.exec(s))) {
      emitText(parent, s.slice(last, m.index), base + last, uv);
      var at = base + m.index, node = null, end = m.index + m[0].length;
      if (m[2] != null) { node = document.createElement("code"); emitText(node, m[2], at + m[1].length, uv); }
      else if (m[3] != null) { node = document.createElement("strong"); inline(node, m[3], at + 2, uv, allowed, inLink); }
      else if (m[4] != null) { node = document.createElement("strong"); inline(node, m[4], at + 2, uv, allowed, inLink); }
      else if (m[5] != null) { node = document.createElement("del"); inline(node, m[5], at + 2, uv, allowed, inLink); }
      else if (m[6] != null) { node = document.createElement("em"); inline(node, m[6], at + 1, uv, allowed, inLink); }
      else if (m[10] != null) {                       // a bare URL: a link only when safeUrl passes, else plain text
        var u = m[10].replace(/[.,;:!?'"*_~]+$/, "");
        var bare = inLink ? null : safeUrl(u, allowed);   // inside a link: plain text, never a nested <a>
        if (bare) { node = anchor(bare); emitText(node, u, at, uv); }
        else emitText(parent, u, at, uv);
        end = m.index + u.length;
        rx.lastIndex = end;
      } else {
        var img = m[7] === "!", label = m[8], off = at + (img ? 2 : 1);
        var href = img ? null : safeUrl(m[9], allowed);
        if (href && inLink) {                      // a link inside a link label: its text only, never a nested <a>
          if (label) inline(parent, label, off, uv, allowed, true);
          else parent.appendChild(document.createTextNode(href));
        } else if (href) {
          node = anchor(href);
          if (label) inline(node, label, off, uv, allowed, true);
          else node.appendChild(document.createTextNode(href));
        } else {                                   // images and links off the allowlist: their label as plain text
          node = document.createElement("span");
          node.className = img ? "ai-dropped" : "ai-unlinked";
          if (!img && m[9]) node.title = "Link not shown: not on the source allowlist";
          emitText(node, label, off, uv);
        }
      }
      if (node && node.tagName === "A" && node.querySelector(".ai-figure")) {
        while (node.firstChild) parent.appendChild(node.firstChild);
        node.textContent = " ↗";
        node.setAttribute("aria-label", "Open source");
      }
      if (node) parent.appendChild(node);
      last = end;
    }
    emitText(parent, s.slice(last), base + last, uv);
  }
  /** The cells of a table row as [{s, at}]: trimmed text and its absolute offset. Escaped pipes and code spans never split. */
  function splitRow(line, at) {
    var cells = [], n = line.length, lead = /^\s*\|/.exec(line), i = lead ? lead[0].length : 0, start = i;
    function push(a, b) {
      var seg = line.slice(a, b), ws = seg.length - seg.replace(/^\s+/, "").length;
      cells.push({ s: seg.trim(), at: at + a + ws });
    }
    while (i < n) {
      var c = line.charAt(i);
      if (c === "\\") { i += 2; continue; }
      if (c === "`") {
        var j = i;
        while (j < n && line.charAt(j) === "`") j++;
        var len = j - i, k = j, found = -1;
        while (k < n) {
          if (line.charAt(k) !== "`") { k++; continue; }
          var e = k;
          while (e < n && line.charAt(e) === "`") e++;
          if (e - k === len) { found = e; break; }
          k = e;
        }
        i = found > 0 ? found : j;
        continue;
      }
      if (c === "|") { push(start, i); start = i + 1; }
      i++;
    }
    if (line.slice(start).trim() || !/\|\s*$/.test(line)) push(start, n);
    return cells;
  }
  function hasPipe(line) { return splitRow(line, 0).length > 1 || /^\s*\|.*\|\s*$/.test(line); }
  /** The column alignments of a separator row ("left" | "center" | "right" | ""), or null when it is not one. */
  function tableAligns(line) {
    if (line.indexOf("|") < 0 || line.indexOf("-") < 0) return null;
    var cells = splitRow(line, 0);
    if (!cells.length || !cells.every(function (c) { return /^:?-+:?$/.test(c.s); })) return null;
    return cells.map(function (c) {
      var l = c.s.charAt(0) === ":", r = c.s.charAt(c.s.length - 1) === ":";
      return l && r ? "center" : r ? "right" : l ? "left" : "";
    });
  }
  var NUM_CELL = /^[(]?[+\-−]?[$€£¥]?\s?[+\-−]?\d[\d,]*(\.\d+)?\s?(%|x|×|bps?|pp|[kmbt]|bn|mn)?[)]?$/i;
  function isEmptyCell(s) { return !s || /^(—|–|-|n\/?a|na|null)$/i.test(s); }
  function isNumCell(s) { return NUM_CELL.test(String(s).replace(/[*_~`]/g, "").trim()); }
  function cellText(node) { return String(node.textContent || "").replace(/[\t\r\n]+/g, " ").trim(); }
  /** A GFM pipe table: offsets kept per cell, numbers right-aligned, a Copy table (TSV) button. */
  function mdTable(head, aligns, body, uv, allowed) {
    var cols = head.length;
    var numCol = head.map(function (h, c) {
      var vals = body.map(function (r) { return r[c] ? r[c].s : ""; }).filter(function (s) { return !isEmptyCell(s); });
      return vals.length > 0 && vals.every(isNumCell);
    });
    function alignOf(c) { return aligns[c] || (numCol[c] ? "right" : ""); }
    uv.pipe = true;
    var table = document.createElement("table"), thead = document.createElement("thead"), htr = document.createElement("tr");
    head.forEach(function (cell, c) {
      var th = document.createElement("th");
      if (alignOf(c)) th.className = "al-" + alignOf(c);
      inline(th, cell.s, cell.at, uv, allowed);
      htr.appendChild(th);
    });
    thead.appendChild(htr); table.appendChild(thead);
    var tb = document.createElement("tbody");
    body.forEach(function (row) {
      var tr = document.createElement("tr");
      for (var c = 0; c < cols; c++) {
        var td = document.createElement("td"), cell = row[c], cls = [];
        if (cell && isNumCell(cell.s) && aligns[c] !== "left" && aligns[c] !== "center") cls.push("num");
        if (alignOf(c)) cls.push("al-" + alignOf(c));
        if (cls.length) td.className = cls.join(" ");
        if (cell) inline(td, cell.s, cell.at, uv, allowed);
        tr.appendChild(td);
      }
      tb.appendChild(tr);
    });
    table.appendChild(tb);
    uv.pipe = false;
    var btn = el("button", { class: "ai-md-copy", type: "button", title: "Copy as tab-separated values (pastes into a spreadsheet)" }, "Copy table");
    btn.addEventListener("click", function () {
      var tsv = [].map.call(table.querySelectorAll("tr"), function (tr) { return [].map.call(tr.children, cellText).join("\t"); }).join("\n");
      copyToClipboard(tsv, btn, "Table");
    });
    return el("div", { class: "ai-md-table-wrap" }, [el("div", { class: "ai-md-table-bar" }, btn), el("div", { class: "ai-md-table-scroll" }, table)]);
  }
  /** A fenced code block: a safe language label, a Copy button and the code as text. */
  function codeBlock(lang, code) {
    var pre = document.createElement("pre"), c = document.createElement("code");
    c.textContent = code;
    if (lang) c.className = "lang-" + lang;
    pre.appendChild(c);
    var btn = el("button", { class: "ai-code-copy", type: "button", title: "Copy code" }, "Copy");
    btn.addEventListener("click", function () { copyToClipboard(code, btn, "Code"); });
    return el("div", { class: "ai-code-block" }, [el("div", { class: "ai-code-head" }, [el("span", { class: "ai-code-lang" }, lang || "code"), btn]), pre]);
  }
  /**
   * The model's markdown as DOM nodes: headings, nested lists, tables, quotes, paragraphs, code blocks, bold, italic,
   * strikethrough and allowlisted links; unverified figures highlighted at their exact offsets. Returns a <div class="ai-md">.
   */
  function renderMarkdownSafe(text, verification, allowedUrls) {
    text = String(text == null ? "" : text);
    var proof = verification && Array.isArray(verification.figures) && T.aiEvidence(text, verification.figures, safeUrl, copyToClipboard);
    var uv = proof || unverifiedOf(text, verification);
    var root = document.createElement("div");
    root.className = "ai-md";
    root.evidence = proof;
    var lines = text.split("\n"), offs = [], o = 0;
    lines.forEach(function (l) { offs.push(o); o += l.length + 1; });
    function lineAt(k) { return lines[k].replace(/\r$/, ""); }
    var para = null, stack = [], blank = false;       // stack: open lists, outermost first [{indent, kind, list, li}]
    function closeList() { stack = []; blank = false; }
    function close() { para = null; closeList(); }
    for (var i = 0; i < lines.length; i++) {
      var line = lineAt(i), at = offs[i], m;
      if ((m = /^\s*(`{3,}|~{3,})\s*([^\s`]*)/.exec(line))) {
        close();
        var fence = new RegExp("^\\s*" + (m[1].charAt(0) === "`" ? "`" : "~") + "{" + m[1].length + ",}\\s*$");
        var lang = String(m[2] || "").toLowerCase(), code = [];
        if (!/^[a-z0-9_+-]{1,20}$/.test(lang)) lang = "";
        for (i++; i < lines.length && !fence.test(lineAt(i)); i++) code.push(lineAt(i));
        root.appendChild(codeBlock(lang, code.join("\n")));
        continue;
      }
      if (!line.trim()) { para = null; if (stack.length) blank = true; continue; }
      if ((m = /^(\s*)(#{1,6})\s+(.*)$/.exec(line))) {
        close();
        var h = document.createElement("h" + Math.min(6, m[2].length + 2));
        inline(h, m[3], at + line.length - m[3].length, uv, allowedUrls);
        root.appendChild(h);
        continue;
      }
      var aligns = i + 1 < lines.length && line.indexOf("|") >= 0 ? tableAligns(lineAt(i + 1)) : null;
      if (aligns && hasPipe(line)) {
        var head = splitRow(line, at);
        if (head.length === aligns.length) {
          close();
          var body = [];
          for (i += 2; i < lines.length && lineAt(i).trim() && lineAt(i).indexOf("|") >= 0; i++) body.push(splitRow(lineAt(i), offs[i]));
          i--;
          root.appendChild(mdTable(head, aligns, body, uv, allowedUrls));
          continue;
        }
      }
      if (/^\s{0,3}>/.test(line)) {
        close();
        var bq = document.createElement("blockquote"), qp = null, q;
        for (; i < lines.length && (q = /^(\s{0,3}>\s?)(.*)$/.exec(lineAt(i))); i++) {
          if (!q[2].trim()) { qp = null; continue; }
          if (!qp) { qp = document.createElement("p"); bq.appendChild(qp); }
          else qp.appendChild(document.createElement("br"));
          inline(qp, q[2], offs[i] + q[1].length, uv, allowedUrls);
        }
        i--;
        root.appendChild(bq);
        continue;
      }
      if ((m = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/.exec(line))) {
        var kind = /\d/.test(m[2]) ? "ol" : "ul", indent = m[1].replace(/\t/g, "    ").length;
        para = null; blank = false;
        while (stack.length > 1 && indent < stack[stack.length - 1].indent) stack.pop();
        var top = stack[stack.length - 1];
        if (top && indent >= top.indent + 2 && top.li) {                   // a sub-list inside the open item
          top = { indent: indent, kind: kind, list: document.createElement(kind), li: null };
          stack[stack.length - 1].li.appendChild(top.list);
          stack.push(top);
        } else if (!top || top.kind !== kind) {                           // a new list, or the other kind at this level
          var parent = top ? top.list.parentNode : root;
          var fresh = { indent: top ? top.indent : indent, kind: kind, list: document.createElement(kind), li: null };
          if (top) { parent.insertBefore(fresh.list, top.list.nextSibling); stack[stack.length - 1] = fresh; }
          else { root.appendChild(fresh.list); stack.push(fresh); }
          top = fresh;
        }
        if (kind === "ol" && !top.list.childNodes.length) { var num = parseInt(m[2], 10); if (num > 1) top.list.start = num; }
        var li = document.createElement("li");
        inline(li, m[3], at + line.length - m[3].length, uv, allowedUrls);
        top.list.appendChild(li);
        top.li = li;
        continue;
      }
      if (/^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(line)) { close(); root.appendChild(document.createElement("hr")); continue; }
      if (stack.length && /^\s{2,}\S/.test(line) && stack[stack.length - 1].li) {     // continuation of a list item
        var lastLi = stack[stack.length - 1].li;
        lastLi.appendChild(blank ? document.createElement("br") : document.createTextNode(" "));
        blank = false;
        var lead = line.length - line.replace(/^\s+/, "").length;
        inline(lastLi, line.slice(lead), at + lead, uv, allowedUrls);
        continue;
      }
      closeList();
      if (!para) { para = document.createElement("p"); root.appendChild(para); }
      else para.appendChild(document.createElement("br"));
      inline(para, line, at, uv, allowedUrls);
    }
    if (uv.count > 0) {
      root.insertBefore(el("div", { class: "ai-verify-note", title: "Old flags are based on text alone" },
        uv.count + " old figure flag" + (uv.count === 1 ? "" : "s") + " · No row evidence saved."), root.firstChild);
    }
    return root;
  }

  // ---------- server calls ----------
  function apiErr(r, j) {
    var msg = (j && j.error && j.error.message) || (j && typeof j.detail === "string" && j.detail) || ("HTTP " + r.status);
    var e = new Error(String(msg)); e.status = r.status; return e;
  }
  /** The JSON of an answer, {} when it is not JSON; a body that timed out or broke off stays a failure. */
  function bodyJSON(r) {
    return r.json().catch(function (e) { if (r.ok && e && e.name !== "SyntaxError") throw e; return {}; });
  }
  function getJSON(url) {
    return T.request(url, { timeout: 30000 }).then(function (r) {
      return bodyJSON(r).then(function (j) { if (!r.ok) throw apiErr(r, j); return j || {}; });
    });
  }
  function postJSON(url, body, ms) {
    return T.request(url, { method: "POST", timeout: ms == null ? 30000 : ms, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) })
      .then(function (r) { return bodyJSON(r).then(function (j) { if (!r.ok) throw apiErr(r, j); return j || {}; }); });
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
  var WIDTH_KEY = "lt-ai-width", MIN_W = 320, MAX_W = 720, DEF_W = 420;
  var SIDEBAR_KEY = "lt-ai-sidebar", SETTLED_KEY = "lt-ai-settled", SETTLED_OPEN_KEY = "lt-ai-settled-open", DEF_MAX_ACTIVE = 4;
  function lsGet(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* memory only */ } }
  var A = {
    status: null, list: [], ws: null, wsId: null,
    wsCache: {},               // workspace id -> full workspace, kept current by fetches, actions and turn events
    chats: {},                 // desk key (workspace id or draft key) -> messages [{role, text, context_label, tools, final, error, live}]
    turns: {},                 // desk key -> {id, ctl, key, wsId, msg, body, started, done}
    queue: [],                 // desk keys waiting for a free turn slot
    unread: {},                // workspace id -> true when a turn finished while another desk was in view
    unsent: {},                // desk key -> what is typed and not sent: closing the drawer or another desk does not lose it
    drafts: {},                // draft key -> true: desks with no server workspace yet
    _draftKey: null,           // the draft in view, when no workspace is
    ctxMode: "none",           // "none" | "screen" | "cards"
    ctxCards: [],              // tagged card uids on ctxDash + ctxTab
    ctxDash: null,
    ctxTab: null,
    picking: false,
    drawer: null, view: null, panels: []
  };
  /** The turn of the desk in view (running or queued), or null. Other desks keep their own turns in A.turns. */
  Object.defineProperty(A, "turn", { enumerable: true, configurable: true, get: function () { return A.turns[activeKey()] || null; } });
  var draftSeq = 0;
  function isDraftKey(k) { return typeof k === "string" && k.indexOf("_draft_") === 0; }
  function activeKey() { return A.wsId || A._draftKey || null; }
  function newDraftKey() { var k = "_draft_" + (++draftSeq); A.drafts[k] = true; return k; }
  function ensureKey() { if (!activeKey()) A._draftKey = newDraftKey(); return activeKey(); }
  function maxActive() { var l = A.status && A.status.limits; return l && +l.max_active > 0 ? +l.max_active : DEF_MAX_ACTIVE; }
  function activeTurnCount() { return Object.keys(A.turns).filter(function (k) { var t = A.turns[k]; return t && t.started && !t.done; }).length; }
  function serverRunning(id) {
    var list = A.status && Array.isArray(A.status.active_turns) ? A.status.active_turns : [];
    return !!id && list.some(function (t) { return t && t.workspace_id === id; });
  }
  /** "running" | "queued" | "unread" | "idle" for a desk's status dot. */
  function deskState(key) {
    var t = A.turns[key];
    if (t && !t.done) return t.started ? "running" : "queued";
    if (serverRunning(key)) return "running";
    if (A.unread[key]) return "unread";
    return "idle";
  }
  function isBusy(key) { var s = deskState(key); return s === "running" || s === "queued"; }
  function loadSettled() {
    try { var v = JSON.parse(lsGet(SETTLED_KEY) || "[]"); return Array.isArray(v) ? v.filter(function (x) { return typeof x === "string"; }) : []; } catch (e) { return []; }
  }
  A.settled = loadSettled();
  function saveSettled() { lsSet(SETTLED_KEY, JSON.stringify(A.settled)); }
  function isSettled(id) { return !!id && A.settled.indexOf(id) >= 0; }
  function setSettled(id, on) {
    if (!id || isDraftKey(id)) return false;
    var i = A.settled.indexOf(id);
    if (on) {
      if (isBusy(id) || i >= 0) return false;
      A.settled.push(id);
      delete A.unread[id];
      saveSettled();
      if (A.wsId === id) { activate(firstOpenDesk()); return true; }
    } else {
      if (i < 0) return false;
      A.settled.splice(i, 1);
      saveSettled();
    }
    repaintAll(false);
    return true;
  }
  function timeOf(v) {
    if (typeof v === "number" && isFinite(v)) return v < 1e12 ? v * 1000 : v;
    var t = Date.parse(String(v || ""));
    return isFinite(t) ? t : 0;
  }
  function ago(v) {
    var t = timeOf(v);
    if (!t || t < 946684800000) return "";                 // before 2000: not a real timestamp
    var s = Math.max(0, (Date.now() - t) / 1000);
    if (s < 60) return "now";
    if (s < 3600) return Math.floor(s / 60) + "m";
    if (s < 86400) return Math.floor(s / 3600) + "h";
    return Math.floor(s / 86400) + "d";
  }
  function deskTitle(key) {
    if (isDraftKey(key) || !key) {
      var dm = key && A.chats[key] && A.chats[key][0];
      if (dm && dm.role === "user" && dm.text) return String(dm.text).trim().slice(0, 60);
      return "New desk";
    }
    var ws = A.wsCache[key] || (A.ws && A.ws.id === key ? A.ws : null);
    var hit = A.list.filter(function (w) { return w.id === key; })[0];
    return String((ws && ws.title) || (hit && hit.title) || "Untitled desk");
  }
  function draftHasContent(k) { return !!(A.chats[k] && A.chats[k].length) || !!A.turns[k] || !!A.unsent[k]; }
  /** Desks for the Open section: drafts in view or with content first, then non-settled workspaces by last update. */
  function openDesks() {
    var cur = activeKey();
    var drafts = Object.keys(A.drafts).filter(function (k) { return k === cur || draftHasContent(k); });
    var ws = A.list.filter(function (w) { return w && w.id && !isSettled(w.id); }).slice()
      .sort(function (a, b) { return timeOf(b.updated) - timeOf(a.updated); }).map(function (w) { return w.id; });
    return drafts.concat(ws);
  }
  function settledDesks() { return A.list.filter(function (w) { return w && w.id && isSettled(w.id); }).map(function (w) { return w.id; }); }
  function providerKeyOf(cfg) {
    if (!cfg) return "";
    if (cfg.mode === "local") return "local:" + (cfg.local_provider || "ollama");
    if (cfg.mode === "byok") return "byok:" + (cfg.byok_provider || "openrouter");
    return "acp:" + (cfg.cli || "claude");
  }
  function isConnected() {
    if (!A.status) return false;
    if (typeof A.status.connected === "boolean") return A.status.connected;
    var cfg = A.status.config || {};
    return Array.isArray(cfg.allowed_providers) && cfg.allowed_providers.indexOf(providerKeyOf(cfg)) >= 0;
  }
  function activeProviderLabel() {
    if (!A.status || !A.status.config) return "AI";
    var cfg = A.status.config;
    if (cfg.mode === "acp") {
      var hit = (A.status.clis || []).filter(function (c) { return c.id === cfg.cli; })[0];
      var lbl = hit ? hit.label : (cfg.cli || "CLI");
      if (cfg.cli_model) lbl += " · " + cfg.cli_model;
      if (cfg.cli_effort) lbl += " (" + cfg.cli_effort + ")";
      return lbl;
    }
    if (cfg.mode === "local") return LOCAL_LABEL[cfg.local_provider] || cfg.local_provider || "Local";
    return cfg.byok_provider || "Cloud";
  }
  function paintLiveDot() {
    var dot = document.getElementById("ai-live");
    if (dot) dot.classList.toggle("hidden", !isConnected());
  }
  function syncWsSwitch(aiActive) {
    var h = document.getElementById("btn-ws-human"), a = document.getElementById("btn-ws-ai");
    if (h) { h.classList.toggle("on", !aiActive); h.setAttribute("aria-selected", !aiActive ? "true" : "false"); }
    if (a) { a.classList.toggle("on", !!aiActive); a.setAttribute("aria-selected", aiActive ? "true" : "false"); }
  }
  function limits() { return (A.status && A.status.limits) || { cards: 12, items: 24 }; }
  function cardsOf(ws) { return ws ? (ws.items || []).filter(function (it) { return it && it.kind === "card"; }).length : 0; }
  /** The messages of a desk. An unloaded workspace gets a fresh [] that is never cached, so its saved chat still loads later. */
  function msgsFor(key) {
    if (!key) return [];
    var k = key;
    if (!A.chats[k]) {
      if (isDraftKey(k)) return (A.chats[k] = []);
      var ws = A.wsCache[k] || (A.ws && A.ws.id === k ? A.ws : null);
      if (!ws) return [];
      A.chats[k] = (ws.chat || []).filter(function (m) { return m && (m.role === "user" || m.role === "assistant") && m.text; })
        .map(function (m) {
          var bot = m.role === "assistant";
          return { role: m.role, text: String(m.text), context_label: m.context_label ? String(m.context_label) : "",
            tools: bot ? traceChips(m.tools) : [],
            final: bot ? { text: String(m.text), stopped: m.stopped || m.outcome === "stopped", denied_count: m.denied_count, verification: savedVerification(m), allowed_urls: Array.isArray(m.allowed_urls) ? m.allowed_urls : [],
              sources: Array.isArray(m.sources) ? m.sources : [] } : null,
            notices: bot && Array.isArray(m.notices) ? m.notices.map(String) : [] };
        });
    }
    return A.chats[k];
  }
  function loadStatus() {
    return getJSON("/api/ai/status").then(function (s) { A.status = s; paintLiveDot(); paintDesks(); return s; }, function () { return A.status; });
  }
  function loadList() {
    return getJSON("/api/ai/workspaces").then(function (j) {
      A.list = Array.isArray(j.workspaces) ? j.workspaces : [];
      var known = {};
      A.list.forEach(function (w) { if (w && w.id) known[w.id] = true; });
      var kept = A.settled.filter(function (id) { return known[id]; });
      if (kept.length !== A.settled.length) { A.settled = kept; saveSettled(); }
      paintDesks();
      return A.list;
    }, function () { return A.list; });
  }
  function listEntry(ws) {
    var hit = A.list.filter(function (w) { return w.id === ws.id; })[0];
    if (hit) { hit.title = ws.title; hit.items = (ws.items || []).length; hit.updated = ws.updated; }
    else A.list.unshift({ id: ws.id, title: ws.title, updated: ws.updated, items: (ws.items || []).length });
  }
  /**
   * A workspace arrived (fetch, action or turn event): refresh the cache and the desk list. The canvas and chat repaint
   * only when it is the desk in view; a background desk is never brought into view. opts.unread marks it unread when
   * not in view; opts.ifNewer skips a fetch result older than the cached copy.
   */
  function upsertWs(ws, opts) {
    if (!ws || !ws.id) return;
    opts = opts || {};
    var cur = A.wsCache[ws.id];
    if (opts.ifNewer && cur && typeof cur.v === "number" && typeof ws.v === "number" && ws.v < cur.v) return;
    A.wsCache[ws.id] = ws;
    listEntry(ws);
    if (ws.id === A.wsId) { A.ws = ws; repaintAll(false); return; }
    if (opts.unread) A.unread[ws.id] = true;
    paintDesks();
  }
  function fetchWs(id) {
    return getJSON("/api/ai/workspaces/" + encodeURIComponent(id)).then(function (j) { upsertWs(j.workspace, { ifNewer: true }); return j.workspace || null; },
      function (e) { if (id === A.wsId) T.toast("Could not open the desk: " + errText(e)); return null; });
  }
  /** Bring a desk into view: a workspace id, a draft key, or nothing for a fresh (or reused empty) draft. */
  function activate(key) {
    if (!key) key = emptyDraft() || newDraftKey();
    var was = activeKey();
    if (isDraftKey(key)) {
      A.drafts[key] = true;
      A.wsId = null; A.ws = null; A._draftKey = key;
      repaintAll(was !== key);
      return Promise.resolve(null);
    }
    A._draftKey = null;
    A.wsId = key;
    delete A.unread[key];
    var cached = A.wsCache[key] || (A.ws && A.ws.id === key ? A.ws : null);
    A.ws = cached || null;
    if (cached) A.wsCache[key] = cached;
    repaintAll(was !== key);
    if (cached) return Promise.resolve(cached);
    return fetchWs(key);
  }
  function selectWorkspace(id) { return activate(id || null); }
  /** An existing draft with nothing sent yet, to reuse for "+ New". */
  function emptyDraft() {
    return Object.keys(A.drafts).filter(function (k) { return !draftHasContent(k); })[0] || null;
  }
  function newDesk() { return activate(emptyDraft() || newDraftKey()); }
  function firstOpenDesk() {
    var ids = A.list.filter(function (w) { return w && w.id && !isSettled(w.id); }).map(function (w) { return w.id; });
    return ids[0] || null;
  }
  /** On open: pick a desk only when none is in view (the first Open desk, else a fresh draft). */
  function autoSelect() {
    if (A.wsId || A._draftKey) return Promise.resolve(null);
    return activate(firstOpenDesk());
  }
  function wsAction(path, body) {
    var id = A.wsId;
    if (!id) return Promise.resolve(null);
    return postJSON("/api/ai/workspaces/" + encodeURIComponent(id) + "/" + path, body || {}).then(function (j) { if (j.workspace) upsertWs(j.workspace); return j; },
      function (e) { T.toast(errText(e)); return null; });
  }
  function removeItem(id) { return wsAction("update", { remove: [id] }); }
  function deleteDesk(key) {
    if (!key || isBusy(key)) return Promise.resolve(false);
    function drop() {
      reviews.delete(key);
      delete A.chats[key]; delete A.wsCache[key]; delete A.unread[key]; delete A.drafts[key]; delete A.unsent[key];
      A.list = A.list.filter(function (w) { return w.id !== key; });
      var si = A.settled.indexOf(key);
      if (si >= 0) { A.settled.splice(si, 1); saveSettled(); }
      if (activeKey() === key) { A.wsId = null; A.ws = null; A._draftKey = null; activate(firstOpenDesk()); }
      else repaintAll(false);
      return true;
    }
    if (isDraftKey(key)) return Promise.resolve(drop());
    return T.confirm("Delete the desk “" + deskTitle(key) + "”? Dashboards already saved from it are kept.", "Delete").then(function (yes) {
      if (!yes) return false;
      return postJSON("/api/ai/workspaces/" + encodeURIComponent(key) + "/delete", {}).then(drop, function (e) { T.toast(errText(e)); return false; });
    });
  }

  function repaintAll(switched) {
    A.panels.forEach(function (p) { p.paint(switched); });
    paintDesks();
  }
  /** The desk lists (workspace sidebar, drawer selector): status dots, Open / Settled, counts. */
  function paintDesks() {
    if (A.view && A.view.paintDesks) A.view.paintDesks();
    if (A.drawer && A.drawer.paintDesks) A.drawer.paintDesks();
  }
  function paintChats() { A.panels.forEach(function (p) { p.paintChat(); }); }
  var lastTimers = {};                                  // desk key -> pending streaming repaint
  function dropLast(key) { if (lastTimers[key]) { clearTimeout(lastTimers[key]); delete lastTimers[key]; } }
  function paintKey(key) { dropLast(key); if (key === activeKey()) paintChats(); }
  /** Repaint a desk's last message; streaming events coalesce into one repaint per ~80 ms, now=true flushes at once. */
  function paintLastKey(key, now) {
    if (lastTimers[key] && !now) return;
    dropLast(key);
    function flush() { delete lastTimers[key]; if (key === activeKey()) A.panels.forEach(function (p) { p.paintLast(); }); }
    if (now) flush();
    else lastTimers[key] = setTimeout(flush, 80);
  }

  // ---------- card-level context tagging ----------
  function clearCardClasses() {
    [].forEach.call(document.querySelectorAll(".w.ai-tagged"), function (n) { n.classList.remove("ai-tagged"); });
    [].forEach.call(document.querySelectorAll(".w-ai-tag.on"), function (b) {
      b.classList.remove("on");
      b.setAttribute("aria-pressed", "false");
      b.title = "Add card to AI chat context";
    });
  }
  function syncCardClasses(info) {
    var open = !!A.drawer && document.body.classList.contains("ai-drawer-open");
    if (!open) { clearCardClasses(); return; }
    info = info || (T.getContextTargets ? T.getContextTargets() : null);
    var cards = (info && Array.isArray(info.cards)) ? info.cards : [];
    var activeUids = {};
    cards.forEach(function (c) {
      var tagged = A.ctxMode === "cards" && A.ctxCards.indexOf(c.uid) >= 0;
      if (tagged) activeUids[c.uid] = true;
      if (!c.node) return;
      c.node.classList.toggle("ai-tagged", tagged);
      var btn = c.node.querySelector(".w-ai-tag");
      if (btn) {
        btn.classList.toggle("on", tagged);
        btn.setAttribute("aria-pressed", tagged ? "true" : "false");
        btn.title = tagged ? "Remove card from AI chat context" : "Add card to AI chat context";
      }
    });
    [].forEach.call(document.querySelectorAll(".w.ai-tagged"), function (n) {
      if (!activeUids[n.dataset.uid]) n.classList.remove("ai-tagged");
    });
  }
  function onPickClick(e) {
    if (!A.picking || !e.target || !e.target.closest) return;
    if (e.target.closest("#ai-drawer, #ai-ws, .modal-bg")) return;
    var cardNode = e.target.closest(".w[data-uid]");
    if (!cardNode) return;
    var uid = cardNode.dataset.uid || "";
    if (!uid || uid.indexOf("ai-") === 0) return;
    e.preventDefault();
    e.stopPropagation();
    toggleCardContext(uid);
  }
  function onPickKey(e) {
    if (A.picking && e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      setPicking(false);
    }
  }
  function setPicking(on) {
    on = !!on && !!A.drawer;
    if (A.picking === on) return;
    A.picking = on;
    document.body.classList.toggle("ai-picking", on);
    if (on) {
      document.addEventListener("click", onPickClick, true);
      document.addEventListener("keydown", onPickKey, true);
    } else {
      document.removeEventListener("click", onPickClick, true);
      document.removeEventListener("keydown", onPickKey, true);
    }
    if (A.drawer && A.drawer.paintCtx) A.drawer.paintCtx();
  }
  function syncCtxTargets() {
    var t = T.getContextTargets ? T.getContextTargets() : null;
    var did = t && t.dashboard ? t.dashboard.id : null;
    var tid = t && t.tab ? t.tab.id : null;
    if (did !== A.ctxDash || tid !== A.ctxTab) {
      A.ctxDash = did;
      A.ctxTab = tid;
      A.ctxCards = [];
      if (A.ctxMode === "cards") A.ctxMode = "none";
      if (A.picking) setPicking(false);
    } else if (t && Array.isArray(t.cards)) {
      var live = {};
      t.cards.forEach(function (c) { if (c && c.uid) live[c.uid] = true; });
      A.ctxCards = A.ctxCards.filter(function (uid) { return !!live[uid]; });
      if (A.ctxMode === "cards" && !A.ctxCards.length) A.ctxMode = "none";
    }
    return t;
  }
  function isCardTagged(uid) {
    return A.ctxMode === "cards" && A.ctxCards.indexOf(uid) >= 0;
  }
  function toggleCardContext(uid) {
    if (!uid) return false;
    var info = syncCtxTargets();
    var i = A.ctxCards.indexOf(uid);
    if (i >= 0) A.ctxCards.splice(i, 1); else A.ctxCards.push(uid);
    A.ctxMode = A.ctxCards.length ? "cards" : "none";
    syncCardClasses(info);
    if (A.drawer && A.drawer.paintCtx) A.drawer.paintCtx();
    return A.ctxCards.indexOf(uid) >= 0;
  }
  function onScreenChange() {
    var info = syncCtxTargets();
    syncCardClasses(info);
    if (A.drawer && A.drawer.paintCtx) A.drawer.paintCtx();
  }
  function cardParamHint(params) {
    if (!params || typeof params !== "object") return "";
    var pref = ["symbol", "ticker", "symbols", "basket", "country", "index", "series", "category", "sector", "period"];
    for (var i = 0; i < pref.length; i++) {
      var v = params[pref[i]];
      if (v != null && v !== "") return Array.isArray(v) ? v.slice(0, 3).join(", ") : String(v).slice(0, 28);
    }
    var ks = Object.keys(params);
    if (!ks.length) return "";
    var fv = params[ks[0]];
    return Array.isArray(fv) ? fv.slice(0, 3).join(", ") : String(fv).slice(0, 28);
  }
  function buildContext() {
    if (A.ctxMode === "none" || !T.getScreenContext) return { obj: null, label: "" };
    syncCtxTargets();
    if (A.ctxMode === "cards") {
      if (!A.ctxCards.length) return { obj: null, label: "" };
      var cc = T.getScreenContext({ mode: "cards", cardIds: A.ctxCards.slice() });
      if (!cc || !Array.isArray(cc.cards) || !cc.cards.length) return { obj: null, label: "" };
      var names = cc.cards.map(function (x) { return x.title || x.widgetId || "Card"; });
      var label = cc.cards.length === 1 ? "Card: " + names[0]
        : cc.cards.length + " cards: " + names.slice(0, 2).join(", ") + (names.length > 2 ? " +" + (names.length - 2) : "");
      return { obj: cc, label: label };
    }
    var sc = T.getScreenContext({ mode: "screen" });
    if (!sc || !sc.dashboard) return { obj: null, label: "" };
    var sl = "Full screen: " + sc.dashboard + (sc.tab ? " › " + sc.tab : "");
    return { obj: sc, label: sl };
  }

  // ---------- tool status & labels ----------
  function normToolStatus(s) {
    var v = String(s || "").toLowerCase();
    if (v === "done" || v === "completed" || v === "ok" || v === "success") return "done";
    if (v === "running" || v === "in_progress" || v === "started") return "running";
    if (v === "pending" || v === "queued") return "pending";
    if (v === "error" || v === "failed" || v === "denied" || v === "cancelled" || v === "canceled") return "error";
    return "running";
  }
  function cleanToolName(name) {
    return String(name || "tool")
      .replace(/^Run\s+/i, "")
      .replace(/^MCP\s+Tool\s+/i, "")
      .replace(/^mcp__libre-terminal__/i, "")
      .replace(/^mcp_libre-terminal_/i, "")
      .replace(/^mcp_libre_terminal_/i, "")
      .replace(/_/g, " ")
      .trim() || "tool";
  }
  function toolMs(v) { return typeof v === "number" && isFinite(v) && v >= 0 ? v : null; }
  /** Tool chips from a trace ([{id, name, detail, ms, error}]): the final event's and the saved chat's. */
  function traceChips(list) {
    return (Array.isArray(list) ? list : []).filter(function (t) { return t && t.name; }).slice(0, 40).map(function (t) {
      return { id: t.id ? String(t.id) : null, ids: t.id ? [String(t.id)] : [], name: cleanToolName(t.name), status: t.error ? "error" : "done",
        detail: t.detail ? String(t.detail).slice(0, 160) : "", ms: toolMs(t.ms), message: t.message ? String(t.message) : "" };
    });
  }
  /** Fold the final trace into the live chips: details, durations and errors land on the chip of the same call. */
  function mergeTrace(m, list) {
    if (!m || !Array.isArray(m.tools)) return;
    var used = [];
    traceChips(list).forEach(function (t) {
      var chip = t.id ? m.tools.filter(function (c) { return c.ids && c.ids.indexOf(t.id) >= 0; })[0] : null;
      if (!chip) chip = m.tools.filter(function (c) { return used.indexOf(c) < 0 && c.ms == null && cleanToolName(c.name) === t.name; })[0];
      if (!chip) { m.tools.push(t); used.push(t); return; }
      used.push(chip);
      if (t.detail) chip.detail = t.detail;
      if (t.ms != null) chip.ms = t.ms;
      if (t.error) chip.status = "error";
      if (t.id) { chip.ids = chip.ids || []; if (chip.ids.indexOf(t.id) < 0) chip.ids.push(t.id); }
    });
  }
  /** A saved assistant message's verification ({checked, verified_n, unverified: [raw, ...]}) in the live shape. */
  function savedVerification(m) {
    if (Array.isArray(m.evidence)) return { figures: m.evidence };
    var v = m.verification && typeof m.verification === "object" ? m.verification : null;
    var list = v && Array.isArray(v.unverified) ? v.unverified : Array.isArray(m.unverified) ? m.unverified : [];
    if (!v && !list.length) return null;
    return { verified: v && Array.isArray(v.verified) ? v.verified : [], verified_n: v && typeof v.verified_n === "number" ? v.verified_n : null,
      checked: (v && +v.checked) || list.length, unverified: list.filter(function (r) { return r != null && r !== ""; })
        .map(function (r) { return typeof r === "object" ? r : { raw: String(r) }; }) };
  }
  function finalizeToolChips(m) {
    if (!m || !Array.isArray(m.tools)) return;
    var hasDenied = m.final && Array.isArray(m.final.denied) && m.final.denied.length > 0;
    var okEnd = !!(m.final && !m.error && !m.cancelled && !hasDenied);
    var target = okEnd ? "done" : "error";
    m.tools.forEach(function (t) {
      if (t.status === "running" || t.status === "pending") t.status = target;
    });
  }

  // ---------- turns: one per desk, several desks at once, a client queue past the server's limit ----------
  // Keep consent in this window only. A fresh server preview is required even when
  // the last choice is reusable. Only already seen history (possibly clipped) can pass.
  var reviews = new Map(), lastScope = null, reviewing = false;
  function knownHistory(history, prior) {
    if (!history.length) return true;
    if (!prior || history.length > prior.length) return false;
    var offset = prior.length - history.length;
    return history.every(function (m, i) {
      var seen = prior[offset + i];
      return m.role === seen.role && (m.content === seen.content ||
        (m.content.endsWith("…") && seen.content.startsWith(m.content.slice(0, -1))));
    });
  }
  function onComputer(dest) {
    if (!dest.provider.startsWith("local:")) return false;
    try { return ["127.0.0.1", "localhost", "[::1]"].includes(new URL(dest.endpoint).hostname); }
    catch (e) { return false; }
  }
  function joinedTarget(dest) {
    var id = dest.provider.split(":")[1];
    var names = { ollama: "Ollama", lmstudio: "LM Studio", openai: "OpenAI", anthropic: "Anthropic",
      openrouter: "OpenRouter", gemini: "Gemini", claude: "Claude", codex: "Codex", custom: "Custom server",
      groq: "Groq", deepseek: "DeepSeek", agy: "Antigravity", opencode: "OpenCode" };
    var name = names[id] || id;
    if (onComputer(dest)) return name + " on this computer";
    var to = { claude: "Anthropic", codex: "OpenAI", gemini: "Google" }[id];
    return to ? name + ", sent to " + to : [name, dest.model].filter(Boolean).join(" · ");
  }
  function cardKey(c) { return JSON.stringify([c.title, c.widgetId, c.view, c.params]); }
  function selected(obj, excluded) {
    return obj && Object.assign({}, obj, { cards: obj.cards.filter(function (c) { return !excluded.has(cardKey(c)); }) });
  }
  function reviewBox(text, ctx, omit, current, preview, accept, dismiss, excluded) {
    var modal, seq = 0, body = el("div", { class: "ai-proof-body" });
    var screen = el("input", { type: "checkbox", class: "ai-share-screen" });
    var history = el("input", { type: "checkbox", class: "ai-share-history" });
    var held = el("input", { type: "checkbox", class: "ai-share-held" });
    var submit = el("button", { type: "button", class: "btn primary" }, text ? "Send question" : "Use choices");
    var details = el("div", { "aria-live": "polite" }), heading = el("div"), choices = el("div", { class: "ai-share-cards" });
    var original = current.screen, cards = original && original.cards || [];
    screen.checked = !!original;
    history.checked = !omit;
    function close() { modal.close(); }
    cards.forEach(function (card) {
      var box = el("input", { type: "checkbox" }), id = cardKey(card);
      box.checked = !excluded.has(id);
      box.onchange = function () { if (box.checked) excluded.delete(id); else excluded.add(id); refresh(); };
      var label = card.title || (card.view || card.widgetId).replace(/_/g, " ");
      var params = card.params || {};
      choices.appendChild(el("label", null, [box, [label, params.symbol || params.ticker].filter(Boolean).join(" · ")]));
    });
    function fold(label, value) {
      return el("details", null, [el("summary", null, label), el("div", { class: "ai-share-text" }, value)]);
    }
    function fill(j) {
      current = j;
      heading.replaceChildren(el("b", null, joinedTarget(j.destination)),
        el("p", null, "This AI receives your question and the selections below. It can also request data from the terminal."));
      if (text) heading.appendChild(el("div", { class: "ai-share-text" }, text));
      details.replaceChildren();
      if (history.checked) {
        var past = el("details", null, el("summary", null, "Earlier messages (" + j.history.length + ")"));
        j.history.forEach(function (m) {
          past.appendChild(el("div", { class: "ai-share-text" }, [el("b", null, m.role === "user" ? "You" : "AI"), "\n" + m.content]));
        });
        details.appendChild(past);
      }
      if (j.evidence) details.appendChild(fold("Exact screen details", j.evidence));
      details.appendChild(fold("Desk ID and layout", j.desk));
      details.appendChild(fold("Connection details", [j.destination.model, j.destination.endpoint || j.destination.provider].filter(Boolean).join("\n")));
      submit.disabled = false;
    }
    function refresh() {
      var token = ++seq;
      choices.hidden = !screen.checked;
      held.disabled = !history.checked;
      if (!history.checked) held.checked = false;
      submit.disabled = true; // lt-allow: the previous preview no longer describes the selected fields
      details.textContent = "Updating preview…";
      preview(screen.checked ? selected(original, excluded) : null, !history.checked, held.checked).then(function (j) {
        if (token === seq) fill(j);
      }, function (e) {
        if (token === seq) details.textContent = errText(e) + " Close and review again.";
      });
    }
    screen.onchange = history.onchange = held.onchange = refresh;
    var location = original && [original.dashboard, original.tab].filter(Boolean).join(" › ");
    body.append(heading, el("div", { class: "ai-share-options" }, [
      original ? el("label", null, [screen, [location || "Screen", cards.length + (cards.length === 1 ? " card" : " cards")].join(" · ")]) : null
    ]), choices, el("div", { class: "ai-share-options" }, [
      el("label", null, [history, " Earlier messages and tables"]),
      current.held ? el("label", null, [held, " Include messages from older chats or other connections"]) : null
    ]), details);
    var box = el("div", { class: "modal ai-share" }, [
      T.modalTitle("Review sharing", close), body, el("div", { class: "modal-acts" }, [
        el("button", { type: "button", class: "btn", onclick: close }, "Back"), submit])
    ]);
    submit.onclick = function () {
      close();
      accept(current, screen.checked, !history.checked, held.checked);
    };
    fill(current);
    modal = T.modal(box, dismiss, "Review sharing");
    if (excluded.size) refresh();
  }
  function send(text, withCtx, keyArg, force, onSent, stillCurrent) {
    text = String(text || "").trim();
    if ((!text && !force) || reviewing) return;
    var key = keyArg || ensureKey();
    if (A.turns[key]) return;
    if (A.status && !isConnected()) {
      T.toast("Allow an AI provider in Settings → AI Connection first");
      openSettings("ai");
      return;
    }
    function context() { return withCtx !== false ? buildContext() : { obj: null, label: "" }; }
    var ctx = context(), snapshot = JSON.stringify(ctx.obj), prior = reviews.get(key), omit = !!(prior && prior.omit);
    var excluded = new Set(prior && prior.excluded);
    function preview(obj, skip, held) {
      return postJSON("/api/ai/context-preview", { workspace_id: isDraftKey(key) ? null : key,
        context: obj, omit_history: skip, include_held: !!held }).then(function (j) {
        if (!j.preview_id || !j.destination || !j.destination.provider || !Array.isArray(j.history)) throw new Error("Sharing preview unavailable.");
        return j;
      });
    }
    function scope(j) {
      // Switching symbol on an already reviewed card keeps the same sharing choice.
      return JSON.stringify([j.destination, j.screen], function (k, v) {
        return (k === "symbol" || k === "ticker") && typeof v === "string" && /^[A-Z0-9.^=-]{1,16}$/.test(v) ? "<symbol>" : v;
      });
    }
    function valid() {
      return key === activeKey() && !A.turns[key] && (!stillCurrent || stillCurrent()) && JSON.stringify(context().obj) === snapshot;
    }
    function accept(j, include, skip, held) {
      reviewing = false;
      if (!valid()) { T.toast("Selection changed. Review sharing again.", true); return; }
      if (ctx.obj && !include) {
        A.ctxMode = "none"; A.ctxCards = []; syncCardClasses();
        if (A.drawer) A.drawer.paintCtx();
      }
      lastScope = scope(j);
      var review = { scope: lastScope, history: j.history, omit: skip, held: !!held, excluded: Array.from(excluded) };
      reviews.set(key, review);
      if (!text) { paintChats(); return; }
      if (onSent) onSent();
      var label = excluded.size && j.screen ? j.screen.cards.length + " selected cards" : ctx.label;
      enqueue(key, text, { obj: j.screen, label: j.screen ? label : "" }, j.preview_id, review);
    }
    reviewing = true;
    preview(ctx.obj, omit).then(async function (full) {
      var j = !force && excluded.size ? await preview(selected(full.screen, excluded), omit) : full;
      if (!valid()) { reviewing = false; T.toast("Selection changed. Review sharing again.", true); return; }
      if (!force && (onComputer(j.destination) || (scope(j) === lastScope &&
          knownHistory(j.history, prior && prior.scope === lastScope && prior.history)))) {
        accept(j, !!ctx.obj, omit);
      } else reviewBox(text, ctx, omit, full, preview, accept, function () { reviewing = false; }, excluded);
    }).catch(function (e) { reviewing = false; T.toast(errText(e) + " Review sharing and try again.", true); });
  }
  function enqueue(key, text, ctx, previewId, review) {
    if (isSettled(key)) { A.settled.splice(A.settled.indexOf(key), 1); saveSettled(); }
    if (isDraftKey(key)) A.drafts[key] = true;
    var msgs = msgsFor(key);
    if (!A.chats[key]) A.chats[key] = msgs;                 // an unloaded workspace: cache now that a message is added
    msgs.push({ role: "user", text: text, context_label: ctx.label || "", tools: [] });
    var msg = { role: "assistant", text: "", tools: [], live: true };
    msgs.push(msg);
    var body = { message: text, preview_id: previewId, omit_history: review.omit, include_held: review.held };
    if (!isDraftKey(key)) body.workspace_id = key;
    if (ctx.obj) body.context = ctx.obj;
    var entry = { id: null, ctl: null, key: key, review: review, wsId: isDraftKey(key) ? null : key, msg: msg, body: body, started: false, done: false };
    A.turns[key] = entry;
    delete A.unread[key];
    if (activeTurnCount() >= maxActive()) { msg.queued = true; A.queue.push(key); }
    else startTurn(entry);
    stickSeq++;
    paintKey(key);
    paintDesks();
    return true;
  }
  /** Start the next queued turns while slots are free. */
  function pumpQueue() {
    while (A.queue.length && activeTurnCount() < maxActive()) {
      var k = A.queue.shift(), t = A.turns[k];
      if (t && !t.started && !t.done) { t.msg.queued = false; startTurn(t); paintKey(t.key); }
    }
    paintDesks();
  }
  /** Move a draft's chat and turn to the workspace the server created for it; the view follows only if it is on the draft. */
  function promote(entry, wsId) {
    var old = entry.key;
    if (!wsId || old === wsId) return;
    if (A.chats[old]) {
      var prior = A.chats[wsId];
      A.chats[wsId] = prior && prior !== A.chats[old] ? prior.concat(A.chats[old]) : A.chats[old];
      delete A.chats[old];
    }
    if (A.turns[old] === entry) delete A.turns[old];
    A.turns[wsId] = entry;
    entry.key = wsId; entry.wsId = wsId;
    reviews.delete(old); reviews.set(wsId, entry.review);
    delete A.drafts[old];
    if (A.unsent[old]) { A.unsent[wsId] = A.unsent[old]; delete A.unsent[old]; }
    var qi = A.queue.indexOf(old);
    if (qi >= 0) A.queue[qi] = wsId;
    if (!A.list.some(function (w) { return w.id === wsId; })) A.list.unshift({ id: wsId, title: "", updated: new Date().toISOString(), items: 0 });
    if (A._draftKey === old) {
      A._draftKey = null; A.wsId = wsId; A.ws = A.wsCache[wsId] || null;
      repaintAll(false);
    } else paintDesks();
    if (!A.wsCache[wsId]) fetchWs(wsId);
  }
  function startTurn(entry) {
    var msg = entry.msg, ctl = new AbortController();
    entry.ctl = ctl; entry.started = true;
    function finish() {
      if (entry.done) return;
      entry.done = true;
      msg.live = false; msg.queued = false;
      finalizeToolChips(msg);
      if (A.turns[entry.key] === entry) delete A.turns[entry.key];
      if (!entry.cancelled && entry.id && !isDraftKey(entry.key) && entry.key !== activeKey()) A.unread[entry.key] = true;
      paintKey(entry.key);
      pumpQueue();
    }
    function handle(name, raw) {
      var d;
      try { d = JSON.parse(raw); } catch (e) { return; }
      if (!d || typeof d !== "object") return;
      if (name === "turn") {
        entry.id = d.turn_id || null;
        if (d.workspace_id && d.workspace_id !== entry.key) promote(entry, String(d.workspace_id));
        else paintDesks();
      } else if (name === "tool") {
        var tk = d.tool_call_id || null, label = cleanToolName(d.name), status = normToolStatus(d.status), chip = null;
        if (tk) chip = msg.tools.filter(function (t) { return t.ids && t.ids.indexOf(tk) >= 0; })[0];
        if (!chip) chip = msg.tools.filter(function (t) { return cleanToolName(t.name) === label && (t.status === "running" || t.status === "pending"); })[0];
        if (!chip) { chip = { id: tk, ids: tk ? [tk] : [], name: label, status: status, detail: "", ms: null }; msg.tools.push(chip); }
        else {
          chip.name = label;
          if (!(chip.status === "error" && status === "done")) chip.status = status;
          if (tk) {
            chip.ids = chip.ids || [];
            if (chip.ids.indexOf(tk) < 0) chip.ids.push(tk);
            chip.id = tk;
          }
        }
        chip.message = d.message ? String(d.message) : (chip.message || "");
        if (d.detail) chip.detail = String(d.detail).slice(0, 160);
        if (toolMs(d.ms) != null) chip.ms = toolMs(d.ms);
        paintLastKey(entry.key);
      } else if (name === "workspace") {
        if (d.workspace) upsertWs(d.workspace, { unread: true });
      } else if (name === "text") {
        msg.text += String(d.delta || "");
        paintLastKey(entry.key);
      } else if (name === "notice") {
        if (d.message) (msg.notices = msg.notices || []).push(String(d.message));
        paintLastKey(entry.key);
      } else if (name === "final") {
        msg.final = d; msg.text = String(d.text || msg.text);
        if (!d.stopped && msg.text && !entry.review.omit) {
          entry.review.history.push({ role: "user", content: entry.body.message }, { role: "assistant", content: msg.text });
        }
        mergeTrace(msg, d.tools);
        finalizeToolChips(msg);
        if (d.workspace) upsertWs(d.workspace, { unread: true });
        paintLastKey(entry.key, true);
      } else if (name === "error") {
        msg.error = String(d.message || "The agent could not answer.");
        finalizeToolChips(msg);
        paintLastKey(entry.key, true);
      } else if (name === "done") {
        if (d.cancelled) msg.cancelled = true;
        finalizeToolChips(msg);
      }
    }
    T.request("/api/ai/chat", { method: "POST", timeout: 0, signal: ctl.signal, headers: { "Content-Type": "application/json" }, body: JSON.stringify(entry.body) })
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
        else msg.error = errText(e);                       // before "turn" (403, 429, network) a draft stays a draft
      })
      .then(finish);
  }
  /** Cancel a desk's turn (the desk in view by default), running or queued. */
  function cancelTurn(key) {
    key = key || activeKey();
    var t = key ? A.turns[key] : null;
    if (!t) return;
    delete A.turns[key];
    var qi = A.queue.indexOf(key);
    if (qi >= 0) A.queue.splice(qi, 1);
    t.cancelled = true; t.done = true;
    t.msg.cancelled = true; t.msg.live = false; t.msg.queued = false;
    finalizeToolChips(t.msg);
    if (t.ctl) { try { t.ctl.abort(); } catch (e) { /* already closed */ } }
    if (t.id) postJSON("/api/ai/cancel", { turn_id: t.id }).catch(noop);
    paintKey(key);
    pumpQueue();
  }
  function cancelAll() { Object.keys(A.turns).forEach(function (k) { cancelTurn(k); }); A.queue = []; }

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
    if (!v) return el("span", { class: "muted small" }, "No figure evidence saved.");
    var n = Array.isArray(v.unverified) ? v.unverified.length : 0;
    var ok = typeof v.verified_n === "number" ? v.verified_n : Array.isArray(v.verified) ? v.verified.length : 0, checked = +v.checked || 0;
    return el("span", { class: "ai-pill" + (n ? " warn" : ""), title: "Old check recorded " + ok + " of " + checked + " figures" },
      "No figure evidence saved." + (n ? " Old flags: " + n : ""));
  }
  var STARTER_PROMPTS = [
    "Summarize today's markets & yields",
    "AAPL financial & valuation tearsheet",
    "Compare NVDA against peers",
    "Build a rates & policy workspace"
  ];
  var DESK_PROMPTS = STARTER_PROMPTS.concat([
    "Run a DCF on MSFT with sourced inputs",
    "Credit spreads & high-yield stress check"
  ]);
  function starterPanel(subtitle, withCtx, landing) {
    var box = el("div", { class: "ai-starter" + (landing ? " landing" : "") }, [
      el("div", { class: "ai-starter-title" }, landing ? "What should this desk research?" : "Agent Workspace"),
      el("div", { class: "ai-starter-sub muted" }, subtitle)
    ]);
    var prompts = landing ? DESK_PROMPTS : STARTER_PROMPTS;
    var list = el("div", { class: "ai-starter-list" });
    prompts.forEach(function (prompt) {
      list.appendChild(el("button", { class: "ai-starter-btn", type: "button", onclick: function () { send(prompt, withCtx); } }, prompt));
    });
    box.appendChild(list);
    return box;
  }
  function fmtMs(ms) { return ms == null ? "" : ms < 1000 ? Math.round(ms) + " ms" : (ms / 1000).toFixed(ms < 10000 ? 1 : 0) + "s"; }
  function toolLine(t) { var nm = cleanToolName(t.name); return t.detail ? nm + " · " + t.detail : nm; }
  /** While a turn runs: a pulsing dot and what the agent is doing right now. */
  function liveStatus(m) {
    var active = m.tools.filter(function (t) { return t.status === "running" || t.status === "pending"; }).pop();
    var label = active ? toolLine(active) : m.text ? "Writing…" : m.tools.length ? "Reading tool answers…" : "Working…";
    return el("div", { class: "ai-live-status" }, [el("i", { class: "ai-stream-dot" }), el("span", { class: "ai-live-label" }, label)]);
  }
  function toolChips(m) {
    var chips = el("div", { class: "ai-tools" });
    m.tools.forEach(function (t) {
      chips.appendChild(el("span", { class: "ai-tool-chip " + t.status, title: t.message || (toolLine(t) + ": " + t.status) }, [el("i", { class: "dot" }), cleanToolName(t.name)]));
    });
    return chips;
  }
  /** After a turn: "4 tools · 1.8s ▾", expanding to each call's status, name, detail, duration and error. */
  function toolTrace(m) {
    var total = 0, timed = false, errs = 0;
    m.tools.forEach(function (t) { if (t.ms != null) { total += t.ms; timed = true; } if (t.status === "error") errs++; });
    var label = m.tools.length + " tool" + (m.tools.length === 1 ? "" : "s") + (timed ? " · " + fmtMs(total) : "") + (errs ? " · " + errs + " failed" : "");
    var body = el("div", { class: "ai-trace-body" + (m._traceOpen ? "" : " hidden") });
    m.tools.forEach(function (t) {
      var row = el("div", { class: "ai-trace-row ai-tool-chip " + t.status, title: toolLine(t) + ": " + t.status }, [
        el("i", { class: "dot" }), el("span", { class: "ai-trace-name" }, cleanToolName(t.name)),
        t.detail ? el("span", { class: "ai-trace-detail" }, t.detail) : null,
        el("span", { class: "ai-trace-ms" }, fmtMs(t.ms))]);
      if (t.status === "error" && t.message) row.appendChild(el("div", { class: "ai-trace-err" }, t.message));
      body.appendChild(row);
    });
    var caret = el("span", { class: "ai-trace-caret" }, T.icon("down"));
    var btn = el("button", { class: "ai-trace-toggle", type: "button", title: "Show the tool calls behind this answer", "aria-expanded": m._traceOpen ? "true" : "false" },
      [el("span", { class: "ai-trace-sum" }, label), caret]);
    btn.addEventListener("click", function () {
      m._traceOpen = !m._traceOpen;
      body.classList.toggle("hidden", !m._traceOpen);
      btn.setAttribute("aria-expanded", m._traceOpen ? "true" : "false");
    });
    return el("div", { class: "ai-trace" + (errs ? " has-err" : "") }, [btn, body]);
  }
  function messageNode(m, hooks) {
    var box = el("div", { class: "ai-msg " + (m.role === "user" ? "user" : "bot") });
    if (m.role === "user") {
      if (m.context_label) {
        box.appendChild(el("div", { class: "ai-msg-ctx" }, el("span", { class: "ai-msg-ctx-pill", title: m.context_label }, m.context_label)));
      }
      box.appendChild(el("div", { class: "ai-msg-text" }, m.text));
      return box;
    }
    var tools = Array.isArray(m.tools) ? m.tools : (m.tools = []);
    var running = !!(m.live && !m.queued && !m.final), copyText = "", foot = null;
    if (running) {
      box.classList.add("live");
      box.appendChild(liveStatus(m));
      if (tools.length) box.appendChild(toolChips(m));
    } else if (tools.length) box.appendChild(toolTrace(m));
    var notices = new Set((m.notices || []).concat(m.final && m.final.notices || []));
    var denied = m.final && (m.final.denied_count || (m.final.denied || []).length);
    if (denied) notices.add(denied + " tool call" + (denied === 1 ? " was" : "s were") + " refused. Ask about the data already shown.");
    if (m.final && m.final.stopped) notices.add(m.final.stopped === "refusal" ? "The AI refused this request. Try rephrasing it."
      : "The answer stopped early. Ask a narrower question.");
    notices.forEach(function (t) {
      if (/shortened/i.test(t)) t += " Repeat any essential details in your next question.";
      box.appendChild(el("div", { class: "ai-model-note", role: "status" }, t));
    });
    if (m.final) {
      var answerText = m.final.text != null ? m.final.text : m.text;
      copyText = String(answerText || "");
      var answer = renderMarkdownSafe(answerText, m.final.verification, m.final.allowed_urls);
      box.appendChild(answer);
      foot = el("div", { class: "ai-msg-foot" }, [answer.evidence ? answer.evidence.summary : verifyPill(m.final.verification)]);
      var src = sourcePills(m.final.sources);
      if (src) foot.appendChild(src);
      if (m.final.links_removed) foot.appendChild(el("span", { class: "muted small" }, m.final.links_removed + " link" + (m.final.links_removed === 1 ? "" : "s") + " removed"));
      box.appendChild(foot);
    } else if (m.text) {
      copyText = String(m.text).replace(/\[t\d+:[1-9]\d{0,6}:[A-Za-z_][\w.]{0,95}\]/g, "");
      var md = renderMarkdownSafe(copyText, null, null);                   // live: formatted as it streams, verified at the end
      if (running) md.classList.add("streaming");
      box.appendChild(md);
    } else if (m.queued) {
      box.appendChild(el("div", { class: "ai-msg-text muted ai-queued" }, "Queued: starts when a running desk finishes"));
    }
    if (m.error) box.appendChild(el("div", { class: "ai-error", role: "alert" }, m.error +
      (/too long|longer than|ran out of space/i.test(m.error) ? " Shorten your question and send again." :
        /refused/i.test(m.error) ? " Ask about the data already shown." : "")));
    if (m.cancelled && !m.final) box.appendChild(el("div", { class: "muted small", role: "status" }, "Cancelled. Retry to ask again."));
    if (!m.live) {
      var acts = [];
      if (copyText) {
        var copyBtn = el("button", { class: "ai-act-btn ai-copy-btn", type: "button", title: "Copy answer" }, "Copy");
        copyBtn.addEventListener("click", function () { copyToClipboard(answer && answer.evidence ? answer.evidence.cited() : copyText, copyBtn, "Answer"); });
        acts.push(copyBtn);
      }
      if ((m.error || m.cancelled) && hooks && hooks.onRetry) {
        acts.push(el("button", { class: "ai-act-btn ai-retry-btn", type: "button", title: "Send the question again", onclick: function () { hooks.onRetry(m); } }, "Retry"));
      }
      if (acts.length) {
        if (!foot) { foot = el("div", { class: "ai-msg-foot" }); box.appendChild(foot); }
        var bar = el("span", { class: "ai-msg-acts" }, acts);
        foot.appendChild(bar);
      }
    }
    return box;
  }
  var stickSeq = 0;                                       // bumped on every send: each panel then scrolls to the bottom
  /** The transcript and the prompt box. Registered in A.panels while mounted. */
  function chatPanel(opts) {
    var log = el("div", { class: "ai-log", "aria-live": "polite" });
    var jump = el("button", { class: "ai-jump hidden", type: "button", title: "Scroll to the latest message", icon: "arrow-down" }, "Latest");
    var input = el("textarea", { class: "ai-input", rows: "3", placeholder: "Ask about a company, a market or the data on screen…  (Enter to send, Shift+Enter for a new line)" });
    var sendBtn = el("button", { class: "btn primary", type: "button" }, "Send");
    var cancelBtn = el("button", { class: "btn", type: "button" }, "Cancel");
    var lastNode = null, paintedKey = null, seenSeq = stickSeq, withCtx = !(opts && opts.rail);
    function nearBottom() { return log.scrollHeight - log.scrollTop - log.clientHeight < 60; }
    function toBottom() { log.scrollTop = log.scrollHeight; jump.classList.add("hidden"); }
    function settle(stick) { if (stick) toBottom(); else jump.classList.toggle("hidden", nearBottom()); }
    jump.addEventListener("click", toBottom);
    log.addEventListener("scroll", function () { if (nearBottom()) jump.classList.add("hidden"); });
    function grow() {
      input.style.height = "auto";
      input.style.height = Math.max(56, Math.min(180, input.scrollHeight + 2)) + "px";
    }
    function keep() { var k = activeKey(); if (k && input.value) A.unsent[k] = input.value; else if (k) delete A.unsent[k]; }
    function doSend(force) {
      var original = input.value;
      send(original, withCtx, null, force === true, function () {
        if (input.value === original) { input.value = ""; input.style.height = ""; keep(); }
      }, function () { return input.isConnected && input.value === original; });
    }
    var shareBtn = el("button", { type: "button", class: "btn ai-review", onclick: function () { doSend(true); } }, "Review sharing");
    var hooks = {
      onRetry: function (m) {
        var msgs = msgsFor(activeKey()), i = msgs.indexOf(m);
        for (var j = i - 1; j >= 0; j--) { if (msgs[j].role === "user") { send(msgs[j].text, withCtx); return; } }
      }
    };
    sendBtn.addEventListener("click", doSend);
    cancelBtn.addEventListener("click", function () { cancelTurn(); });
    input.addEventListener("input", function () { grow(); keep(); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); doSend(); }
    });
    var connBanner = el("div", { class: "ai-conn-banner hidden" });
    var node = el("div", { class: "ai-chat" + (opts && opts.rail ? " rail" : "") }, [connBanner, el("div", { class: "ai-log-wrap" }, [log, jump]),
      el("div", { class: "ai-compose" }, [opts && opts.aboveInput ? opts.aboveInput : null, input,
        el("div", { class: "ai-compose-bar" }, [opts && opts.extra ? opts.extra : null, shareBtn, el("span", { class: "spacer" }), cancelBtn, sendBtn])])]);
    function paintConn() {
      connBanner.textContent = "";
      if (A.status && !isConnected()) {
        connBanner.classList.remove("hidden");
        connBanner.appendChild(el("span", null, "No AI provider connected. Providers never connect automatically."));
        connBanner.appendChild(el("button", { class: "btn primary", type: "button", onclick: function () { openSettings("ai"); } }, "Connect provider"));
      } else {
        connBanner.classList.add("hidden");
      }
    }
    function paintButtons() {
      var t = A.turn, busy = !!t;
      shareBtn.disabled = busy;
      var review = reviews.get(activeKey());
      shareBtn.textContent = review && review.omit ? "Sharing · history off" : "Review sharing";
      sendBtn.disabled = busy; cancelBtn.disabled = !busy;
      cancelBtn.classList.toggle("hidden", !busy);
      sendBtn.textContent = t && !t.started ? "Queued" : "Send";
    }
    var panel = {
      node: node, input: input, log: log, jump: jump,
      paintChat: function () {
        paintConn();
        var key = activeKey(), stick = key !== paintedKey || seenSeq !== stickSeq || nearBottom(), keepTop = log.scrollTop;
        log.textContent = "";
        if (key && key !== paintedKey) {                  // another desk, or a drawer opened again: what was typed there
          if (!paintedKey && input.value) keep();         // typed before there was a desk
          if (input.value !== (A.unsent[key] || "")) { input.value = A.unsent[key] || ""; grow(); }
        }
        var msgs = msgsFor(key);
        if (!msgs.length) log.appendChild(el("div", { class: "ai-empty" }, starterPanel(opts && opts.landing
          ? "Each desk is its own research thread: briefs, charts, tables and live terminal cards land on its canvas. Answers cite the terminal's own data; untraced figures are flagged."
          : "Answers cite the terminal's own data; figures not traced to tool data are flagged.", withCtx, !!(opts && opts.landing))));
        lastNode = null;
        msgs.forEach(function (m) { lastNode = messageNode(m, hooks); log.appendChild(lastNode); });
        paintedKey = key; seenSeq = stickSeq;
        if (!stick) log.scrollTop = keepTop;
        settle(stick);
        paintButtons();
        if (opts && opts.onChat) opts.onChat();
      },
      paintLast: function () {
        var msgs = msgsFor(activeKey()), m = msgs[msgs.length - 1];
        if (!m || !lastNode || lastNode.parentNode !== log || paintedKey !== activeKey() || seenSeq !== stickSeq) return panel.paintChat();
        var near = nearBottom(), n = messageNode(m, hooks);
        log.replaceChild(n, lastNode); lastNode = n;
        settle(near);
        paintButtons();
      },
      paint: function () { if (opts && opts.onPaint) opts.onPaint(); panel.paintChat(); },
      destroy: function () { var i = A.panels.indexOf(panel); if (i >= 0) A.panels.splice(i, 1); node.remove(); }
    };
    A.panels.push(panel);
    return panel;
  }
  /** The drawer's desk picker: Open desks (and the one in view, even if settled); switching never waits on a turn. */
  var STATE_MARK = { running: "● ", queued: "◌ ", unread: "• ", idle: "" };
  function wsSelect(onPick) {
    var sel = el("select", { class: "ai-ws-select", title: "Desk" });
    function paint() {
      sel.textContent = "";
      var cur = activeKey(), keys = openDesks().filter(function (k) { return !isDraftKey(k) || k === cur; });
      if (!A.wsId) sel.appendChild(el("option", { value: "" }, "New desk"));
      if (A.wsId && keys.indexOf(A.wsId) < 0) keys.push(A.wsId);
      keys.forEach(function (k) {
        if (isDraftKey(k)) return;
        var w = A.list.filter(function (x) { return x.id === k; })[0];
        sel.appendChild(el("option", { value: k }, STATE_MARK[deskState(k)] + deskTitle(k) + " (" + ((w && w.items) || 0) + ")"));
      });
      sel.value = A.wsId || "";
    }
    sel.addEventListener("change", function () { (onPick || selectWorkspace)(sel.value || A._draftKey || null); });
    return { node: sel, paint: paint };
  }

  // ---------- drawer (docked right push panel, Libre Chat inspired) ----------
  function btnAI() { return document.getElementById("btn-ai"); }
  function savedWidth() {
    var n = parseInt(lsGet(WIDTH_KEY), 10);
    return isFinite(n) ? Math.max(MIN_W, Math.min(MAX_W, n)) : DEF_W;
  }
  function buildContextPicker() {
    var wrap = el("div", { class: "ai-ctx-wrap" });
    var chips = el("div", { class: "ai-ctx-chips" });
    var hint = el("div", { class: "ai-pick-hint hidden" }, "Click any card on screen to tag it · Esc when done");
    var pop = el("div", { class: "ai-ctx-pop hidden" });
    var popOpen = false;
    function closePop() { popOpen = false; pop.classList.add("hidden"); }
    function paintPop() {
      pop.textContent = "";
      var info = syncCtxTargets();
      var cards = info && Array.isArray(info.cards) ? info.cards : [];
      pop.appendChild(el("div", { class: "ai-ctx-pop-head" }, [
        el("span", null, "Tag cards for context"),
        el("button", { class: "icon-btn", type: "button", icon: "close", title: "Close", onclick: closePop })
      ]));
      var quick = el("div", { class: "ai-ctx-quick" }, [
        el("button", { class: "btn" + (A.ctxMode === "screen" ? " on" : ""), type: "button", onclick: function () { A.ctxMode = "screen"; A.ctxCards = []; setPicking(false); syncCardClasses(); paint(); closePop(); } }, "Full screen"),
        el("button", { class: "btn" + (A.ctxMode === "none" ? " on" : ""), type: "button", onclick: function () { A.ctxMode = "none"; A.ctxCards = []; syncCardClasses(); paint(); closePop(); } }, "Clear")
      ]);
      pop.appendChild(quick);
      if (cards.length) {
        var tabLabel = info && info.tab ? info.tab.name : "this tab";
        pop.appendChild(el("div", { class: "ai-ctx-sub muted small" }, "Live cards on " + tabLabel + ":"));
        var list = el("div", { class: "ai-ctx-list" });
        cards.forEach(function (c) {
          var cb = el("input", { type: "checkbox" });
          cb.checked = A.ctxMode === "cards" && A.ctxCards.indexOf(c.uid) >= 0;
          cb.addEventListener("change", function () { toggleCardContext(c.uid); });
          var ph = cardParamHint(c.params);
          list.appendChild(el("label", { class: "ai-ctx-item" }, [
            cb, el("span", { class: "ai-ctx-name", title: c.title || c.widgetId }, c.title || c.widgetId),
            ph ? el("span", { class: "ai-ctx-hint muted small", title: ph }, ph) : null
          ]));
        });
        pop.appendChild(list);
      } else {
        pop.appendChild(el("div", { class: "muted small" }, "No live cards on this tab."));
      }
    }
    function paint() {
      var info = syncCtxTargets();
      syncCardClasses(info);
      var byUid = {};
      ((info && info.cards) || []).forEach(function (c) { if (c && c.uid) byUid[c.uid] = c; });
      chips.textContent = "";
      var pickBtn = el("button", { class: "btn ai-ctx-btn ai-pick-btn" + (A.picking ? " on" : ""), type: "button",
        title: A.picking ? "Stop picking cards (Esc)" : "Click cards on screen to tag them for AI context" }, A.picking ? "Done picking" : "Pick cards");
      pickBtn.addEventListener("click", function () { setPicking(!A.picking); });
      chips.appendChild(pickBtn);
      var cardsBtn = el("button", { class: "btn ai-ctx-btn", type: "button", icon: "plus", title: "Choose live cards on this tab for context" }, "Cards");
      cardsBtn.addEventListener("click", function () { popOpen = !popOpen; pop.classList.toggle("hidden", !popOpen); if (popOpen) paintPop(); });
      chips.appendChild(cardsBtn);
      var fsBtn = el("button", { class: "ai-ctx-pill" + (A.ctxMode === "screen" ? " on" : ""), type: "button", title: "Include the active screen (dashboard, tab, selections and cards)" }, "Full screen");
      fsBtn.addEventListener("click", function () {
        A.ctxMode = A.ctxMode === "screen" ? "none" : "screen";
        A.ctxCards = [];
        if (A.ctxMode === "screen") setPicking(false);
        syncCardClasses();
        paint();
        if (popOpen) paintPop();
      });
      chips.appendChild(fsBtn);
      if (A.ctxMode === "cards") {
        A.ctxCards.forEach(function (uid) {
          var c = byUid[uid];
          var lbl = c ? (c.title || c.widgetId) : uid;
          var rm = el("button", { class: "ai-ctx-x", type: "button", title: "Remove card from context", onclick: function () { toggleCardContext(uid); if (popOpen) paintPop(); }, icon: "close" });
          chips.appendChild(el("span", { class: "ai-ctx-pill on", title: lbl }, [el("span", { class: "ai-ctx-lbl" }, lbl), rm]));
        });
      } else if (A.ctxMode === "none" && !A.picking) {
        chips.appendChild(el("span", { class: "muted small" }, "No screen context"));
      }
      hint.classList.toggle("hidden", !A.picking);
      if (popOpen) paintPop();
    }
    wrap.appendChild(pop);
    wrap.appendChild(chips);
    wrap.appendChild(hint);
    return { node: wrap, paint: paint };
  }
  function paintConnPillNode(pill) {
    pill.textContent = "";
    var on = isConnected();
    var lbl = on ? activeProviderLabel() : "Not connected";
    pill.className = "ai-conn-pill " + (on ? "on" : "off");
    pill.title = "AI connection: " + lbl + " (click for settings)";
    pill.appendChild(el("i", { class: "dot" }));
    pill.appendChild(el("span", { class: "ai-conn-lbl" }, lbl));
  }
  function buildDrawer() {
    var sel = wsSelect();
    var preview = el("div", { class: "ai-preview ai-subbar" });
    var connPill = el("button", { class: "ai-conn-pill", type: "button", title: "AI connection settings", onclick: function () { openSettings("ai"); } });
    var ctxPicker = buildContextPicker();
    var panel = chatPanel({ aboveInput: ctxPicker.node, onPaint: function () { sel.paint(); paintPreview(); ctxPicker.paint(); } });
    function paintPreview() {
      paintConnPillNode(connPill);
      preview.textContent = "";
      var ws = A.ws, n = ws ? (ws.items || []).length : 0;
      preview.appendChild(connPill);
      preview.appendChild(el("span", { class: "ai-preview-count" }, ws ? n + " item" + (n === 1 ? "" : "s") + " · " + cardsOf(ws) + " / " + limits().cards + " live cards" : ""));
      preview.appendChild(el("button", { class: "btn jump", type: "button", title: "Open this desk in the full Agent Workspace", icon: "expand", onclick: function () { openWorkspace(A.wsId); } }, "Agent Workspace"));
    }
    var grip = el("div", { class: "ai-grip-dock", title: "Drag to resize" });
    var node = el("aside", { id: "ai-drawer", class: "ai-drawer", role: "complementary", "aria-label": "AI Chat" }, [
      grip,
      el("div", { class: "ai-head" }, [
        el("span", { class: "ai-title" }, "AI Chat"), sel.node,
        el("button", { class: "icon-btn", type: "button", icon: "plus", title: "New desk", onclick: function () { newDesk(); } }),
        el("button", { class: "icon-btn", type: "button", title: "Settings: API keys & AI connection", icon: "settings", onclick: function () { openSettings("ai"); } }),
        el("button", { class: "icon-btn ai-close", type: "button", icon: "close", title: "Close", onclick: closeDrawer })
      ]),
      preview, panel.node
    ]);
    node.style.width = savedWidth() + "px";
    grip.addEventListener("pointerdown", function (e) {
      if (e.button !== 0) return;
      e.preventDefault();
      var startX = e.clientX, startW = node.getBoundingClientRect().width || savedWidth(), pid = e.pointerId;
      try { if (grip.setPointerCapture) grip.setPointerCapture(pid); } catch (err) { /* headless */ }
      document.body.classList.add("ai-resizing");
      node.classList.add("moving");
      function move(ev) {
        var maxW = Math.min(MAX_W, Math.round(window.innerWidth * 0.55));
        var w = Math.max(MIN_W, Math.min(maxW, Math.round(startW + (startX - ev.clientX))));
        node.style.width = w + "px";
      }
      function end() {
        document.removeEventListener("pointermove", move);
        document.removeEventListener("pointerup", end);
        document.removeEventListener("pointercancel", end);
        try { if (grip.releasePointerCapture) grip.releasePointerCapture(pid); } catch (err) { /* already released */ }
        document.body.classList.remove("ai-resizing");
        node.classList.remove("moving");
        lsSet(WIDTH_KEY, String(Math.round(node.getBoundingClientRect().width || DEF_W)));
        if (T.relayout) T.relayout();
      }
      document.addEventListener("pointermove", move);
      document.addEventListener("pointerup", end);
      document.addEventListener("pointercancel", end);
    });
    var host = document.getElementById("app") || document.body;
    host.appendChild(node);
    return { node: node, panel: panel, paintCtx: ctxPicker.paint, paintDesks: sel.paint };
  }
  function openDrawer() {
    if (!A.drawer) A.drawer = buildDrawer();
    A.drawer.node.classList.add("open");
    document.body.classList.add("ai-drawer-open");
    var b = btnAI(); if (b) b.setAttribute("aria-expanded", "true");
    A.drawer.panel.paint();
    syncCardClasses();
    if (T.relayout) T.relayout();
    Promise.all([loadStatus(), loadList()]).then(function () {
      if (!A.wsId && !A._draftKey) return autoSelect();
      if (A.drawer) A.drawer.panel.paint();
    });
    setTimeout(function () { if (A.drawer) A.drawer.panel.input.focus(); }, 0);
  }
  function closeDrawer() {
    if (!A.drawer) return;
    setPicking(false);
    A.drawer.panel.destroy();
    A.drawer.node.remove();
    A.drawer = null;
    document.body.classList.remove("ai-drawer-open");
    clearCardClasses();
    var b = btnAI(); if (b) b.setAttribute("aria-expanded", "false");
    if (T.relayout) T.relayout();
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
  var CUR_SYM = { USD: "$", EUR: "€", GBP: "£", JPY: "¥", CNY: "¥", INR: "₹", KRW: "₩", CAD: "C$", AUD: "A$", HKD: "HK$", SGD: "S$", NZD: "NZ$", MXN: "MX$", BRL: "R$" };
  function fixed(v, d) { return v.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d }); }
  function compact(a) {
    if (a >= 1e12) return fixed(a / 1e12, 2) + "T";
    if (a >= 1e9) return fixed(a / 1e9, 1) + "B";
    if (a >= 1e6) return fixed(a / 1e6, 1) + "M";
    if (a >= 1e3) return fixed(a / 1e3, 1) + "K";
    return fixed(a, 2);
  }
  function isDeltaFmt(f) { return f === "delta_pct" || f === "delta_fraction_pct" || f === "delta_bp"; }
  /**
   * A value in its declared unit. fmt is the server's declared format; units are never guessed from the size of a
   * number (bn_usd and mn_usd are already in billions / millions, fraction_pct is a fraction, usd_compact is raw dollars).
   */
  function fmtValue(v, fmt, currency) {
    if (v == null || v === "") return "—";
    if (fmt === "text") return String(v);
    if (typeof v === "string" && fmt && v.trim() && isFinite(+v)) v = +v;
    if (typeof v !== "number") return typeof v === "object" ? JSON.stringify(v).slice(0, 200) : String(v);
    if (!isFinite(v)) return "—";
    var a = Math.abs(v), sg = v < 0 ? "-" : "", ds = v > 0 ? "+" : v < 0 ? "-" : "";
    switch (fmt) {
      case "usd": return sg + "$" + fixed(a, 2);
      case "currency": {
        var code = String(currency || "").toUpperCase().replace(/[^A-Z]/g, "").slice(0, 3), sym = CUR_SYM[code];
        return sym ? sg + sym + fixed(a, 2) : sg + fixed(a, 2) + (code ? " " + code : "");
      }
      case "usd_compact": return sg + "$" + compact(a);
      case "bn_usd": return sg + "$" + fixed(a, 1) + "B";
      case "mn_usd": return sg + "$" + fixed(a, 0) + "M";
      case "percent": return sg + fixed(a, 1) + "%";
      case "fraction_pct": return sg + fixed(a * 100, 1) + "%";
      case "bp": return sg + fixed(a, 0) + " bp";
      case "multiple": return sg + fixed(a, 1) + "x";
      case "delta_pct": return ds + fixed(a, 1) + "%";
      case "delta_fraction_pct": return ds + fixed(a * 100, 1) + "%";
      case "delta_bp": return ds + fixed(a, 0) + " bp";
      case "int": return sg + fixed(Math.round(a), 0);
      default: return fmtCell(v);
    }
  }
  /** A delta with an explicit sign: its declared delta format, else the value's format, else a plain signed number. */
  function fmtDelta(d, fmt, currency) {
    if (typeof d !== "number" || !isFinite(d)) return "";
    if (isDeltaFmt(fmt)) return fmtValue(d, fmt, currency);
    return (d > 0 ? "+" : d < 0 ? "-" : "") + fmtValue(Math.abs(d), fmt || "number", currency);
  }
  function signClass(v) { return typeof v === "number" && v > 0 ? "pos" : typeof v === "number" && v < 0 ? "neg" : "flat"; }
  function plain(s) { return String(s == null ? "" : s).replace(/[<>]/g, "").slice(0, 200); }     // Plotly reads tags in labels
  function dataFoot(it) {
    var foot = el("div", { class: "ai-foot" });
    var src = sourcePills(it.sources);
    foot.appendChild(el("span", { class: "k" }, "Source: "));
    if (src) foot.appendChild(src); else foot.appendChild(el("span", { class: "muted" }, it.source_tool ? String(it.source_tool) : "tool data"));
    if (it.as_of) foot.appendChild(el("span", null, " · as of " + String(it.as_of).slice(0, 25)));
    if (it.currency) foot.appendChild(el("span", null, " · " + String(it.currency).slice(0, 12)));
    if (it.binding || it.recipe) foot.appendChild(el("span", { class: "muted" },
      it.refetched ? " · Refetched" : it.refreshFailed ? " · Refresh unavailable · Saved snapshot" : " · Saved snapshot"));
    if (it.downsampled && typeof it.points === "number") {
      var shownN = Array.isArray(it.rows) ? it.rows.length : 0;
      foot.appendChild(el("span", { class: "muted", title: "Plotted a sample of the stored dataset for chart speed; calculations use every point." },
        " · " + shownN.toLocaleString("en-US") + " of " + it.points.toLocaleString("en-US") + " points"));
    }
    return foot;
  }
  function blockHead(label, it, extra, onRemove) {
    return el("div", { class: "ai-block-head" }, [el("span", { class: "ai-block-title", title: label }, label)].concat(extra || [])
      .concat([el("span", { class: "spacer" }), onRemove ? el("button", { class: "icon-btn", type: "button", icon: "close", title: "Remove from the workspace", onclick: function () { onRemove(it); } }) : null]));
  }
  function renderBrief(it, onRemove) {
    var node = el("div", { class: "ai-block ai-brief" });
    var md = renderMarkdownSafe(it.markdown, it.verification, it.allowed_urls);
    node.appendChild(blockHead("Analyst Brief", it, [md.evidence ? null : verifyPill(it.verification)], onRemove));
    node.appendChild(el("div", { class: "ai-block-body" }, [md, md.evidence && md.evidence.summary]));
    return { node: node, destroy: noop };
  }
  /** A strip of 1-6 KPI tiles: label, value in its declared format, optional signed delta and caption. */
  function renderKpiStrip(it, onRemove) {
    var node = el("div", { class: "ai-block ai-kpi" });
    node.appendChild(blockHead(String(it.title || "Key figures"), it, null, onRemove));
    var tiles = (Array.isArray(it.tiles) ? it.tiles : []).filter(function (t) { return t && typeof t === "object"; }).slice(0, 6);
    var strip = el("div", { class: "ai-kpi-strip n" + Math.max(1, tiles.length) });
    tiles.forEach(function (t) {
      var na = t.value == null || t.value === "";
      var tip = [t.note, t.as_of ? "as of " + String(t.as_of).slice(0, 25) : ""].filter(Boolean).join(" · ");
      var main = el("div", { class: "ai-kpi-main" }, el("span", { class: "ai-kpi-value" + (na ? " na" : "") }, na ? "—" : fmtValue(t.value, t.format, t.currency || it.currency)));
      if (typeof t.delta === "number" && isFinite(t.delta)) {
        main.appendChild(el("span", { class: "ai-kpi-delta " + signClass(t.delta) }, fmtDelta(t.delta, t.delta_format || null, t.delta_currency || t.currency || it.currency)));
      }
      var tile = el("div", { class: "ai-kpi-tile", title: tip || null }, [el("div", { class: "ai-kpi-label", title: String(t.label || "") }, String(t.label || "")), main]);
      if (t.sub) tile.appendChild(el("div", { class: "ai-kpi-sub" }, String(t.sub)));
      else if (na && t.note) tile.appendChild(el("div", { class: "ai-kpi-sub muted" }, String(t.note)));
      strip.appendChild(tile);
    });
    if (!tiles.length) strip.appendChild(el("div", { class: "muted small" }, "No figures."));
    node.appendChild(el("div", { class: "ai-block-body ai-kpi-body" }, strip));
    node.appendChild(dataFoot(it));
    return { node: node, destroy: noop };
  }
  var PIN_LABEL = /^peer (median|mean|average|high|low)$/i;
  function isPinnedRow(r, cols) {
    return !!(r && (r._pin || cols.some(function (c) { return typeof r[c] === "string" && PIN_LABEL.test(r[c].trim()); })));
  }
  /** Rows by one column: numbers, then text, missing values last either way; ties keep their order. */
  function sortRows(rows, by, desc) {
    function rank(v) { return typeof v === "number" && isFinite(v) ? 0 : v == null || v === "" ? 2 : 1; }
    return rows.map(function (r, i) { return { r: r, i: i }; }).sort(function (a, b) {
      var va = a.r[by], vb = b.r[by], ra = rank(va), rb = rank(vb);
      if (ra !== rb) return ra - rb;
      var d = ra === 0 ? va - vb : ra === 1 ? String(va).localeCompare(String(vb), undefined, { numeric: true }) : 0;
      return (desc ? -d : d) || a.i - b.i;
    }).map(function (x) { return x.r; });
  }
  function renderTable(it, onRemove) {
    var node = el("div", { class: "ai-block ai-table" });
    node.appendChild(blockHead(String(it.title || "Table"), it, null, onRemove));
    var rows = (Array.isArray(it.rows) ? it.rows : []).filter(function (r) { return r && typeof r === "object"; }).slice(0, 500);
    var cols = (Array.isArray(it.columns) && it.columns.length ? it.columns.map(String) : Object.keys(rows[0] || {}))
      .filter(function (c) { return c.charAt(0) !== "_"; });
    var labels = it.column_labels && typeof it.column_labels === "object" ? it.column_labels : {};
    var formats = it.column_formats && typeof it.column_formats === "object" ? it.column_formats : {};
    var numCol = {};
    cols.forEach(function (c) { numCol[c] = rows.some(function (r) { return typeof r[c] === "number"; }); });
    var sort = { by: cols.indexOf(it.sort_by) >= 0 ? it.sort_by : null, dir: it.sort_dir === "desc" ? "desc" : "asc" };
    function label(c) { return labels[c] ? String(labels[c]) : T.prettyField ? T.prettyField(c) : c; }
    var table = document.createElement("table"), thead = document.createElement("thead"), htr = document.createElement("tr"), tb = document.createElement("tbody");
    var ths = cols.map(function (c) {
      var th = el("th", { class: "sortable" + (numCol[c] ? " num" : ""), title: label(c) + " (" + c + "): click to sort", "aria-sort": "none" },
        [el("span", { class: "ai-th-label" }, label(c)), el("span", { class: "ai-sort-mark" })]);
      th.addEventListener("click", function () {
        if (sort.by === c) sort.dir = sort.dir === "asc" ? "desc" : "asc";
        else { sort.by = c; sort.dir = numCol[c] ? "desc" : "asc"; }
        paintBody();
      });
      htr.appendChild(th);
      return th;
    });
    thead.appendChild(htr); table.appendChild(thead); table.appendChild(tb);
    function paintBody() {
      tb.textContent = "";
      var body = rows.filter(function (r) { return !isPinnedRow(r, cols); }), pins = rows.filter(function (r) { return isPinnedRow(r, cols); });
      if (sort.by) body = sortRows(body, sort.by, sort.dir === "desc");
      body.concat(pins).forEach(function (r) {
        var tr = el("tr", { class: isPinnedRow(r, cols) ? "pin" : null });
        cols.forEach(function (c) {
          var v = r[c], f = formats[c] || null, td = document.createElement("td"), cls = [];
          td.textContent = v == null || v === "" ? "" : f ? fmtValue(v, f, it.currency) : fmtCell(v);
          if (typeof v === "number") {
            cls.push("num");
            if (isDeltaFmt(f)) { if (v !== 0) cls.push(signClass(v)); }
            else if (v < 0) cls.push("neg");
          }
          if (cls.length) td.className = cls.join(" ");
          tr.appendChild(td);
        });
        tb.appendChild(tr);
      });
      ths.forEach(function (th, i) {
        var on = cols[i] === sort.by;
        th.classList.toggle("sorted", on);
        th.lastChild.textContent = on ? (sort.dir === "desc" ? " ▼" : " ▲") : "";
        th.setAttribute("aria-sort", on ? (sort.dir === "desc" ? "descending" : "ascending") : "none");
      });
    }
    paintBody();
    node.appendChild(el("div", { class: "ai-block-body scroll" }, table));
    node.appendChild(dataFoot(it));
    return { node: node, destroy: noop };
  }
  var CHART_TYPES = ["line", "bar", "stacked_bar", "combo", "scatter"];
  /** Plotly tick settings for a declared format (never inferred). */
  function axisFmt(fmt, currency) {
    switch (fmt) {
      case "usd": return { tickprefix: "$", tickformat: ",.2~f" };
      case "currency": { var code = String(currency || "").toUpperCase().replace(/[^A-Z]/g, "").slice(0, 3); return CUR_SYM[code] ? { tickprefix: CUR_SYM[code], tickformat: ",.2~f" } : { ticksuffix: code ? " " + code : "", tickformat: ",.2~f" }; }
      case "usd_compact": return { tickprefix: "$", exponentformat: "B" };
      case "bn_usd": return { tickprefix: "$", ticksuffix: "B", tickformat: ",~f" };
      case "mn_usd": return { tickprefix: "$", ticksuffix: "M", tickformat: ",~f" };
      case "percent": case "delta_pct": return { ticksuffix: "%" };
      case "fraction_pct": case "delta_fraction_pct": return { tickformat: ".1~%" };
      case "bp": case "delta_bp": return { ticksuffix: " bp" };
      case "multiple": return { ticksuffix: "x" };
      case "int": return { tickformat: ",d" };
      default: return {};
    }
  }
  function axisTitle(s) { return s ? { text: plain(s), font: { size: 11 } } : undefined; }
  /** The Plotly traces and layout of a chart block. css: computed style for theme colors (optional). */
  function chartSpec(it, css) {
    var rows = (Array.isArray(it.rows) ? it.rows : []).filter(function (r) { return r && typeof r === "object"; });
    var xf = String(it.x_field || ""), type = CHART_TYPES.indexOf(it.chart_type) >= 0 ? it.chart_type : "line", scatter = type === "scatter";
    var ys = Array.isArray(it.y_fields) ? it.y_fields.map(String) : [], y2s = Array.isArray(it.y2_fields) ? it.y2_fields.map(String) : [];
    var extra = (Array.isArray(it.extra_series) ? it.extra_series : []).filter(function (s) { return s && Array.isArray(s.points); });
    var refs = (Array.isArray(it.ref_lines) ? it.ref_lines : []).filter(function (r) { return r && typeof r.value === "number" && isFinite(r.value); });
    var palette = T.PALETTE || ["#3987e5", "#d95926", "#199e70", "#c98500"], ci = 0;
    function v(n, d) { return css ? (css.getPropertyValue(n) || "").trim() || d : d; }
    function num(x) { return typeof x === "number" && isFinite(x) ? x : null; }
    function xval(x) { return typeof x === "number" ? x : plain(x); }
    function col(f) { return rows.map(function (r) { return num(r[f]); }); }
    function name(f) { return plain(T.prettyField ? T.prettyField(f) : f); }
    var x = rows.map(function (r) { return xval(r[xf]); });
    function trace(kind, nm, xs, yv, axis) {
      var c = palette[ci++ % palette.length], t = { name: plain(nm), x: xs, y: yv, hoverinfo: "x+y+name" };
      if (kind === "bar") { t.type = "bar"; t.marker = { color: c }; }
      else if (kind === "markers") { t.type = "scatter"; t.mode = "markers"; t.marker = { color: c, size: 9, opacity: 0.85 }; }
      else { t.type = "scatter"; t.mode = "lines"; t.line = { color: c, width: 1.6 }; t.marker = { color: c }; }
      if (axis === "y2") t.yaxis = "y2";
      return t;
    }
    var data = [];
    if (scatter) {
      var lf = it.label_field ? String(it.label_field) : "", sf = it.size_field ? String(it.size_field) : "";
      var sizes = null;
      if (sf) {
        var sv = col(sf), mx = 0;
        sv.forEach(function (s) { if (s != null) mx = Math.max(mx, Math.abs(s)); });
        sizes = sv.map(function (s) { return s == null || !mx ? 6 : Math.round(6 + 28 * Math.sqrt(Math.abs(s) / mx)); });
      }
      ys.concat(y2s).forEach(function (f, i) {
        var t = trace("markers", name(f), x, col(f), i >= ys.length ? "y2" : "y1");
        if (lf) {
          t.mode = "markers+text"; t.text = rows.map(function (r) { return plain(r[lf]); });
          t.textposition = "top center"; t.textfont = { size: 10, color: v("--text-2", "#c3c2b7") }; t.hoverinfo = "text+x+y+name";
        }
        if (sizes) { t.marker.size = sizes; t.marker.sizemode = "diameter"; }
        data.push(t);
      });
    } else {
      var y1kind = type === "line" ? "line" : "bar";
      ys.forEach(function (f) { data.push(trace(y1kind, name(f), x, col(f), "y1")); });
      y2s.forEach(function (f) { data.push(trace("line", name(f), x, col(f), "y2")); });
    }
    extra.forEach(function (s) {
      var pts = s.points.filter(function (p) { return Array.isArray(p) && p.length >= 2; });
      var kind = s.series_type === "bar" ? "bar" : scatter ? "markers" : "line";
      data.push(trace(kind, s.label || s.y_field || "Series", pts.map(function (p) { return xval(p[0]); }), pts.map(function (p) { return num(p[1]); }), s.axis === "y2" ? "y2" : "y1"));
    });
    var hasY2 = data.some(function (t) { return t.yaxis === "y2"; }) || refs.some(function (r) { return r.axis === "y2"; });
    var shapes = [], annotations = [];
    refs.forEach(function (r) {
      var yref = r.axis === "y2" ? "y2" : "y", f = yref === "y2" ? it.y2_format : it.y_format;
      shapes.push({ type: "line", xref: "paper", x0: 0, x1: 1, yref: yref, y0: r.value, y1: r.value, layer: "above",
        line: { color: v("--warn", "#c98500"), width: 1, dash: "dash" } });
      annotations.push({ xref: "paper", x: 1, xanchor: "right", yref: yref, y: r.value, yanchor: "bottom", showarrow: false,
        text: plain((r.label ? String(r.label) + " · " : "") + fmtValue(r.value, f || "number", it.currency)), font: { size: 10, color: v("--text-2", "#c3c2b7") },
        bgcolor: "rgba(0,0,0,0)" });
    });
    var axisLine = v("--axis", "#383835"), grid = v("--hair", "#2c2c2a");
    var layout = {
      paper_bgcolor: v("--surface-1", "#1a1a19"), plot_bgcolor: v("--surface-1", "#1a1a19"),
      font: { family: v("--font", "system-ui"), size: 11, color: v("--text-2", "#c3c2b7") },
      margin: { l: 52, r: hasY2 ? 56 : 12, t: data.length > 1 ? 24 : 8, b: 32 }, showlegend: data.length > 1,
      legend: { orientation: "h", x: 0, y: 1.02, yanchor: "bottom", bgcolor: "rgba(0,0,0,0)" },
      hovermode: scatter ? "closest" : "x unified", hoverlabel: { bgcolor: v("--surface-2", "#222220"), font: { color: v("--text", "#f0efec") } },
      xaxis: Object.assign({ showgrid: scatter, gridcolor: grid, linecolor: axisLine, tickcolor: axisLine, automargin: true, title: axisTitle(it.x_label) }, axisFmt(it.x_format, it.currency)),
      yaxis: Object.assign({ gridcolor: grid, zerolinecolor: axisLine, automargin: true, title: axisTitle(it.y_label) }, axisFmt(it.y_format, it.currency)),
      barmode: type === "stacked_bar" ? "stack" : "group",
      shapes: shapes, annotations: annotations
    };
    if (hasY2) {
      layout.yaxis2 = Object.assign({ overlaying: "y", side: "right", showgrid: false, zeroline: false, linecolor: axisLine, automargin: true,
        title: axisTitle(it.y2_label) }, axisFmt(it.y2_format, it.currency));
    }
    return { data: data, layout: layout };
  }
  function renderChart(it, onRemove) {
    var node = el("div", { class: "ai-block ai-chart" });
    node.appendChild(blockHead(String(it.title || "Chart"), it, null, onRemove));
    var plot = el("div", { class: "ai-plot" });
    node.appendChild(el("div", { class: "ai-block-body" }, plot));
    node.appendChild(dataFoot(it));
    var drawn = false;
    function draw() {
      if (drawn || !node.isConnected) return;
      var spec = chartSpec(it, null), any = spec.data.some(function (t) { return t.y.some(function (y) { return y != null; }); });
      if (!window.Plotly || !any) { plot.textContent = any ? "Chart library not available." : "No data rows."; drawn = true; return; }
      drawn = true;
      spec = chartSpec(it, getComputedStyle(document.documentElement));
      T.followBox(plot);
      try { window.Plotly.newPlot(plot, spec.data, spec.layout, { displaylogo: false, displayModeBar: false }); }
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
    if (it.kind === "kpi") return renderKpiStrip(it, onRemove);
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
  /** Brief, KPI, chart and table blocks of a dashboard saved from a workspace. Returns {destroy}. */
  function renderSavedBlocks(container, blocks, wsId) {
    if (!container) return { destroy: noop };
    if (container._aiView) container._aiView.destroy();
    container.textContent = "";
    var parts = [];
    var head = el("div", { class: "ai-saved-head" }, [el("span", { class: "muted small" }, "From an Agent Workspace · data as captured when saved")]);
    if (wsId) head.appendChild(el("button", { class: "btn jump", type: "button", onclick: function () { openWorkspace(wsId); } }, "Open source desk"));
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

  // ---------- full workspace: desk sidebar, single-row bar, adaptive main pane ----------
  function isNarrow() { try { return !!(window.matchMedia && window.matchMedia("(max-width: 1100px)").matches); } catch (e) { return false; } }
  function buildWorkspace() {
    var mounted = [], railUser = null, mode = "";
    var sbOpen = isNarrow() ? false : lsGet(SIDEBAR_KEY) !== "0";
    var settledOpen = lsGet(SETTLED_OPEN_KEY) === "1";

    // left sidebar: research desks
    var sbList = el("div", { class: "ai-sb-list" });
    var sbConn = el("button", { class: "ai-conn-pill", type: "button", title: "AI connection settings", onclick: function () { openSettings("ai"); } });
    var sidebar = el("aside", { class: "ai-sb", "aria-label": "Research desks" }, [
      el("div", { class: "ai-sb-head" }, [
        el("span", { class: "ai-sb-title" }, "Desks"), el("span", { class: "spacer" }),
        el("button", { class: "btn ai-sb-new", type: "button", title: "New desk (Ctrl+Alt+N)", icon: "plus", onclick: function () { newDesk(); closeOverlay(); } }, "New")
      ]),
      sbList,
      el("div", { class: "ai-sb-foot" }, [sbConn, el("span", { class: "spacer" }),
        el("button", { class: "icon-btn", type: "button", title: "Settings: API keys & AI connection", icon: "settings", onclick: function () { openSettings("ai"); } })])
    ]);
    var scrim = el("div", { class: "ai-sb-scrim", onclick: function () { setSidebar(false); } });
    var sbToggle = el("button", { class: "icon-btn ai-sb-toggle", type: "button", icon: "panel", onclick: function () { setSidebar(!sbOpen, true); } });

    // top bar: one row, never wraps
    var title = el("input", { class: "ai-ws-title", type: "text", maxlength: "120", placeholder: "New desk", spellcheck: "false", "aria-label": "Desk title", "data-own-esc": "" });
    function saveTitle() {
      var id = A.wsId, v = title.value.trim();
      if (!id || !v || v === deskTitle(id)) { if (!v) title.value = id ? deskTitle(id) : ""; return; }
      wsAction("update", { title: v });
    }
    title.addEventListener("change", saveTitle);
    title.addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); title.blur(); }
      else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); title.value = A.wsId ? deskTitle(A.wsId) : ""; title.blur(); }
    });
    var count = el("span", { class: "ai-count" });
    var undo = el("button", { class: "btn", type: "button", icon: "undo", "aria-label": "Undo", title: "Undo the last workspace change", onclick: function () { wsAction("undo"); } });
    var redo = el("button", { class: "btn", type: "button", icon: "redo", title: "Redo", onclick: function () { wsAction("redo"); } });
    var settle = el("button", { class: "btn ai-settle-btn", type: "button", onclick: function () {
      var id = A.wsId;
      if (id) setSettled(id, !isSettled(id));
    } }, "Settle");
    var save = el("button", { class: "btn primary", type: "button", title: "Save the live cards, brief, charts and tables as a dashboard of your own", onclick: function () {
      if (!A.wsId) return;
      save.disabled = true;
      postJSON("/api/ai/workspaces/" + encodeURIComponent(A.wsId) + "/to_dashboard", {}).then(function (res) {
        save.disabled = false;
        if (!res || !res.id || !res.dashboard || String(res.id).indexOf("user:") !== 0) throw new Error("The workspace could not be exported.");
        closeWorkspace();
        if (T.saveExportedDashboard) T.saveExportedDashboard(res.id, res.dashboard);
        if (T.writer) T.writer.flush();
      }).catch(function (e) { save.disabled = false; T.toast("Save failed: " + errText(e)); });
    } }, "Save as Dashboard");
    var railBtn = el("button", { class: "btn ai-rail-btn", type: "button", icon: "dock", title: "Show or hide the chat" }, "Chat");

    // main pane: canvas + chat; empty landing, chat-only reading column or split canvas
    var grid = el("div", { class: "ai-grid" });
    var canvas = el("div", { class: "ai-ws-canvas" }, grid);
    var panel = chatPanel({ rail: true, landing: true, onPaint: paintCanvas, onChat: paintMode });
    var main = el("div", { class: "ai-ws-main" }, [canvas, panel.node]);
    railBtn.addEventListener("click", function () { railUser = !railOpen(); paintMode(); });
    var node = el("div", { id: "ai-ws", class: "ai-ws", role: "dialog", "aria-label": "Agent Workspace" }, [
      el("div", { class: "ai-ws-bar" }, [
        sbToggle,
        el("div", { class: "ws-switch", role: "tablist", "aria-label": "Workspace mode" }, [
          el("button", { class: "ws-tab", type: "button", role: "tab", "aria-selected": "false", title: "Back to Human Workspace (Esc)", onclick: closeWorkspace }, "Human Workspace"),
          el("button", { class: "ws-tab on", type: "button", role: "tab", "aria-selected": "true" }, "Agent Workspace")
        ]),
        title, count, el("span", { class: "spacer" }), undo, redo, settle, save, railBtn
      ]),
      el("div", { class: "ai-ws-body" }, [sidebar, scrim, main])
    ]);

    function setSidebar(on, persist) {
      sbOpen = !!on;
      node.classList.toggle("sb-closed", !sbOpen);
      node.classList.toggle("sb-overlay", sbOpen && isNarrow());
      sbToggle.title = sbOpen ? "Hide desks" : "Show desks";
      sbToggle.setAttribute("aria-label", sbToggle.title);
      sbToggle.setAttribute("aria-expanded", sbOpen ? "true" : "false");
      if (persist && !isNarrow()) lsSet(SIDEBAR_KEY, sbOpen ? "1" : "0");
    }
    function closeOverlay() { if (sbOpen && isNarrow()) setSidebar(false); }
    function deskRow(key, settledSec) {
      var st = deskState(key), busy = st === "running" || st === "queued", t = deskTitle(key), draft = isDraftKey(key);
      var w = A.list.filter(function (x) { return x.id === key; })[0], ws = A.wsCache[key] || (A.ws && A.ws.id === key ? A.ws : null);
      var n = ws ? (ws.items || []).length : (w ? +w.items || 0 : 0), c = ws ? cardsOf(ws) : 0;
      var meta = [n ? n + " block" + (n === 1 ? "" : "s") : "Chat"];
      if (c) meta.push(c + " card" + (c === 1 ? "" : "s"));
      var rel = ago(ws ? ws.updated : w && w.updated);
      if (rel) meta.push(rel);
      if (st === "queued") meta.unshift("Queued");
      else if (st === "running") meta.unshift("Running");
      var acts = el("span", { class: "ai-desk-acts" });
      if (!draft) {
        acts.appendChild(settledSec
          ? el("button", { class: "ai-desk-act", type: "button", title: "Reopen", "aria-label": "Reopen " + t, icon: "undo", onclick: function (e) { e.stopPropagation(); setSettled(key, false); } })
          : el("button", { class: "ai-desk-act", type: "button", title: busy ? "Settle (wait for the turn to finish)" : "Settle", "aria-label": "Settle " + t, disabled: busy,
            icon: "check", onclick: function (e) { e.stopPropagation(); setSettled(key, true); } }));
      }
      acts.appendChild(el("button", { class: "ai-desk-act danger", type: "button", title: busy ? "Delete (wait for the turn to finish)" : "Delete", "aria-label": "Delete " + t, disabled: busy,
        icon: "trash", onclick: function (e) { e.stopPropagation(); deleteDesk(key); } }));
      var row = el("div", { class: "ai-desk " + st + (key === activeKey() ? " on" : ""), role: "button", tabindex: "0", title: t, "data-key": key }, [
        el("i", { class: "ai-desk-dot", title: st === "running" ? "Running" : st === "queued" ? "Queued" : st === "unread" ? "Finished in the background" : "Idle" }),
        el("span", { class: "ai-desk-body" }, [el("span", { class: "ai-desk-title" }, t), el("span", { class: "ai-desk-meta" }, meta.join(" · "))]),
        acts
      ]);
      function pick() { activate(key); closeOverlay(); }
      row.addEventListener("click", pick);
      row.addEventListener("keydown", function (e) { if ((e.key === "Enter" || e.key === " ") && e.target === row) { e.preventDefault(); pick(); } });
      return row;
    }
    function paintDesks() {
      paintConnPillNode(sbConn);
      sbList.textContent = "";
      var open = openDesks(), settled = settledDesks();
      var openSec = el("div", { class: "ai-sb-sec open" }, el("div", { class: "ai-sb-sec-head" }, [el("span", null, "Open"), el("span", { class: "ai-sb-n" }, String(open.length))]));
      if (!open.length) openSec.appendChild(el("div", { class: "ai-sb-none muted small" }, "No open desks. Start one with New."));
      open.forEach(function (k) { openSec.appendChild(deskRow(k, false)); });
      sbList.appendChild(openSec);
      if (settled.length) {
        var head = el("button", { class: "ai-sb-sec-head toggle", type: "button", "aria-expanded": settledOpen ? "true" : "false", icon: settledOpen ? "down" : "right", onclick: function () {
          settledOpen = !settledOpen; lsSet(SETTLED_OPEN_KEY, settledOpen ? "1" : "0"); paintDesks();
        } }, [el("span", null, "Settled"), el("span", { class: "ai-sb-n" }, String(settled.length))]);
        var sec = el("div", { class: "ai-sb-sec settled" }, head);
        if (settledOpen) settled.forEach(function (k) { sec.appendChild(deskRow(k, true)); });
        sbList.appendChild(sec);
      }
      paintBar();
    }
    function railOpen() { return railUser != null ? railUser : !isNarrow(); }
    function paintMode() {
      var ws = A.ws && A.ws.id === A.wsId ? A.ws : null, items = ws ? ws.items || [] : [];
      var msgs = msgsFor(activeKey());
      mode = items.length ? "split" : msgs.length ? "chat" : "empty";
      main.className = "ai-ws-main mode-" + mode;
      canvas.classList.toggle("hidden", mode !== "split");
      var showRail = mode !== "split" || railOpen();
      panel.node.classList.toggle("hidden", !showRail);
      railBtn.classList.toggle("hidden", mode !== "split");
      railBtn.classList.toggle("on", mode === "split" && railOpen());
    }
    function paintBar() {
      var key = activeKey(), ws = A.ws && A.ws.id === A.wsId ? A.ws : null, items = ws ? ws.items || [] : [];
      if (document.activeElement !== title) title.value = A.wsId ? deskTitle(A.wsId) : "";
      title.disabled = !A.wsId;
      title.title = A.wsId ? deskTitle(A.wsId) + " (click to rename)" : "A new desk is created with its first prompt";
      count.textContent = items.length + " / " + limits().items + " items · " + cardsOf(ws) + " / " + limits().cards + " live cards";
      undo.disabled = !(ws && ws.can_undo); redo.disabled = !(ws && ws.can_redo);
      save.disabled = !ws;
      var settledNow = isSettled(A.wsId);
      settle.textContent = settledNow ? "Reopen" : "Settle";
      settle.title = settledNow ? "Move this desk back to Open" : "Settle this desk: move it to the Settled list (Ctrl+Alt+S)";
      settle.disabled = !A.wsId || (!settledNow && isBusy(key));
    }
    function unmount() { mounted.forEach(function (m) { m.destroy(); }); mounted = []; grid.textContent = ""; }
    var lastSig = null;
    function paintCanvas() {
      paintBar();
      paintMode();
      var ws = A.ws && A.ws.id === A.wsId ? A.ws : null, items = ws ? ws.items || [] : [];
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
    function cycle(dir) {
      var keys = openDesks(), cur = activeKey(), i = keys.indexOf(cur);
      if (!keys.length) return;
      var next = keys[i < 0 ? 0 : (i + dir + keys.length) % keys.length];
      if (next !== cur) activate(next);
    }
    function key(e) {
      if (document.querySelector(".modal-bg")) return;
      var typing = e.target && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName);
      if (e.key === "Escape" && !typing) {
        e.preventDefault();
        if (sbOpen && isNarrow()) setSidebar(false); else closeWorkspace();
        return;
      }
      if (typing || !e.ctrlKey || !e.altKey || e.metaKey) return;
      var k = String(e.key || "").toLowerCase();
      if (k === "n") { e.preventDefault(); newDesk(); }
      else if (k === "arrowup" || k === "arrowdown") { e.preventDefault(); cycle(k === "arrowup" ? -1 : 1); }
      else if (k === "s") { e.preventDefault(); if (A.wsId && !isBusy(A.wsId)) setSettled(A.wsId, true); }
    }
    document.addEventListener("keydown", key);
    setSidebar(sbOpen, false);
    document.body.appendChild(node);
    var release = T.trapFocus(node, "Agent Workspace");
    return {
      node: node, panel: panel, paint: function () { panel.paint(); paintDesks(); }, paintDesks: paintDesks,
      mounted: function () { return mounted.slice(); },
      mode: function () { return mode; },
      destroy: function () { document.removeEventListener("keydown", key); unmount(); panel.destroy(); node.remove(); release(); }
    };
  }
  function openWorkspace(wsId) {
    if (!A.view) A.view = buildWorkspace();
    if (T.uncovered) T.uncovered();
    syncWsSwitch(true);
    A.view.paint();
    var p = Promise.all([loadStatus(), loadList()]);
    return p.then(function () {
      if (wsId && wsId !== A.wsId) return activate(wsId);
      if (!A.wsId && !A._draftKey) return autoSelect();
      if (A.view) A.view.paint();
    }).then(function () { return A.view; });
  }
  /** Closing the overlay never cancels a turn: desks keep running in the background. */
  function closeWorkspace() {
    syncWsSwitch(false);
    if (!A.view) return;
    var v = A.view;
    A.view = null;
    v.destroy();
    if (T.uncovered) T.uncovered();
  }

  // ---------- settings ----------
  function badge(on, last4, offText) {
    return el("span", { class: "key-badge " + (on ? "on" : "off") }, on ? "Configured" + (last4 ? " ••••" + String(last4).slice(-4) : "") : offText || "Not set");
  }
  var MODES = [
    { id: "acp", label: "Local CLI (ACP / print mode)", tip: "An assistant command-line tool already installed and signed in on this computer." },
    { id: "local", label: "Local Model Server", tip: "A model server on this computer (Ollama or LM Studio). Nothing leaves the machine in private mode." },
    { id: "byok", label: "Bring Your Own Cloud Key (BYOK)", tip: "A cloud model through your own API key. Questions and tool data are sent to that provider." }
  ];
  var LOCAL_LABEL = { ollama: "Ollama", lmstudio: "LM Studio" };
  var EFFORT_LABELS = { "": "Tool default", none: "None", minimal: "Minimal", low: "Low", medium: "Medium", high: "High", xhigh: "Extra high", max: "Max" };
  /** What the page says for each state a tool can be in (terminal/ai/probe.py). */
  var TOOL_STATE = { ready: "Ready", signed_out: "Not signed in", too_old: "Too old", app_only: "Only the desktop app", not_found: "Not found",
    blocked: "Found, not used", failed: "Does not answer", checking: "Checking…" };
  var TOOL_POLL_MS = 15000, TOOL_POLL_FAST_MS = 5000, TOOL_POLL_SLOW_TOOL_MS = 1500;     // while a person installs or signs in, the page notices on its own
  /** A model list as a picker: the default, the names the provider gave, the saved name when it is not among them, and typing.
   *  o: {value, models, blank, onPick(name), onCommit()} */
  function modelPicker(o) {
    var TYPE = " type", ids = o.models.map(function (m) { return m.id; });
    var opts = o.blank ? [el("option", { value: "" }, o.blank)] : [el("option", { value: "" }, o.models.length ? "Choose a model…" : "No list yet")];
    o.models.forEach(function (m) { opts.push(el("option", { value: m.id }, m.name && m.name !== m.id ? m.name + " (" + m.id + ")" : m.id)); });
    if (o.value && ids.indexOf(o.value) < 0) opts.push(el("option", { value: o.value }, o.value + (o.models.length ? " (not in the list)" : "")));
    opts.push(el("option", { value: TYPE }, "Type a name…"));
    var sel = el("select", { "aria-label": "Model" }, opts);
    sel.value = o.value || "";
    var txt = el("input", { type: "text", class: "hidden", spellcheck: "false", maxlength: "120", placeholder: "Exact model name", "aria-label": "Model name" });
    txt.value = o.value || "";
    txt.addEventListener("input", function () { o.onPick(txt.value.trim()); });
    sel.addEventListener("change", function () {
      if (sel.value === TYPE) { txt.classList.remove("hidden"); txt.focus(); txt.select(); return; }
      o.onPick(sel.value);
      if (o.onCommit) o.onCommit();
    });
    return [sel, txt];
  }
  var settingsAsk = null;
  function aiTab(host, goKeys) {
    host.textContent = "";
    host.appendChild(el("div", { class: "muted" }, "Loading AI connection…"));
    var st = null, cfg = null, mark = el("span", { class: "hidden" });     // mark leaves the page when another tab or a close replaces this one
    var pathOpen = false, pathText = "", pathMsg = "", report = null, fastUntil = 0, asking = false, timer = 0, lists = {}, toolErr = "", dirty = false, pressed = false, listOpen = 0;
    host.onpointerdown = function (e) { var list = e.target && e.target.tagName === "SELECT"; listOpen = list ? Date.now() : 0; pressed = !list; };
    host.onchange = function () { listOpen = 0; };
    host.onkeydown = function (e) { listOpen = e.target && e.target.tagName === "SELECT" && !/^(Escape|Enter|Tab)$/.test(e.key) ? Date.now() : 0; };
    /** Is the person in the middle of something a repaint would take away? */
    function busy() {
      var a = document.activeElement;
      if (pressed) return true;
      if (!a || !host.contains(a)) return false;
      if (a.tagName === "SELECT") { try { return a.matches(":open"); } catch (e) { return Date.now() - listOpen < 15000; } }     // older browsers: a guess
      return a.matches("input[type=text]") && !!a.value;
    }
    host.onpointerup = host.onpointercancel = host.onpointerleave = function () { pressed = false; };
    /** Repaint for an answer that came in: not under a pointer that is pressed, nor under an open list or half-typed text. */
    function repaint() {
      if (dirty) return;
      dirty = true;
      (function now() {
        if (!dirty || !here()) return;
        if (busy()) { setTimeout(now, 300); return; }
        render();
      })();
    }
    function here() { return document.body.contains(mark); }
    function clis() { return Array.isArray(st.clis) ? st.clis : []; }
    function toolNow() { return clis().filter(function (c) { return c.id === cfg.cli; })[0] || null; }
    /** Keep the model of the provider that is left, and bring back the one of the provider that is chosen. */
    function switchTo(change) {
      function fields() { return cfg.mode === "acp" ? ["cli_model", "cli_effort"] : cfg.mode === "local" ? ["local_model"] : ["byok_model"]; }
      var saved = cfg.saved_models = Object.assign({}, cfg.saved_models), kept = {};
      fields().forEach(function (f) { kept[f] = cfg[f] || ""; });
      saved[providerKeyOf(cfg)] = kept;
      change();
      var mine = saved[providerKeyOf(cfg)] || {};
      fields().forEach(function (f) { cfg[f] = mine[f] || ""; });
      pathOpen = false; pathText = ""; pathMsg = "";
      render();
    }
    /** Ask the tools for their version, sign-in and models. force: also those that were ready a moment ago. */
    function askTools(force) {
      if (asking) return Promise.resolve();
      asking = true;
      if (force) render();
      return postJSON("/api/ai/tools", { force: !!force }).then(function (j) { return j.clis; }, function (e) { toolErr = "The tools could not be checked: " + errText(e); return null; })
        .then(function (rows) {
          asking = false;
          if (!here()) return;
          var plain = function (list) { return JSON.stringify((list || []).map(function (c) { return Object.assign({}, c, { checked: 0 }); })); };
          var changed = !rows || toolErr || plain(rows) !== plain(st.clis);
          if (rows) { st.clis = rows; toolErr = ""; if (A.status) A.status.clis = rows; }
          if (force || changed) repaint();
          plan();
        });
    }
    function waiting() { return clis().some(function (c) { return c.pending; }); }     // a slow tool is still answering
    settingsAsk = askTools;
    function plan() {
      clearTimeout(timer);
      timer = setTimeout(function () {
        if (!here()) return;
        var t = toolNow();
        if (cfg.mode === "acp" && !document.hidden && (!t || t.state !== "ready" || waiting())) askTools(false); else plan();
      }, waiting() ? TOOL_POLL_SLOW_TOOL_MS : Date.now() < fastUntil ? TOOL_POLL_FAST_MS : TOOL_POLL_MS);
    }
    function openWindow(c, action) {
      var go = function () {
        postJSON("/api/ai/tools/window", { cli: c.id, action: action }).then(function () {
          fastUntil = Date.now() + 300000;
          T.toast(action === "signin" ? "Finish signing in in the new window" : "The installer runs in the new window");
          plan();
        }, function (e) { T.toast(errText(e), true); });
      };
      if (action === "signin") return go();
      T.confirm("Install " + c.label + "? A window opens and runs the maker's own installer from the internet: " + c.next.command, "Install").then(function (yes) { if (yes) go(); });
    }
    function savePath(c, path) {
      pathMsg = "Checking…"; render();
      postJSON("/api/ai/tools/path", { cli: c.id, path: path }).then(function (j) {
        pathOpen = false; pathText = ""; pathMsg = "";
        st.clis = clis().map(function (x) { return x.id === j.cli.id ? j.cli : x; });
        if (A.status) A.status.clis = st.clis;
        T.toast(path ? "Checked and saved" : "Looking for the program automatically again");
        if (here()) render();
      }, function (e) { pathMsg = errText(e); if (here()) render(); });
    }
    /** The chosen tool: what it is now, the one next step, and the way to point to it by hand. */
    function toolPanel(c) {
      var box = el("div", { class: "cli-panel" }), n = c.next || {};
      if (n.text) box.appendChild(el("div", { class: "cli-step" }, n.text));
      if (n.command) {
        var copy = el("button", { class: "btn", type: "button" }, "Copy");
        copy.addEventListener("click", function () { copyToClipboard(n.command, copy, "Command"); });
        box.appendChild(el("div", { class: "cli-cmd" }, [el("code", null, n.command), copy,
          n.action ? el("button", { class: "btn primary", type: "button", onclick: function () { openWindow(c, n.action); } }, n.action === "signin" ? "Sign in" : "Install") : null]));
      }
      if (c.manual_gone) box.appendChild(el("div", { class: "small err" }, "The program you pointed to is not there any more."));
      var acts = el("div", { class: "cli-acts" }, [
        n.url ? linkNode("Install help", n.url, [String(n.url)]) : null,
        el("button", { class: "link-btn", type: "button", "aria-expanded": pathOpen ? "true" : "false", onclick: function () { pathOpen = !pathOpen; pathMsg = ""; render(); } }, c.state === "ready" ? "Use another copy…" : "Set path manually…"),
        c.manual ? el("button", { class: "link-btn", type: "button", onclick: function () { savePath(c, null); } }, "Use automatic detection") : null]);
      box.appendChild(acts);
      if (pathOpen) {
        var inp = el("input", { type: "text", spellcheck: "false", autocomplete: "off", placeholder: "Full path of " + c.command + " or its folder", "aria-label": "Path of the program" });
        inp.value = pathText;
        inp.addEventListener("input", function () { pathText = inp.value; });
        inp.addEventListener("keydown", function (e) { if (e.key === "Enter" && pathText.trim()) savePath(c, pathText.trim()); });
        box.appendChild(el("div", { class: "cli-cmd" }, [inp, el("button", { class: "btn", type: "button", onclick: function () { if (pathText.trim()) savePath(c, pathText.trim()); } }, "Check and save")]));
        box.appendChild(el("div", { class: "small " + (pathMsg && pathMsg !== "Checking…" ? "err" : "muted") }, pathMsg ||
          "In a window where the tool works, “where.exe " + c.command + "” (Windows) or “which " + c.command + "” (macOS, Linux) shows its path. It is started once to check it, and saved only if it answers."));
      }
      return box;
    }
    function toolsSection(sec) {
      clis().forEach(function (c) {
        var r = el("input", { type: "radio", name: "ai-cli", value: c.id }), on = cfg.cli === c.id;
        r.checked = on;
        r.addEventListener("change", function () { switchTo(function () { cfg.cli = c.id; }); });
        var state = (asking || c.pending) && c.state !== "ready" ? "checking" : c.state;
        sec.appendChild(el("label", { class: "cli-row" + (on ? " on" : "") }, [r, el("b", null, String(c.label || c.id)),
          el("span", { class: "key-badge " + (state === "ready" ? "on" : state === "not_found" || state === "checking" ? "off" : "warn") }, TOOL_STATE[state] || "Unknown"),
          cfg.allowed_providers.indexOf("acp:" + c.id) >= 0 ? el("span", { class: "key-badge on" }, "Allowed") : null,
          el("span", { class: "muted small" }, [c.version ? "Version " + c.version : "", c.where || ""].filter(Boolean).join(" · ") || String(c.note || ""))]));
        if (on) sec.appendChild(toolPanel(c));
      });
      sec.appendChild(el("div", { class: "cli-acts" }, [
        el("button", { class: "btn", type: "button", disabled: asking, onclick: function () { askTools(true); } }, asking ? "Checking…" : "Check again"),
        el("button", { class: "link-btn", type: "button", "aria-expanded": report != null ? "true" : "false", onclick: function () {
          if (report != null) { report = null; render(); return; }
          getJSON("/api/ai/tools/report").then(function (j) { report = String(j.report || ""); if (here()) render(); }, function (e) { T.toast("No report: " + errText(e), true); });
        } }, report != null ? "Hide report" : "Detection report")]));
      if (toolErr) sec.appendChild(el("div", { class: "small err" }, toolErr));
      if (report != null) {
        var cp = el("button", { class: "btn", type: "button" }, "Copy report");
        cp.addEventListener("click", function () { copyToClipboard(report, cp, "Report"); });
        sec.appendChild(el("div", { class: "cli-report" }, [el("pre", { tabindex: "0" }, report), el("div", { class: "cli-acts" }, [cp, el("span", { class: "muted small" }, "It holds no user name, path, account or key.")])]));
      }
    }
    function warnLine(text) { return el("div", { class: "small ai-warn-line" }, text); }
    function toolModel(sec) {
      var c = toolNow(), label = c ? c.label : "the tool", all = c && Array.isArray(c.models) ? c.models : [];
      var dflt = all.filter(function (m) { return m["default"]; })[0] || null, models = all.filter(function (m) { return m.id !== "default"; });
      var cur = cfg.cli_model ? all.filter(function (m) { return m.id === cfg.cli_model; })[0] || null : dflt;
      sec.appendChild(el("div", { class: "ai-field" }, [el("label", null, "Model")].concat(modelPicker({ value: cfg.cli_model || "", models: models,
        blank: "Tool default" + (dflt && dflt.id !== "default" ? " (now " + dflt.name + ")" : ""),
        onPick: function (v) { cfg.cli_model = v; }, onCommit: render }))));
      if (cur && cur.hint) sec.appendChild(el("div", { class: "muted small ai-field-note" }, cur.hint));
      if (cfg.cli_model && all.length && !cur) sec.appendChild(warnLine("“" + cfg.cli_model + "” is not in the list " + label + " gives now. If it is refused, the tool's own default answers and the chat says so."));
      else if (!all.length && c && c.state === "ready") sec.appendChild(el("div", { class: "muted small ai-field-note" }, label + " does not list its models. Its own default is used, or type a name."));
      var given = cur && Array.isArray(cur.efforts) ? cur.efforts : null, levels = given || (st.cli_efforts || []).filter(Boolean);
      var eff = el("select", { "aria-label": "Thinking level" }, [""].concat(levels, cfg.cli_effort && levels.indexOf(cfg.cli_effort) < 0 ? [cfg.cli_effort] : []).map(function (e) {
        return el("option", { value: e }, (EFFORT_LABELS[e] || e) + (e && levels.indexOf(e) < 0 ? " (not offered)" : "")); }));
      eff.value = cfg.cli_effort || "";
      eff.disabled = !!(given && !given.length && !cfg.cli_effort);
      eff.addEventListener("change", function () { cfg.cli_effort = eff.value; render(); });
      sec.appendChild(el("div", { class: "ai-field" }, [el("label", null, "Thinking"), eff,
        given && !given.length ? el("span", { class: "muted small" }, "This model has no levels to choose.") : null]));
      if (given && cfg.cli_effort && given.indexOf(cfg.cli_effort) < 0) sec.appendChild(warnLine("This model does not offer the saved level “" + cfg.cli_effort + "”. The tool picks its own, and the chat says so."));
      else if (!given && c && c.state === "ready") sec.appendChild(el("div", { class: "muted small ai-field-note" }, label + " does not say which levels this model has. The chat says so if a level is refused."));
      sec.appendChild(el("div", { class: "muted small" }, "While this page is open the tools are asked only for their version, sign-in and models. Nothing is sent to a model until you allow the tool below. The unmodified program runs with your own sign-in."));
    }
    /** The list of an API provider or a local server. Asked on its own only for a provider the person allowed. */
    function listFor(force) {
      var key = providerKeyOf(cfg), slot = key + "|" + (cfg.mode === "local" ? cfg.local_endpoint || "" : "");
      var hit = lists[slot];
      if (cfg.mode === "local" && (cfg.private_only !== false) !== (st.config.private_only !== false))
        return { state: "failed", models: [], message: "Save first: Local-Only Private Mode was changed here but not saved." };
      if (hit && !force) return hit;
      if (!force && cfg.allowed_providers.indexOf(key) < 0) return null;
      hit = lists[slot] = { state: "asking", models: hit ? hit.models : [], message: "" };
      var body = { mode: cfg.mode, force: !!force };
      if (cfg.mode === "local") { body.local_provider = cfg.local_provider; body.local_endpoint = cfg.local_endpoint || ""; }
      else body.byok_provider = cfg.byok_provider;
      postJSON("/api/ai/models", body).then(function (j) { lists[slot] = j; }, function (e) { lists[slot] = { state: "failed", models: [], message: errText(e) }; })
        .then(repaint);
      return hit;
    }
    function listModel(sec, field) {
      var lst = listFor(false), models = lst && Array.isArray(lst.models) ? lst.models : [], busy = !!(lst && lst.state === "asking");
      sec.appendChild(el("div", { class: "ai-field" }, [el("label", null, "Model")].concat(modelPicker({ value: cfg[field] || "", models: models, blank: "",
        onPick: function (v) { cfg[field] = v; }, onCommit: render }), [
        el("button", { class: "btn", type: "button", disabled: busy, onclick: function () { listFor(true); render(); } }, busy ? "Asking…" : lst ? "Refresh models" : "Fetch models")])));
      if (lst && lst.message) sec.appendChild(warnLine(lst.message));
      else if (cfg[field] && models.length && !models.some(function (m) { return m.id === cfg[field]; }))
        sec.appendChild(warnLine("“" + cfg[field] + "” is not in the list the provider gives now. Choose another if questions fail: no other model is used in its place."));
      else if (models.length) sec.appendChild(el("div", { class: "muted small ai-field-note" }, models.length + " model" + (models.length === 1 ? "" : "s") + " offered now."));
    }
    function render() {
      dirty = false;
      var keep = host.scrollTop, act = document.activeElement, back = act && host.contains(act) ? act : null;
      host.textContent = "";
      host.appendChild(mark);
      if (!Array.isArray(cfg.allowed_providers)) cfg.allowed_providers = [];
      var curKey = providerKeyOf(cfg);
      var curAllowed = cfg.allowed_providers.indexOf(curKey) >= 0;
      var modes = el("div", { class: "ai-modes", role: "radiogroup" });
      MODES.forEach(function (m) {
        if (st.modes && st.modes.indexOf(m.id) < 0) return;
        var r = el("input", { type: "radio", name: "ai-mode", value: m.id });
        r.checked = cfg.mode === m.id;
        r.addEventListener("change", function () { switchTo(function () { cfg.mode = m.id; }); if (cfg.mode === "acp") askTools(false); });
        modes.appendChild(el("label", { class: "ai-mode" + (cfg.mode === m.id ? " on" : ""), title: m.tip }, [r, el("span", null, [el("b", null, m.label), el("div", { class: "muted small" }, m.tip)])]));
      });
      host.appendChild(modes);
      var sec = el("div", { class: "ai-mode-body" });
      host.appendChild(sec);
      if (cfg.mode === "acp") {
        toolsSection(sec);
        toolModel(sec);
      } else if (cfg.mode === "local") {
        var prov = el("select", null, (st.local_providers || ["ollama", "lmstudio"]).map(function (p) { return el("option", { value: p }, LOCAL_LABEL[p] || p); }));
        prov.value = cfg.local_provider || "ollama";
        prov.addEventListener("change", function () { switchTo(function () { cfg.local_provider = prov.value; cfg.local_endpoint = ""; }); });
        var ep = el("input", { type: "text", spellcheck: "false", "aria-label": "Endpoint", placeholder: prov.value === "lmstudio" ? "http://127.0.0.1:1234" : "http://127.0.0.1:11434" });
        ep.value = cfg.local_endpoint || "";
        ep.addEventListener("input", function () { cfg.local_endpoint = ep.value.trim(); });
        var priv = el("input", { type: "checkbox" });
        priv.checked = cfg.private_only !== false;
        priv.addEventListener("change", function () { cfg.private_only = priv.checked; });
        sec.appendChild(el("div", { class: "ai-field" }, [el("label", null, "Server"), prov]));
        sec.appendChild(el("div", { class: "ai-field" }, [el("label", null, "Endpoint"), ep]));
        sec.appendChild(el("label", { class: "ai-check" }, [priv, el("span", null, [el("b", null, "Local-Only Private Mode"),
          el("div", { class: "muted small" }, "On: the model must run on this computer (a loopback address), so your questions and the data on screen never leave the machine. Turn off only to use a model server elsewhere on your network.")])]));
        listModel(sec, "local_model");
        if (st.local_note) sec.appendChild(el("div", { class: "muted small" }, String(st.local_note)));
      } else if (cfg.mode === "byok") {
        var plist = Array.isArray(st.byok_providers) ? st.byok_providers : [];
        var bp = el("select", null, plist.map(function (p) { return el("option", { value: p }, String(p)); }));
        bp.value = cfg.byok_provider || plist[0] || "";
        cfg.byok_provider = bp.value;
        bp.addEventListener("change", function () { switchTo(function () { cfg.byok_provider = bp.value; }); });
        sec.appendChild(el("div", { class: "ai-field" }, [el("label", null, "Provider"), bp]));
        if (cfg.byok_provider === "custom") {
          var bu = el("input", { type: "text", spellcheck: "false", "aria-label": "Base URL", placeholder: "https://…/v1" });
          bu.value = cfg.byok_base_url || "";
          bu.addEventListener("input", function () { cfg.byok_base_url = bu.value.trim(); });
          sec.appendChild(el("div", { class: "ai-field" }, [el("label", null, "Base URL"), bu]));
        }
        listModel(sec, "byok_model");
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
      function saveCfg(nextAllowed, toastMsg) {
        err.classList.add("hidden");
        if (cfg.mode === "byok" && nextAllowed !== false && !cfg.cloud_notice_accepted) { err.textContent = "Accept the cloud privacy notice to use a cloud key."; err.classList.remove("hidden"); return; }
        if (cfg.mode === "byok" && cfg.byok_provider === "custom" && cfg.byok_base_url && !/^https:\/\//i.test(cfg.byok_base_url)) { err.textContent = "The base URL must start with https://"; err.classList.remove("hidden"); return; }
        var list = Array.isArray(cfg.allowed_providers) ? cfg.allowed_providers.slice() : [];
        var idx = list.indexOf(curKey);
        if (nextAllowed === true && idx < 0) list.push(curKey);
        if (nextAllowed === false && idx >= 0) list.splice(idx, 1);
        var payload = Object.assign({}, cfg, { allowed_providers: list });
        var sent = JSON.stringify(cfg);
        saveBtn.disabled = true; connBtn.disabled = true;
        postJSON("/api/ai/config", { config: payload }).then(function (j) {
          saveBtn.disabled = false; connBtn.disabled = false;
          if (j.config) {
            // a choice made while the answer was on its way stays
            if (JSON.stringify(cfg) === sent) cfg = Object.assign({}, j.config); else cfg.allowed_providers = j.config.allowed_providers.slice();
            st.config = j.config; lists = {};
          }
          if (typeof j.connected === "boolean") st.connected = j.connected;
          if (A.status) { A.status.config = st.config; A.status.connected = st.connected; }
          paintLiveDot();
          repaintAll(false);
          T.toast(toastMsg || "AI connection saved");
          render();
        }, function (e) { saveBtn.disabled = false; connBtn.disabled = false; err.textContent = errText(e); err.classList.remove("hidden"); });
      }
      var connBtn = el("button", { class: "btn" + (curAllowed ? "" : " primary"), type: "button", onclick: function () { saveCfg(!curAllowed, curAllowed ? "Provider disconnected" : "Provider allowed & connected"); } }, curAllowed ? "Disconnect" : "Allow & Connect");
      var saveBtn = el("button", { class: "btn" + (curAllowed ? " primary" : ""), type: "button", onclick: function () { saveCfg(null, "AI settings saved"); } }, "Save");
      host.appendChild(err);
      host.appendChild(el("div", { class: "muted small ai-iso-note" }, "AI chat and workspaces stay isolated from your saved dashboards unless you explicitly click Save as Dashboard."));
      host.appendChild(el("div", { class: "ai-save-row" }, [
        el("span", { class: "key-badge " + (curAllowed ? "on" : "off") }, curAllowed ? "Connected" : "Not connected"),
        el("span", { class: "spacer" }), connBtn, saveBtn
      ]));
      // a repaint keeps the place and the field the person is at
      var again = back && [].filter.call(host.querySelectorAll("input, select"), function (x) {
        return x.type === "radio" ? x.name === back.name && x.value === back.value && back.type === "radio" : back.getAttribute("aria-label") && x.getAttribute("aria-label") === back.getAttribute("aria-label"); })[0];
      if (again && !again.classList.contains("hidden")) again.focus({ preventScroll: true });
      host.scrollTop = keep;
    }
    getJSON("/api/ai/status").then(function (s) {
      st = s; A.status = s; paintLiveDot(); cfg = Object.assign({}, s.config || {});
      render();
      if (cfg.mode === "acp") askTools(false); else plan();
    }, function (e) { host.textContent = ""; host.appendChild(el("div", { class: "ai-error" }, "AI connection status could not be read: " + errText(e))); });
  }
  function openSettings(pane) { return T.settings.open(pane); }

  T.ai = {
    openDrawer: openDrawer, closeDrawer: closeDrawer, toggleDrawer: toggleDrawer,
    openWorkspace: openWorkspace, closeWorkspace: closeWorkspace,
    connection: aiTab, renderSavedBlocks: renderSavedBlocks, renderMarkdownSafe: renderMarkdownSafe,
    toggleCardContext: toggleCardContext, isCardTagged: isCardTagged, setPicking: setPicking, onScreenChange: onScreenChange,
    _test: {
      safeUrl: safeUrl, sseParser: sseParser, isolatedCtx: isolatedCtx, renderItem: renderItem,
      normToolStatus: normToolStatus, cleanToolName: cleanToolName, fmtValue: fmtValue, chartSpec: chartSpec,
      askTools: function () { return settingsAsk && settingsAsk(false); },
      messageNode: messageNode, paintLast: paintLastKey, msgsFor: msgsFor,
      state: function () { return A; }, send: send, cancel: cancelTurn,
      view: function () { return A.view; },
      reset: function () {
        cancelAll(); closeWorkspace(); closeDrawer();
        reviews.clear(); lastScope = null; reviewing = false;
        A.ws = null; A.wsId = null; A._draftKey = null; A.list = []; A.wsCache = {};
        Object.keys(lastTimers).forEach(dropLast);
        A.chats = {}; A.turns = {}; A.queue = []; A.unread = {}; A.drafts = {}; A.unsent = {};
        A.settled = []; saveSettled(); A.status = null;
        A.ctxMode = "none"; A.ctxCards = []; A.ctxDash = null; A.ctxTab = null;
        setPicking(false); clearCardClasses(); paintLiveDot();
      }
    }
  };
})(window.T);
