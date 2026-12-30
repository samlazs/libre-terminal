/* Shared helpers + a small, safe Markdown renderer.
   All remote text is HTML-escaped first; only a fixed set of tags is ever emitted. */
window.T = window.T || {};
(function (T) {
  "use strict";

  T.esc = function (s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  };

  // The one icon set: drawn here on a 16 px grid as a single 1.5 px line, in the colour of the text beside it.
  var ICONS = {
    plus: "M8 3.25v9.5M3.25 8h9.5",
    close: "M4.25 4.25l7.5 7.5M11.75 4.25l-7.5 7.5",
    more: "M2.9 8a.5.5 0 1 0 1 0 .5.5 0 1 0-1 0zM7.5 8a.5.5 0 1 0 1 0 .5.5 0 1 0-1 0zM12.1 8a.5.5 0 1 0 1 0 .5.5 0 1 0-1 0z",
    reload: "M13 8a5 5 0 1 1-1.5-3.55L13 5.9M13 2.9v3h-3",
    download: "M8 2.75v7.1M4.9 6.9L8 10l3.1-3.1M3 12.9h10",
    expand: "M9.6 3H13v3.4M13 3L9.1 6.9M6.4 13H3V9.6M3 13l3.9-3.9",
    restore: "M12.9 6.6H9.4V3.1M9.4 6.6L13 3M3.1 9.4h3.5v3.5M6.6 9.4L3 13",
    search: "M11 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0zM10 10l3.25 3.25",
    edit: "M3.1 12.9l.7-2.9 6.6-6.6a1.1 1.1 0 0 1 1.55 0l.65.65a1.1 1.1 0 0 1 0 1.55L6 12.2zM9.3 4.5l2.2 2.2",
    table: "M4 3.25h8A1.25 1.25 0 0 1 13.25 4.5v7A1.25 1.25 0 0 1 12 12.75H4a1.25 1.25 0 0 1-1.25-1.25v-7A1.25 1.25 0 0 1 4 3.25zM2.75 6.5h10.5M6.5 6.5v6.25",
    chart: "M2.9 2.75V13.1h10.35M5.4 9.9l2.4-3 2 1.75 3-4",
    filter: "M2.75 4.5h10.5M4.75 8h6.5M6.75 11.5h2.5",
    panel: "M4 3.25h8A1.25 1.25 0 0 1 13.25 4.5v7A1.25 1.25 0 0 1 12 12.75H4a1.25 1.25 0 0 1-1.25-1.25v-7A1.25 1.25 0 0 1 4 3.25zM6.25 3.25v9.5",
    dock: "M4 3.25h8A1.25 1.25 0 0 1 13.25 4.5v7A1.25 1.25 0 0 1 12 12.75H4a1.25 1.25 0 0 1-1.25-1.25v-7A1.25 1.25 0 0 1 4 3.25zM9.75 3.25v9.5",
    popout: "M6.75 3h5A1.25 1.25 0 0 1 13 4.25v5a1.25 1.25 0 0 1-1.25 1.25h-5A1.25 1.25 0 0 1 5.5 9.25v-5A1.25 1.25 0 0 1 6.75 3zM10.5 10.5v1.25A1.25 1.25 0 0 1 9.25 13h-5A1.25 1.25 0 0 1 3 11.75v-5A1.25 1.25 0 0 1 4.25 5.5H5.5",
    chat: "M4 3h8a1.25 1.25 0 0 1 1.25 1.25V9.5A1.25 1.25 0 0 1 12 10.75H7.5l-2.75 2.5v-2.5H4A1.25 1.25 0 0 1 2.75 9.5V4.25A1.25 1.25 0 0 1 4 3z",
    spark: "M8 2.25L9.5 6.5 13.75 8 9.5 9.5 8 13.75 6.5 9.5 2.25 8 6.5 6.5z",
    settings: "M2.75 5.25H8.25M11.75 5.25h1.5M11.75 5.25a1.75 1.75 0 1 1-3.5 0 1.75 1.75 0 0 1 3.5 0zM2.75 10.75h1.5M7.75 10.75h5.5M7.75 10.75a1.75 1.75 0 1 1-3.5 0 1.75 1.75 0 0 1 3.5 0z",
    help: "M13.5 8a5.5 5.5 0 1 1-11 0 5.5 5.5 0 0 1 11 0zM6.4 6.45a1.62 1.62 0 1 1 2.45 1.4c-.55.33-.85.6-.85 1.15M8 11.1v.02",
    power: "M8 2.5v4.75M11.2 4.5a4.75 4.75 0 1 1-6.4 0",
    down: "M4.75 6.5L8 9.75l3.25-3.25",
    up: "M4.75 9.5L8 6.25l3.25 3.25",
    right: "M6.5 4.75L9.75 8 6.5 11.25",
    left: "M9.5 4.75L6.25 8l3.25 3.25",
    check: "M3.5 8.4l2.9 2.9 6.1-6.6",
    "arrow-up": "M8 13V3.25M4.25 7L8 3.25 11.75 7",
    "arrow-down": "M8 3v9.75M4.25 9L8 12.75 11.75 9",
    back: "M13 8H3.25M7 4.25L3.25 8 7 11.75",
    go: "M3 8h9.75M9 4.25L12.75 8 9 11.75",
    open: "M7 3.5H4.5A1.25 1.25 0 0 0 3.25 4.75v6.75a1.25 1.25 0 0 0 1.25 1.25h6.75a1.25 1.25 0 0 0 1.25-1.25V9M9.75 3H13v3.25M12.9 3.1L7.75 8.25",
    undo: "M6 3.25l-3 3 3 3M3.25 6.25H9.5a3.25 3.25 0 0 1 0 6.5h-3",
    redo: "M10 3.25l3 3-3 3M12.75 6.25H6.5a3.25 3.25 0 0 0 0 6.5h3",
    warn: "M8 2.9L13.6 12.6H2.4zM8 6.5v3M8 11v.02",
    info: "M13.5 8a5.5 5.5 0 1 1-11 0 5.5 5.5 0 0 1 11 0zM8 7.4v3.4M8 5.2v.02",
    trash: "M3 4.5h10M6.25 4.5V3h3.5v1.5M4.3 4.5l.55 8.5h6.3l.55-8.5M6.9 7v3.5M9.1 7v3.5"
  };
  /** An icon by name. It says nothing by itself: the button around it carries the name. */
  T.icon = function (name) {
    var NS = "http://www.w3.org/2000/svg", s = document.createElementNS(NS, "svg"), p = document.createElementNS(NS, "path");
    s.setAttribute("class", "ic"); s.setAttribute("viewBox", "0 0 16 16"); s.setAttribute("aria-hidden", "true"); s.dataset.icon = name;
    p.setAttribute("d", ICONS[name]);
    s.appendChild(p);
    return s;
  };
  T.icon.names = Object.keys(ICONS);
  var SIGNS = { "⚠": ["warn", "Warning"], "ⓘ": ["info", "Note"], "↻": ["reload", "Reload"] };
  /** A text for the page with its signs (a warning, a note, the reload button it speaks of) drawn like every other icon. Copied, it is the same text. */
  T.signs = function (text) {
    return String(text).split(/([⚠ⓘ↻])/).filter(Boolean).map(function (part) {
      var s = SIGNS[part], node;
      if (!s) return document.createTextNode(part);
      node = document.createElement("span");
      node.className = "sign"; node.setAttribute("role", "img"); node.setAttribute("aria-label", s[1]);
      node.append(T.icon(s[0]), Object.assign(document.createElement("span"), { textContent: part }));
      return node;
    });
  };
  /** Put an icon in front of a control's words, or change the one it has. Without words the control is square and its title is its name. */
  T.setIcon = function (node, name) {
    var old = node.querySelector(":scope > .ic");
    if (old) old.remove();
    var bare = !node.textContent.trim();
    node.insertBefore(T.icon(name), node.firstChild);
    node.classList.toggle("sq", bare);
    if (bare && node.title && !node.hasAttribute("aria-label")) node.setAttribute("aria-label", node.title);
    return node;
  };
  // the controls written in the page itself name their icon
  document.querySelectorAll("button[data-icon]").forEach(function (b) { T.setIcon(b, b.dataset.icon); });

  /** el("div", {class:"x", onclick:fn, title:"…"}, [children | strings]). icon: a name from ICONS (T.setIcon). */
  T.el = function (tag, attrs, kids) {
    var e = document.createElement(tag);
    if (attrs) {
      for (var k in attrs) {
        var v = attrs[k];
        if (v == null || v === false) continue;
        if (k === "icon") continue;
        else if (k === "class") e.className = v;
        else if (k === "text") e.textContent = v;
        else if (k.slice(0, 2) === "on" && typeof v === "function") e.addEventListener(k.slice(2), v);
        else if (k === "style" && typeof v === "object") Object.assign(e.style, v);
        else e.setAttribute(k, v === true ? "" : v);
      }
    }
    if (kids != null) {
      (Array.isArray(kids) ? kids : [kids]).forEach(function (c) {
        if (c == null || c === false) return;
        e.appendChild(typeof c === "object" ? c : document.createTextNode(String(c)));
      });
    }
    if (attrs && attrs.icon) T.setIcon(e, attrs.icon);
    return e;
  };

  T.debounce = function (fn, ms) {
    var t;
    return function () {
      var a = arguments, self = this;
      clearTimeout(t);
      t = setTimeout(function () { fn.apply(self, a); }, ms);
    };
  };

  /** Decode HTML entities / strip tags from untrusted text without ever inserting it as HTML. */
  T.plain = function (s) {
    if (s == null) return "";
    s = String(s);
    if (!/[<&]/.test(s)) return s;
    var doc = new DOMParser().parseFromString(s, "text/html");
    return doc.body ? doc.body.textContent || "" : s;
  };

  T.safeUrl = function (u) {
    u = String(u || "").trim();
    return /^https?:\/\//i.test(u) ? u : null;
  };

  function inline(s) {
    // s is already HTML-escaped
    var codes = [];
    s = s.replace(/`([^`]+)`/g, function (_, c) { codes.push(c); return "\u0000" + (codes.length - 1) + "\u0000"; });
    // images ![alt](url): shown as a link, so opening a card never contacts third-party image hosts
    s = s.replace(/!\[([^\]]*)\]\(([^)\s]+)(?:\s+&quot;[^)]*&quot;)?\)/g, function (m, alt, url) {
      var u = T.safeUrl(url.replace(/&amp;/g, "&"));
      return u ? '<a target="_blank" rel="noopener noreferrer" href="' + T.esc(u) + '">[image' + (alt ? ": " + alt : "") + "] ↗</a>" : alt;
    });
    // links [text](url)
    s = s.replace(/\[([^\]]+)\]\(([^)\s]+)(?:\s+&quot;[^)]*&quot;)?\)/g, function (m, txt, url) {
      var u = T.safeUrl(url.replace(/&amp;/g, "&"));
      return u ? '<a target="_blank" rel="noopener noreferrer" href="' + T.esc(u) + '">' + txt + "</a>" : txt;
    });
    // bare urls
    s = s.replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, function (m, pre, url) {
      var u = T.safeUrl(url.replace(/&amp;/g, "&"));
      return u ? pre + '<a target="_blank" rel="noopener noreferrer" href="' + T.esc(u) + '">' + url + "</a>" : m;
    });
    s = s.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>").replace(/__([^_\n]+)__/g, "<strong>$1</strong>");
    s = s.replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, "$1<em>$2</em>");
    s = s.replace(/~~([^~\n]+)~~/g, "<del>$1</del>");
    s = s.replace(/\u0000(\d+)\u0000/g, function (_, i) { return "<code>" + codes[+i] + "</code>"; });
    return s;
  }

  function cells(line) {
    var t = line.trim();
    if (t.charAt(0) === "|") t = t.slice(1);
    if (t.charAt(t.length - 1) === "|") t = t.slice(0, -1);
    return t.split("|").map(function (c) { return c.trim(); });
  }

  /** Render markdown text to a safe HTML string. */
  T.md = function (src) {
    if (src == null) return "";
    var lines = T.esc(String(src).replace(/\r\n?/g, "\n")).split("\n");
    var out = [], i = 0, para = [], open = 0;
    function flush() { if (para.length) { out.push("<p>" + inline(para.join(" ")) + "</p>"); para = []; } }
    while (i < lines.length) {
      var ln = lines[i];
      var m;
      if (/^\s*```/.test(ln)) {
        flush();
        var buf = []; i++;
        while (i < lines.length && !/^\s*```/.test(lines[i])) buf.push(lines[i++]);
        i++;
        out.push("<pre><code>" + buf.join("\n") + "</code></pre>");
        continue;
      }
      // Collapsible sections some providers send as raw HTML (OECD dataflow parameters): the escaped
      // <details>/<summary> lines become real ones, generated here; anything else in them stays escaped text.
      if (/^\s*&lt;details( open)?&gt;\s*$/i.test(ln)) { flush(); out.push("<details>"); open++; i++; continue; }
      if (/^\s*&lt;\/details&gt;\s*$/i.test(ln)) { flush(); if (open) { out.push("</details>"); open--; } i++; continue; }
      if ((m = /^\s*&lt;summary&gt;(.*)&lt;\/summary&gt;\s*$/i.exec(ln)) && open) {
        flush();
        out.push("<summary>" + inline(m[1].replace(/&lt;(b|strong)&gt;(.*?)&lt;\/\1&gt;/gi, "**$2**")) + "</summary>");
        i++; continue;
      }
      if (!ln.trim()) { flush(); i++; continue; }
      if ((m = /^(#{1,6})\s+(.*)$/.exec(ln))) {
        flush();
        var lv = Math.min(m[1].length, 4);
        out.push("<h" + lv + ">" + inline(m[2].replace(/\s+#+\s*$/, "")) + "</h" + lv + ">");
        i++; continue;
      }
      if (/^\s*([-*_])\s*\1\s*\1[\s\-*_]*$/.test(ln)) { flush(); out.push("<hr>"); i++; continue; }
      // table: header line followed by |---|---|
      if (ln.indexOf("|") >= 0 && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(lines[i + 1])) {
        flush();
        var head = cells(ln); i += 2;
        var rows = [];
        while (i < lines.length && lines[i].indexOf("|") >= 0 && lines[i].trim()) rows.push(cells(lines[i++]));
        out.push("<table><thead><tr>" + head.map(function (c) { return "<th>" + inline(c) + "</th>"; }).join("") + "</tr></thead><tbody>" +
          rows.map(function (r) { return "<tr>" + r.map(function (c) { return "<td>" + inline(c) + "</td>"; }).join("") + "</tr>"; }).join("") + "</tbody></table>");
        continue;
      }
      if (/^\s*&gt;\s?/.test(ln)) {
        flush();
        var q = [];
        while (i < lines.length && /^\s*&gt;\s?/.test(lines[i])) q.push(lines[i++].replace(/^\s*&gt;\s?/, ""));
        out.push("<blockquote>" + inline(q.join(" ")) + "</blockquote>");
        continue;
      }
      if ((m = /^\s*([-*+]|\d+[.)])\s+/.exec(ln))) {
        flush();
        var ordered = /\d/.test(m[1]);
        var items = [];
        while (i < lines.length && /^\s*([-*+]|\d+[.)])\s+/.test(lines[i])) {
          var item = lines[i++].replace(/^\s*([-*+]|\d+[.)])\s+/, "");
          while (i < lines.length && /^\s{2,}\S/.test(lines[i]) && !/^\s*([-*+]|\d+[.)])\s+/.test(lines[i])) item += " " + lines[i++].trim();
          items.push("<li>" + inline(item) + "</li>");
        }
        out.push((ordered ? "<ol>" : "<ul>") + items.join("") + (ordered ? "</ol>" : "</ul>"));
        continue;
      }
      para.push(ln.trim());
      i++;
    }
    flush();
    while (open-- > 0) out.push("</details>");
    return out.join("\n");
  };
})(window.T);
