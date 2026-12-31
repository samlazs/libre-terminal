/*
 * The AI panel: the conversation beside a page, what goes with a question, the state of an answer, and the connection in
 * Settings. Loaded on demand by app.js (T.loadAI) together with ai_evidence.js and ai_blocks.js; never part of a cold start.
 * The desk an answer builds is a page of its own (desks.js).
 *
 * Every piece of text that comes from a model, a tool or the server is placed with createElement / textContent only:
 * no HTML string is ever parsed, no markdown library, no images, frames or embeds. Links are https only and
 * must be on the turn's allowlist or a known public-data host. Nothing here writes the saved layout: only a click of the
 * person makes or changes a dashboard (T.desks.keep).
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
  var WIDTH_KEY = "lt-ai-width", CLOSED_KEY = "lt-ai-closed", UNSENT_KEY = "terminal.unsent", MIN_W = 320, MAX_W = 720, DEF_W = 420, DEF_MAX_ACTIVE = 4;
  function lsGet(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* memory only */ } }
  function storedUnsent() { try { var v = JSON.parse(sessionStorage.getItem(UNSENT_KEY) || "{}"); return v && typeof v === "object" ? v : {}; } catch (e) { return {}; } }
  var A = {
    status: null, wsId: null,
    chats: {},                 // desk key (workspace id or draft key) -> messages [{role, text, context_label, tools, final, error, live}]
    chatSig: {},               // desk key -> which saved conversation those messages stand for
    turns: {},                 // desk key -> {id, ctl, key, wsId, msg, body, started, done}
    queue: [],                 // desk keys waiting for a free turn slot
    unread: {},                // workspace id -> true when an answer finished while another desk was in view
    unsent: storedUnsent(),    // desk key -> what is typed and not sent: one draft per desk, kept through a reload of this window
    drafts: {},                // draft key -> true: desks with no server workspace yet
    _draftKey: null,           // the draft in view, when no workspace is
    target: null,              // {key, uid, id, title}: the block of the open desk that the next question is about
    ctxMode: "none",           // "none" | "screen" | "cards"
    ctxCards: [],              // tagged card uids on ctxDash + ctxTab
    ctxDash: null,
    ctxTab: null,
    picking: false,
    drawer: null, landing: null, panels: []
  };
  /** The turn of the desk in view (running or queued), or null. Other desks keep their own turns in A.turns. */
  Object.defineProperty(A, "turn", { enumerable: true, configurable: true, get: function () { return A.turns[activeKey()] || null; } });
  /** The desk the conversation belongs to, as the server has it. */
  Object.defineProperty(A, "ws", { enumerable: true, configurable: true, get: function () { return wsOf(A.wsId); } });
  function wsOf(key) { return key ? T.desks.get(key) : null; }
  var draftSeq = 0;
  function isDraftKey(k) { return typeof k === "string" && k.indexOf("_draft_") === 0; }
  function activeKey() { return A.wsId || A._draftKey || null; }
  function newDraftKey() { var k = "_draft_" + Date.now().toString(36) + (++draftSeq); A.drafts[k] = true; return k; }
  function ensureKey() { if (!activeKey()) A._draftKey = newDraftKey(); return activeKey(); }
  function maxActive() { var l = A.status && A.status.limits; return l && +l.max_active > 0 ? +l.max_active : DEF_MAX_ACTIVE; }
  function activeTurnCount() { return Object.keys(A.turns).filter(function (k) { var t = A.turns[k]; return t && t.started && !t.done; }).length; }
  function keepUnsent(key, text) {
    if (text) A.unsent[key] = text; else delete A.unsent[key];
    try { sessionStorage.setItem(UNSENT_KEY, JSON.stringify(A.unsent)); } catch (e) { /* stays for as long as this page does */ }      // lt-allow: a browser without room only loses it on a reload
  }
  /** "running" | "queued" | "unread" | "idle" for a desk's mark in the list. */
  function deskState(key) {
    var t = A.turns[key], ws = wsOf(key);
    if (t && !t.done) return t.started ? "running" : "queued";
    if (ws && ws.writing) return "running";
    return A.unread[key] ? "unread" : "idle";
  }
  function isBusy(key) { var s = deskState(key); return s === "running" || s === "queued"; }
  function deskTitle(key) {
    if (isDraftKey(key) || !key) {
      var dm = key && A.chats[key] && A.chats[key][0];
      return dm && dm.role === "user" && dm.text ? String(dm.text).trim().slice(0, 60) : "New desk";
    }
    var ws = wsOf(key), hit = T.desks.list().filter(function (w) { return w.id === key; })[0];
    return String((ws && ws.title) || (hit && hit.title) || "Untitled desk");
  }
  function draftHasContent(k) { return !!(A.chats[k] && A.chats[k].length) || !!A.turns[k] || !!A.unsent[k]; }
  function openDrafts() { var cur = activeKey(), on = T.desks.key(); return Object.keys(A.drafts).filter(function (k) { return k === on || k === cur && !!A.turns[k] || draftHasContent(k); }); }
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
  /** Which saved conversation this is: another answer, asked in this window or another one, gives another word. */
  function chatWord(ws) {
    var c = ws.chat || [], last = c[c.length - 1];
    return [c.length, c[0] ? String(c[0].text).slice(0, 40) : "", last ? last.role + JSON.stringify(last).length : "", !!ws.writing].join("|");
  }
  /** The saved conversation as messages, with what became of every question: also the ones that failed, were stopped or never got an answer. */
  function savedMessages(ws) {
    var out = (ws.chat || []).filter(function (m) { return m && (m.role === "user" && m.text || m.role === "assistant" && (m.text || m.outcome)); }).map(function (m) {
      var bot = m.role === "assistant", bare = bot && !m.text;
      return { role: m.role, text: String(m.text || ""), context_label: [m.context_label, m.about && "About: " + m.about].filter(Boolean).join(" · "), tools: bot ? traceChips(m.tools) : [], changes: m.changes || null,
        error: bare && m.outcome === "failed" ? String(m.error || "The AI could not answer.") : "", cancelled: bare && m.outcome === "cancelled", lost: bare && m.outcome === "lost",
        final: bot && !bare ? { text: String(m.text), stopped: m.stopped || m.outcome === "stopped", denied_count: m.denied_count, verification: savedVerification(m), allowed_urls: Array.isArray(m.allowed_urls) ? m.allowed_urls : [],
          sources: Array.isArray(m.sources) ? m.sources : [] } : null,
        notices: bot && Array.isArray(m.notices) ? m.notices.map(String) : [] };
    });
    var last = out[out.length - 1];
    if (last && last.role === "user") out.push(ws.writing ? { role: "assistant", text: "", tools: [], elsewhere: true, live: true } : { role: "assistant", text: "", tools: [], lost: true });
    return out;
  }
  /** The messages of a desk. A desk that is not here yet gets a fresh [] that is never kept, so its saved conversation still comes. */
  function msgsFor(key) {
    if (!key) return [];
    if (!A.chats[key]) {
      if (isDraftKey(key)) return (A.chats[key] = []);
      var ws = wsOf(key);
      if (!ws) return [];
      A.chats[key] = savedMessages(ws); A.chatSig[key] = chatWord(ws);
    }
    return A.chats[key];
  }
  function loadStatus() {
    return getJSON("/api/ai/status").then(function (s) { A.status = s; paintLiveDot(); repaintAll(false); return s; }, function () { return A.status; });
  }
  /** The server's desk changed (T.desks): an answer, a change made here, another window. */
  var look = null;
  function took(ws) {
    var k = ws.id;
    if (!A.turns[k] && A.chats[k] && A.chatSig[k] !== chatWord(ws)) delete A.chats[k];
    if (A.target && A.target.key === k && !(ws.items || []).some(function (it) { return it.id === A.target.id; })) A.target = null;
    if (k === A.wsId) repaintAll(false);
    clearTimeout(look);
    if (ws.writing && !A.turns[k]) look = setTimeout(function () { if (!A.turns[k]) T.desks.fetch(k).catch(noop); }, 3000);      // written elsewhere: until it is done
  }
  /** Point the panel at a desk: a workspace id, a draft key, or nothing for a fresh (or reused empty) draft. */
  function activate(key) {
    if (!key) key = emptyDraft() || newDraftKey();
    var was = activeKey();
    if (isDraftKey(key)) { A.drafts[key] = true; A.wsId = null; A._draftKey = key; repaintAll(was !== key); return Promise.resolve(null); }
    A._draftKey = null; A.wsId = key;
    delete A.unread[key];
    repaintAll(was !== key);
    if (wsOf(key)) return Promise.resolve(wsOf(key));
    return T.desks.fetch(key).catch(function (e) { if (key === A.wsId) T.toast("Could not open the desk: " + errText(e)); return null; });
  }
  /** An existing draft with nothing sent or typed yet, to reuse for "New desk". */
  function emptyDraft() { return Object.keys(A.drafts).filter(function (k) { return !draftHasContent(k); })[0] || null; }
  /** On open, when none is in view: the conversation that was changed last, as before; "+" starts another. */
  function autoSelect() {
    if (activeKey()) return Promise.resolve(null);
    var last = T.desks.list().slice().sort(function (a, b) { return String(b.updated).localeCompare(String(a.updated)); })[0];
    return activate(last ? last.id : null);
  }
  function forgetDesk(key) {
    reviews.delete(key);
    delete A.chats[key]; delete A.chatSig[key]; delete A.unread[key]; delete A.drafts[key]; keepUnsent(key, "");
    if (activeKey() === key) { A.wsId = null; A._draftKey = null; activate(null); }
  }

  function repaintAll(switched) {
    A.panels.forEach(function (p) { p.paint(switched); });
    paintDesks();
  }
  /** The marks in the list of desks, the bar of an open one and the picker of the panel. */
  function paintDesks() {
    T.desks.paint();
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

  // ---------- the block the next question is about ----------
  /** On an open desk every block and card can be named: the answer then changes that one, in its place. */
  function canChange(item) { return T.desks.on() && !isDraftKey(T.desks.key()) && item.uid.indexOf("ai-") === 0; }
  function change(item, title, words) {
    if (!canChange(item)) return;
    activate(T.desks.key());
    A.target = { key: T.desks.key(), uid: item.uid, id: item.uid.slice(3), title: title };
    openDrawer(true);
    var input = A.drawer.panel.input;
    if (words && !input.value) { input.value = words; keepUnsent(activeKey(), words); }
    A.drawer.panel.paint(); syncCardClasses();
    setTimeout(function () { input.focus(); input.setSelectionRange(input.value.length, input.value.length); }, 0);
  }
  function changeButton(item, title) {
    var on = !!A.target && A.target.uid === item.uid && A.target.key === T.desks.key();
    return el("button", { class: "icon-btn w-ai-tag w-ai-change" + (on ? " on" : ""), type: "button", icon: "spark", title: "Ask to change this block", "aria-pressed": String(on), onclick: function (e) {
      if (A.target && A.target.uid === item.uid) dropTarget(); else change(item, title);
      if (e.detail) e.currentTarget.blur();
    } });
  }
  function dropTarget() { A.target = null; syncCardClasses(); if (A.drawer) A.drawer.panel.paint(); }
  function targetFor(key) { return A.target && A.target.key === key && T.desks.key() === key ? A.target : null; }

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
    var activeUids = {}, aim = targetFor(T.desks.key());
    if (T.desks.on()) {                                    // on a desk the mark says which block the next question is about
      T.S.cards.forEach(function (c) {
        var on = !!aim && aim.uid === c.item.uid, btn = c.node.querySelector(".w-ai-tag");
        c.node.classList.toggle("ai-tagged", on);
        if (btn) { btn.classList.toggle("on", on); btn.setAttribute("aria-pressed", String(on)); btn.title = on ? "The next question is about this card" : "Ask to change this card"; }
      });
      return;
    }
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
    if (e.target.closest("#ai-drawer, .modal-bg")) return;
    var cardNode = e.target.closest(".w[data-uid]");
    if (!cardNode) return;
    var uid = cardNode.dataset.uid || "";
    if (!uid) return;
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
    if (T.desks.on()) { var aim = targetFor(T.desks.key()); return !!aim && aim.uid === uid; }
    return A.ctxMode === "cards" && A.ctxCards.indexOf(uid) >= 0;
  }
  function toggleCardContext(uid) {
    if (!uid) return false;
    if (T.desks.on()) {
      var card = T.S.cards.filter(function (c) { return c.item.uid === uid; })[0], name = card && card.node.querySelector(".w-title");
      if (A.target && A.target.uid === uid) dropTarget(); else if (card) change(card.item, name ? name.textContent.trim() : "this card");
      return !!A.target;
    }
    var info = syncCtxTargets();
    var i = A.ctxCards.indexOf(uid);
    if (i >= 0) A.ctxCards.splice(i, 1); else A.ctxCards.push(uid);
    A.ctxMode = A.ctxCards.length ? "cards" : "none";
    syncCardClasses(info);
    if (A.drawer && A.drawer.paintCtx) A.drawer.paintCtx();
    return A.ctxCards.indexOf(uid) >= 0;
  }
  function onScreenChange() {
    var info = syncCtxTargets(), desk = T.desks.key();
    if (desk && desk !== activeKey()) { if (A.picking) setPicking(false); activate(desk); }
    if (A.target && A.target.key !== desk) A.target = null;
    if (desk && !A.drawer && !A.hold && window.innerWidth >= 1200 && lsGet(CLOSED_KEY) !== "1" && (!isDraftKey(desk) || msgsFor(desk).length)) { A.hold = true; setTimeout(function () { A.hold = false; if (T.desks.key() === desk) openDrawer(true); }, 0); }
    syncCardClasses(info);
    if (A.drawer && A.drawer.on !== desk) { A.drawer.on = desk; A.drawer.panel.paint(); }       // on a desk it shows other things than beside a dashboard
    else if (A.drawer) A.drawer.paintCtx();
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
    if (A.ctxMode === "none" || !T.getScreenContext || T.desks.on()) return { obj: null, label: "" };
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
  function reviewBox(text, aim, ctx, omit, current, preview, accept, dismiss, excluded) {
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
      if (aim && j.about) heading.appendChild(fold("About the block “" + aim.title + "”", j.about));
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
    if (A.turns[key] || isBusy(key)) return;
    if (A.status && !isConnected()) {
      T.toast("Allow an AI provider in Settings → AI Connection first");
      openSettings("ai");
      return;
    }
    var aim = targetFor(key);
    function context() { return withCtx !== false ? buildContext() : { obj: null, label: "" }; }
    var ctx = context(), snapshot = JSON.stringify(ctx.obj), prior = reviews.get(key), omit = !!(prior && prior.omit);
    var excluded = new Set(prior && prior.excluded);
    function preview(obj, skip, held) {
      return postJSON("/api/ai/context-preview", { workspace_id: isDraftKey(key) ? null : key,
        context: obj, target: aim ? aim.id : undefined, omit_history: skip, include_held: !!held }).then(function (j) {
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
      return key === activeKey() && !A.turns[key] && targetFor(key) === aim && (!stillCurrent || stillCurrent()) && JSON.stringify(context().obj) === snapshot;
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
      enqueue(key, text, { obj: j.screen, label: [j.screen && label, aim && "About: " + aim.title].filter(Boolean).join(" · "), target: aim && aim.id }, j.preview_id, review);
      if (aim) dropTarget();
    }
    reviewing = true;
    preview(ctx.obj, omit).then(async function (full) {
      var j = !force && excluded.size ? await preview(selected(full.screen, excluded), omit) : full;
      if (!valid()) { reviewing = false; T.toast("Selection changed. Review sharing again.", true); return; }
      if (!force && (onComputer(j.destination) || (scope(j) === lastScope &&
          knownHistory(j.history, prior && prior.scope === lastScope && prior.history)))) {
        accept(j, !!ctx.obj, omit);
      } else reviewBox(text, aim, ctx, omit, full, preview, accept, function () { reviewing = false; }, excluded);
    }).catch(function (e) { reviewing = false; T.toast(errText(e) + " Review sharing and try again.", true); });
  }
  function enqueue(key, text, ctx, previewId, review) {
    if (isDraftKey(key)) A.drafts[key] = true;
    var msgs = msgsFor(key);
    if (!A.chats[key]) A.chats[key] = msgs;                 // an unloaded workspace: cache now that a message is added
    var said = { role: "user", text: text, context_label: ctx.label || "", tools: [] };
    msgs.push(said);
    var msg = { role: "assistant", text: "", tools: [], live: true };
    msgs.push(msg);
    var body = { message: text, preview_id: previewId, omit_history: review.omit, include_held: review.held };
    if (!isDraftKey(key)) body.workspace_id = key;
    if (ctx.obj) body.context = ctx.obj;
    if (ctx.target) body.target = ctx.target;
    var entry = { id: null, ctl: null, key: key, review: review, wsId: isDraftKey(key) ? null : key, ask: said, msg: msg, body: body, started: false, done: false };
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
    if (A.unsent[old]) { keepUnsent(wsId, A.unsent[old]); keepUnsent(old, ""); }
    var qi = A.queue.indexOf(old);
    if (qi >= 0) A.queue[qi] = wsId;
    if (A._draftKey === old) { A._draftKey = null; A.wsId = wsId; }
    var shown = T.desks.key() === old;
    (wsOf(wsId) ? Promise.resolve() : T.desks.fetch(wsId)).then(function () {
      if (shown && T.desks.key() === old) T.desks.become(old, wsId);
      repaintAll(false);
    }).catch(noop);
  }
  /** A draft that became a desk without a question: a card was added to it by hand. */
  function promoteDraft(old, wsId) {
    var words = A.unsent[old];
    delete A.drafts[old]; delete A.chats[old]; keepUnsent(old, ""); if (words) keepUnsent(wsId, words);
    if (A._draftKey === old) { A._draftKey = null; A.wsId = wsId; }
    if (T.desks.key() === old) T.desks.become(old, wsId);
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
      clearTimeout(entry.stopT);
      if (msg.stopping) { msg.stopping = false; if (!msg.final) msg.cancelled = true; }
      if (msg.cancelled) msg.error = "";
      var ws = wsOf(entry.key);
      if (ws) A.chatSig[entry.key] = chatWord(ws);
      if (msg.lost) recover(entry.key);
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
        if (d.workspace) T.desks.take(d.workspace, true);
      } else if (name === "text") {
        msg.text += String(d.delta || "");
        paintLastKey(entry.key);
      } else if (name === "notice") {
        if (d.message) (msg.notices = msg.notices || []).push(String(d.message));
        paintLastKey(entry.key);
      } else if (name === "final") {
        msg.final = d; msg.text = String(d.text || msg.text); msg.changes = d.changes || null;
        if (!d.stopped && msg.text && !entry.review.omit) {
          entry.review.history.push({ role: "user", content: entry.body.message }, { role: "assistant", content: msg.text });
        }
        mergeTrace(msg, d.tools);
        finalizeToolChips(msg);
        if (d.workspace) T.desks.take(d.workspace, true);
        paintLastKey(entry.key, true);
      } else if (name === "error") {
        msg.error = String(d.message || "The AI could not answer."); msg.changes = d.changes || null;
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
        else if (entry.id && !e.status && !msg.final) msg.lost = true;      // the terminal stops an answer nobody listens to
        else msg.error = errText(e);                       // before "turn" (403, 429, network) a draft stays a draft
      })
      .then(finish);
  }
  /** The connection broke while an answer was written: show what the desk has, as soon as the terminal answers again. No question is sent again by itself. */
  function recover(key, tries) {
    if (isDraftKey(key) || (tries || 0) > 20) return;
    setTimeout(function () { T.desks.fetch(key).then(function (ws) { if (ws && ws.writing) recover(key, (tries || 0) + 1); }, function () { recover(key, (tries || 0) + 1); }); }, 1500);
  }
  /** Stop a desk's answer. Until the terminal says that it has stopped, the panel says that it is stopping. A question still waiting goes back into the box. */
  function cancelTurn(key) {
    key = key || activeKey();
    var t = key ? A.turns[key] : null;
    if (!t || t.msg.stopping) return;
    if (!t.started) {
      delete A.turns[key];
      A.queue = A.queue.filter(function (k) { return k !== key; });
      A.chats[key] = msgsFor(key).filter(function (m) { return m !== t.msg && m !== t.ask; });
      if (!A.unsent[key]) { keepUnsent(key, t.body.message); A.panels.forEach(function (p) { p.refill(); }); }
      paintKey(key); paintDesks();
      return;
    }
    t.cancelled = true; t.msg.stopping = true;
    if (t.id) postJSON("/api/ai/cancel", { turn_id: t.id }).catch(noop); else t.ctl.abort();
    t.stopT = setTimeout(function () { if (!t.done) t.ctl.abort(); }, 10000);
    paintKey(key);
  }
  function cancelAll() { Object.keys(A.turns).forEach(function (k) { var t = A.turns[k]; cancelTurn(k); if (t.started) { t.done = true; t.ctl.abort(); delete A.turns[k]; } }); A.queue = []; }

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
    "Is Intel's turnaround real?",
    "Compare NVIDIA with its closest peers",
    "What do bond markets expect from the Fed?",
    "Summarize today's markets"
  ];
  /** Questions to begin with. A click puts one into the box, where it can still be changed; only Send sends it. */
  function starterPanel(landing, fillBox) {
    var box = el("div", { class: "ai-starter" + (landing ? " landing" : "") }, [
      el("div", { class: "ai-starter-title" }, landing ? "What do you want to know?" : "Ask about this page or any market"),
      el("div", { class: "ai-starter-sub muted" }, landing ? "The answer is a page: live cards, charts and a short text, which you can arrange, change and keep as a dashboard."
        : "Figures in an answer open the source they were read from.")
    ]);
    box.appendChild(el("div", { class: "ai-starter-list" }, STARTER_PROMPTS.map(function (prompt) {
      return el("button", { class: "ai-starter-btn", type: "button", onclick: function () { fillBox(prompt); } }, prompt);
    })));
    return box;
  }
  function fmtMs(ms) { return ms == null ? "" : ms < 1000 ? Math.round(ms) + " ms" : (ms / 1000).toFixed(ms < 10000 ? 1 : 0) + "s"; }
  function toolLine(t) { var nm = cleanToolName(t.name); return t.detail ? nm + " · " + t.detail : nm; }
  /** While a turn runs: a pulsing dot and what the agent is doing right now. */
  function liveStatus(m) {
    var active = m.tools.filter(function (t) { return t.status === "running" || t.status === "pending"; }).pop();
    var label = m.stopping ? "Stopping…" : m.elsewhere ? "An answer is still being written" : active ? toolLine(active) : m.text ? "Writing…" : m.tools.length ? "Reading tool answers…" : "Working…";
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
      box.appendChild(el("div", { class: "ai-msg-text muted ai-queued" }, "Waiting: starts when one of your other answers is finished"));
    }
    var did = changeLine(m.changes);
    if (did) box.appendChild(did);
    if (m.error) box.appendChild(el("div", { class: "ai-error", role: "alert" }, m.error +
      (/too long|longer than|ran out of space/i.test(m.error) ? " Shorten your question and send again." :
        /refused/i.test(m.error) ? " Ask about the data already shown." : "")));
    var ended = m.final ? "" : m.lost ? "The connection was interrupted before the answer was finished." : m.cancelled ? "You stopped this answer." : "";
    if (ended) box.appendChild(el("div", { class: "muted small ai-ended", role: "status" }, ended + (T.desks.on() && !did ? "" : did ? " What it had put on the desk is kept." : "")));
    if (!m.live) {
      var acts = [];
      if (copyText) {
        var copyBtn = el("button", { class: "ai-act-btn ai-copy-btn", type: "button", title: "Copy answer" }, "Copy");
        copyBtn.addEventListener("click", function () { copyToClipboard(answer && answer.evidence ? answer.evidence.cited() : copyText, copyBtn, "Answer"); });
        acts.push(copyBtn);
      }
      if ((m.error || m.cancelled || m.lost) && hooks && hooks.onRetry) {
        acts.push(el("button", { class: "ai-act-btn ai-retry-btn", type: "button", title: "Send the question again", onclick: function () { hooks.onRetry(m); } }, "Ask again"));
      }
      if (acts.length) {
        if (!foot) { foot = el("div", { class: "ai-msg-foot" }); box.appendChild(foot); }
        var bar = el("span", { class: "ai-msg-acts" }, acts);
        foot.appendChild(bar);
      }
    }
    return box;
  }
  /** What an answer did to the desk, in the words of the page. */
  function changeLine(c) {
    if (!c || !c.id) return null;
    function n(list, word) { return list && list.length ? list.length + " " + word : ""; }
    var parts = [n(c.added, "added"), n(c.changed, "changed"), n(c.removed, "removed")].filter(Boolean), away = !T.desks.on() || T.desks.key() !== activeKey();
    if (!parts.length && !(c.moved || []).length) return null;
    return el("div", { class: "ai-did" }, [el("span", null, "On the desk: " + (parts.join(", ") || "blocks moved")),
      away && A.wsId ? el("button", { class: "link-btn", type: "button", onclick: function () { T.desks.open(A.wsId); } }, "Open the desk") : null]);
  }
  var stickSeq = 0;                                       // bumped on every send: each panel then scrolls to the bottom
  /** The transcript and the question box. Registered in A.panels while mounted. landing: in the middle of an empty desk. */
  function chatPanel(opts) {
    var landing = !!opts.landing;
    var log = el("div", { class: "ai-log", "aria-live": "polite" });
    var jump = el("button", { class: "ai-jump hidden", type: "button", title: "Scroll to the latest message", icon: "arrow-down" }, "Latest");
    var input = el("textarea", { class: "ai-input", rows: "3", "aria-label": "Your question", placeholder: "Ask about a company, a market or the data on screen" });
    var sendBtn = el("button", { class: "btn primary", type: "button", title: "Send (Enter). Shift+Enter starts a new line" }, "Send");
    var cancelBtn = el("button", { class: "btn", type: "button" }, "Stop");
    var aimBox = el("div", { class: "ai-aim hidden" });
    var lastNode = null, paintedKey = null, seenSeq = stickSeq;
    function nearBottom() { return log.scrollHeight - log.scrollTop - log.clientHeight < 60; }
    function toBottom() { log.scrollTop = log.scrollHeight; jump.classList.add("hidden"); }
    function settle(stick) { if (stick) toBottom(); else jump.classList.toggle("hidden", nearBottom()); }
    jump.addEventListener("click", toBottom);
    log.addEventListener("scroll", function () { if (nearBottom()) jump.classList.add("hidden"); });
    function grow() {
      input.style.height = "auto";
      input.style.height = Math.max(56, Math.min(180, input.scrollHeight + 2)) + "px";
    }
    function keep() { var k = activeKey(); if (k) keepUnsent(k, input.value); }
    function fillBox(text) { input.value = text; keep(); grow(); input.focus(); input.setSelectionRange(text.length, text.length); }
    function doSend(force) {
      var original = input.value;
      send(original, !landing, null, force === true, function () {
        if (input.value === original) { input.value = ""; input.style.height = ""; keep(); }
      }, function () { return input.isConnected && input.value === original; });
    }
    var shareBtn = el("button", { type: "button", class: "btn ai-review", title: "What goes to the AI with your question", onclick: function () { doSend(true); } }, "Review sharing");
    var hooks = {
      onRetry: function (m) {
        var msgs = msgsFor(activeKey()), i = msgs.indexOf(m);
        for (var j = i - 1; j >= 0; j--) { if (msgs[j].role === "user") { send(msgs[j].text, !landing); return; } }
      }
    };
    sendBtn.addEventListener("click", doSend);
    cancelBtn.addEventListener("click", function () { cancelTurn(); });
    input.addEventListener("input", function () { grow(); keep(); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); doSend(); }
      else if (e.key === "Escape" && A.target) { e.preventDefault(); e.stopPropagation(); dropTarget(); }
    });
    var connBanner = el("div", { class: "ai-conn-banner hidden" });
    var node = el("div", { class: "ai-chat" + (landing ? " landing" : "") }, [connBanner, el("div", { class: "ai-log-wrap" }, [log, jump]),
      el("div", { class: "ai-compose" }, [aimBox, opts.aboveInput || null, input,
        el("div", { class: "ai-compose-bar" }, [shareBtn, el("span", { class: "spacer" }), cancelBtn, sendBtn])])]);
    function paintConn() {
      connBanner.textContent = "";
      var off = !!A.status && !isConnected();
      connBanner.classList.toggle("hidden", !off);
      if (off) connBanner.append(el("span", null, "No AI is connected. Nothing is sent before you allow one."),
        el("button", { class: "btn primary", type: "button", onclick: function () { openSettings("ai"); } }, "Connect an AI"));
    }
    function paintAim() {
      var aim = targetFor(activeKey());
      aimBox.textContent = "";
      aimBox.classList.toggle("hidden", !aim);
      if (aim) aimBox.append(el("span", { class: "ai-ctx-pill on", title: "The answer changes this block, in its place" }, [el("span", { class: "ai-ctx-lbl" }, "Change: " + aim.title),
        el("button", { class: "ai-ctx-x", type: "button", title: "Ask about the whole desk instead", icon: "close", onclick: dropTarget })]));
      if (opts.aboveInput) opts.aboveInput.classList.toggle("hidden", T.desks.on());
      input.placeholder = aim ? "What should be different?" : T.desks.on() && msgsFor(activeKey()).length ? "Ask on, or say what to change on this desk" : T.desks.on() ? "Ask about a company or a market" : "Ask about a company, a market or the data on screen";
    }
    function paintButtons() {
      var t = A.turn, busy = !!t || isBusy(activeKey());
      shareBtn.disabled = busy;
      var review = reviews.get(activeKey());
      shareBtn.textContent = review && review.omit ? "Sharing · history off" : "Review sharing";
      sendBtn.disabled = busy;
      cancelBtn.classList.toggle("hidden", !t);
      cancelBtn.disabled = !!(t && t.msg.stopping);
      cancelBtn.textContent = t && !t.started ? "Take back" : "Stop";
      sendBtn.textContent = t && !t.started ? "Waiting" : "Send";
    }
    var panel = {
      node: node, input: input, log: log, jump: jump, landing: landing,
      refill: function () { var k = activeKey(); if (input.value !== (A.unsent[k] || "")) { input.value = A.unsent[k] || ""; grow(); } },
      paintChat: function () {
        paintConn(); paintAim();
        var key = activeKey(), stick = key !== paintedKey || seenSeq !== stickSeq || nearBottom(), keepTop = log.scrollTop;
        log.textContent = "";
        if (key && key !== paintedKey) {                  // another desk, or a drawer opened again: what was typed there
          if (!paintedKey && input.value) keep();         // typed before there was a desk
          panel.refill();
        }
        var msgs = msgsFor(key);
        if (!msgs.length) log.appendChild(el("div", { class: "ai-empty" }, T.desks.on() && !landing && T.desks.get(key) ? el("div", { class: "muted small" }, "No questions on this desk yet.") : starterPanel(landing, fillBox)));
        lastNode = null;
        msgs.forEach(function (m) { lastNode = messageNode(m, hooks); log.appendChild(lastNode); });
        paintedKey = key; seenSeq = stickSeq;
        if (!stick) log.scrollTop = keepTop;
        settle(stick);
        paintButtons();
      },
      paintLast: function () {
        var msgs = msgsFor(activeKey()), m = msgs[msgs.length - 1];
        if (!m || !lastNode || lastNode.parentNode !== log || paintedKey !== activeKey() || seenSeq !== stickSeq) return panel.paintChat();
        var near = nearBottom(), n = messageNode(m, hooks);
        log.replaceChild(n, lastNode); lastNode = n;
        settle(near);
        paintButtons();
      },
      paint: function () { if (opts.onPaint) opts.onPaint(); panel.paintChat(); },
      destroy: function () { var i = A.panels.indexOf(panel); if (i >= 0) A.panels.splice(i, 1); node.remove(); }
    };
    A.panels.push(panel);
    return panel;
  }
  /** The page of a desk with nothing on it: the question box in its middle until the first question, then what is going on. */
  function landing(box, key) {
    if (key !== activeKey()) activate(key);
    var first = !msgsFor(key).length && !A.turns[key], mode = key + (first ? "|ask" : isBusy(key) ? "|build" : "|none");
    if (A.landing && A.landing.mode === mode && A.landing.node.parentNode === box) return;
    var asked = A.landing && A.landing.panel && !first;
    if (A.landing && A.landing.panel) A.landing.panel.destroy();
    box.textContent = "";
    if (asked) setTimeout(function () { if (T.desks.on()) openDrawer(true); }, 0);          // the conversation goes on beside the page
    var node, panel = null;
    if (first) {
      if (A.drawer) closeDrawer(true);
      panel = chatPanel({ landing: true });
      node = panel.node;
      panel.paint();
      if (!A.status) loadStatus();
      setTimeout(function () { if (node.isConnected && !document.querySelector(".modal-bg")) panel.input.focus({ preventScroll: true }); }, 0);
    } else if (isBusy(key)) node = el("div", { class: "desk-building", role: "status" }, [el("i", { class: "ai-stream-dot" }), el("h2", null, "The page fills as the answer is written")]);
    else node = el("div", { class: "desk-building" }, [el("h2", null, "Nothing on this desk yet"), el("div", null, "Ask for a chart, a table or a live card, or add one yourself."),
      el("div", { class: "empty-acts" }, [el("button", { class: "btn primary", type: "button", onclick: function () { openDrawer(true); setTimeout(function () { A.drawer.panel.input.focus(); }, 0); } }, "Ask"), el("button", { class: "btn", type: "button", onclick: function () { T.openLibrary(); } }, "Add widget")])]);
    A.landing = { mode: mode, node: node, panel: panel };
    box.appendChild(node);
  }
  /** Which desk the answers go to, on a page that is no desk itself. */
  function wsSelect() {
    var sel = el("select", { class: "ai-ws-select", title: "The desk that answers go to" });
    function paint() {
      sel.textContent = "";
      if (!A.wsId) sel.appendChild(el("option", { value: "" }, "New desk"));
      T.desks.list().slice().sort(function (a, b) { return String(b.updated).localeCompare(String(a.updated)); }).forEach(function (w) {
        sel.appendChild(el("option", { value: w.id }, ({ running: "● ", queued: "◌ ", unread: "• " }[deskState(w.id)] || "") + deskTitle(w.id)));
      });
      sel.value = A.wsId || "";
      sel.classList.toggle("hidden", T.desks.on());
    }
    sel.addEventListener("change", function () { activate(sel.value || null); });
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
      var ws = A.ws, n = ws ? (ws.items || []).length : 0, on = T.desks.on();
      preview.appendChild(connPill);
      title.textContent = on ? "Ask" : "AI";
      again.classList.toggle("hidden", on);
      if (!on && A.wsId) preview.appendChild(el("button", { class: "btn jump", type: "button", title: "Open the page this conversation builds", icon: "expand", onclick: function () { T.desks.open(A.wsId); } }, "Open the desk" + (n ? " (" + n + ")" : "")));
    }
    var title = el("span", { class: "ai-title" }, "AI"), again = el("button", { class: "icon-btn", type: "button", icon: "plus", title: "Start a new conversation", onclick: function () { activate(null); } });
    var grip = el("div", { class: "ai-grip-dock", title: "Drag to resize" });
    var node = el("aside", { id: "ai-drawer", class: "ai-drawer", role: "complementary", "aria-label": "AI" }, [
      grip,
      el("div", { class: "ai-head" }, [
        title, sel.node, el("span", { class: "spacer" }), again,
        el("button", { class: "icon-btn ai-close", type: "button", icon: "close", title: "Close", onclick: function () { closeDrawer(); } })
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
  /** quiet: the page asked for it, not the person: the focus stays where it is. */
  function openDrawer(quiet) {
    if (!quiet) lsSet(CLOSED_KEY, "0");
    if (A.landing && A.landing.panel) { A.landing.panel.destroy(); A.landing.panel = null; A.landing.mode = ""; T.desks.paint(); if (A.landing && A.landing.panel) return void A.landing.panel.input.focus(); }
    if (!A.drawer) A.drawer = buildDrawer();
    A.drawer.node.classList.add("open");
    document.body.classList.add("ai-drawer-open");
    var b = btnAI(); if (b) b.setAttribute("aria-expanded", "true");
    A.drawer.panel.paint();
    syncCardClasses();
    if (T.relayout) T.relayout();
    Promise.all([loadStatus(), T.desks.list().length ? null : T.desks.load()]).then(function () {
      if (!activeKey()) return autoSelect();
      if (A.drawer) A.drawer.panel.paint();
    });
    if (!quiet) setTimeout(function () { if (A.drawer) A.drawer.panel.input.focus(); }, 0);
  }
  function closeDrawer(quiet) {
    if (!A.drawer) return;
    if (!quiet && T.desks.on()) lsSet(CLOSED_KEY, "1");        // on a desk it opens by itself until someone closes it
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

  T.aiKit = { markdown: renderMarkdownSafe, sourcePills: sourcePills, verifyPill: verifyPill };
  T.ai = {
    openDrawer: openDrawer, closeDrawer: closeDrawer, toggleDrawer: toggleDrawer,
    connection: aiTab, renderMarkdownSafe: renderMarkdownSafe, landing: landing, took: took, forget: forgetDesk, promote: promoteDraft,
    newDraft: function () { return emptyDraft() || newDraftKey(); }, drafts: openDrafts, draftTitle: deskTitle, deskState: deskState, busy: isBusy,
    canChange: canChange, change: change, changeButton: changeButton,
    toggleCardContext: toggleCardContext, isCardTagged: isCardTagged, setPicking: setPicking, onScreenChange: onScreenChange,
    _test: {
      safeUrl: safeUrl, sseParser: sseParser, normToolStatus: normToolStatus, cleanToolName: cleanToolName,
      askTools: function () { return settingsAsk && settingsAsk(false); },
      messageNode: messageNode, paintLast: paintLastKey, msgsFor: msgsFor,
      state: function () { return A; }, send: send, cancel: cancelTurn,
      reset: function () {
        cancelAll(); closeDrawer(true);
        if (A.landing && A.landing.panel) A.landing.panel.destroy();
        A.landing = null; A.target = null; clearTimeout(look);
        reviews.clear(); lastScope = null; reviewing = false;
        A.wsId = null; A._draftKey = null;
        Object.keys(lastTimers).forEach(dropLast);
        A.chats = {}; A.turns = {}; A.queue = []; A.unread = {}; A.drafts = {}; A.unsent = {};
        A.chatSig = {}; A.status = null;
        A.ctxMode = "none"; A.ctxCards = []; A.ctxDash = null; A.ctxTab = null;
        setPicking(false); clearCardClasses(); paintLiveDot();
      }
    }
  };
})(window.T);
