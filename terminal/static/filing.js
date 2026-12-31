/* Reader for one SEC filing (/x/filing): its documents, its own table of contents beside the text, the parts most asked for on
 * buttons, search through the whole document. One section is asked for at a time. Every word of a filing is put on the page as
 * text, never as HTML. */
(function (T) {
  "use strict";
  var el = T.el;
  var NUMBER = /^[($€£¥+\u2212\u2013-]*\s*(?:US\$|C\$|R\$)?\s*[($€£¥]*\s*\d[\d,. ]*[)%x]*(?:\s*\([a-z0-9]{1,2}\))?$|^[\u2014\u2013-]+%?$|^n\/?[am]$/i;

  /** What the reader asks for beside the card's own choices: the document and section picked in it, while the card is still on the same filing or company. */
  T.filingAsk = function (keep, params) {
    if (keep && keep.of === of(params)) ["document", "section", "find"].forEach(function (k) { if (keep[k]) params[k] = keep[k]; });
    return params;
  };
  function of(params) { return String(params.document || params.url || "") || "newest " + String(params.symbol || "").toUpperCase(); }

  /** What is typed in the search box as a pattern: any case, straight or curly quotes, any spacing (filing_reader.py _pattern counts by the same rule). */
  function pattern(q) {
    q = String(q || "").trim().slice(0, 100);
    if (q.length < 2) return null;
    return new RegExp(q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/['\u2018\u2019]/g, "['\u2018\u2019]").replace(/["\u201c\u201d]/g, "[\"\u201c\u201d]").replace(/\s+/g, "\\s+"), "giu");
  }

  /**
   * T.filing(host, { env, params, keep, load(more), onShown(env), onCount(all) }) draws the reader into host.
   * keep: an object of the card that outlives a redraw ({of, document, section, find, top}). load(more) resolves to the answer for these picks.
   */
  T.filing = function (host, opts) {
    var env = opts.env, keep = opts.keep, turn = 0, hits = [], at = -1, gone = false;
    if (keep.of !== of(opts.params)) { Object.keys(keep).forEach(function (k) { delete keep[k]; }); keep.of = of(opts.params); }
    var bar = el("div", { class: "tr-bar" }), list = el("div", { class: "tr-list fil-text", tabindex: "0", role: "region", "aria-label": "Text of the filing" });
    var nav = el("nav", { class: "fil-nav", "aria-label": "Contents of the filing" }), say = el("span", { class: "tr-count", role: "status" });
    var about = env.filing;
    if (!about) {                                             // a company that does not file here, or no report yet
      host.appendChild(el("div", { class: "msg center" }, el("span", null, (env.notes || [])[0] || "No filing to read.")));
      return { empty: true, label: "text", rows: function () { return []; }, toText: function () { return ""; } };
    }

    var out = el("a", { target: "_blank", rel: "noopener noreferrer", title: "The document as filed, on sec.gov" }, "At the SEC \u2197");
    var docs = null, picker = null, parts = el("div", { class: "ptabs" });
    bar.appendChild(el("div", { class: "fil-what" }, [el("b", null, [about.company, about.form].filter(Boolean).join(" \u00b7 ")),
      el("span", null, [about.what, about.period && /^(10-|20-F|40-F|11-K|13F)/.test(about.form || "") ? "period to " + about.period : "", about.filed ? "filed " + about.filed : ""].filter(Boolean).join(" \u00b7 ")), el("span", { class: "tr-listen" }, out)]));
    if ((env.documents || []).length > 1) {
      docs = T.dropdown({ value: env.document, placeholder: "Document", options: env.documents, width: 320, onChange: function (v) { go({ document: v || "", section: "" }); } });
      bar.appendChild(el("div", { class: "p" }, [el("label", null, "Document"), docs]));
    }
    var where = el("div", { class: "p fil-pick" });
    bar.appendChild(where);
    bar.appendChild(parts);
    var find = el("input", { type: "search", class: "w-filter tr-find", placeholder: "Search this document", "aria-label": "Search this document", value: keep.find || "",
      oninput: T.debounce(function () { if (find.isConnected && (keep.find || "") !== find.value.trim()) look(); }, 450),
      onkeydown: function (e) {
        if (e.key !== "Enter") return;
        e.preventDefault();
        if ((keep.find || "") !== find.value.trim()) look(); else step(e.shiftKey ? -1 : 1);
      } });
    var prev = el("button", { type: "button", class: "icon-btn", title: "Previous match (Shift+Enter)", icon: "up", onclick: function () { step(-1); } });
    var next = el("button", { type: "button", class: "icon-btn", title: "Next match (Enter)", icon: "down", onclick: function () { step(1); } });
    bar.appendChild(el("div", { class: "tr-search" }, [find, prev, next, say]));

    /** Asks for another document, section or search; the page stays as it is until the answer is there. An answer that came late is dropped. */
    function go(more, then) {
      var mine = ++turn, ask = Object.assign({ document: keep.document || "", section: env.section || "", find: keep.find || "" }, more);
      say.textContent = "Loading\u2026";
      return opts.load(ask).then(function (j) {
        if (mine !== turn || gone || !host.isConnected) return;
        var other = !!env.document && j.document !== env.document;
        if (!Object.prototype.hasOwnProperty.call(more, "find") || more.section !== undefined || other) keep.top = 0;
        env = j;
        keep.document = ask.document; keep.section = j.section || ""; keep.find = ask.find;
        draw(); opts.onShown(j);
        if (then) then();
      }, function (e) {
        if (mine !== turn || gone || e && e.name === "AbortError") return;
        say.textContent = "";
        T.toast("This part did not come: " + (T.errDetail ? T.errDetail(e) : e && e.message || "no answer"));
        if (docs) docs.setValue(env.document);
        if (picker) picker.setValue(env.section);
      });
    }
    function counts() { return env.found ? env.found.hits || [] : []; }
    function look() {
      var q = find.value.trim();
      go({ find: q }, function () {
        if (hits.length) return step(1);
        var first = counts()[0];
        if (first) go({ section: first.section }, function () { step(1); });
      });
    }
    function on(i) { at = i; hits[i].classList.add("on"); tell(); }
    function tell() {
      var all = counts().reduce(function (n, h) { return n + h.n; }, 0), before = 0;
      counts().some(function (h) { if (h.section === env.section) return true; before += h.n; return false; });
      say.textContent = !env.found ? "" : !all ? "No match" : at >= 0 ? (before + at + 1) + " of " + all : all + (all === 1 ? " match" : " matches");
      prev.disabled = next.disabled = !all;
    }
    function step(by) {
      var to = at < 0 ? (by < 0 ? hits.length - 1 : 0) : at + by;
      if (hits.length && to >= 0 && to < hits.length) {
        if (at >= 0) hits[at].classList.remove("on");
        on(to);
        list.scrollTop += hits[at].getBoundingClientRect().top - list.getBoundingClientRect().top - list.clientHeight / 3;   // the list only, never the page
        return;
      }
      var c = counts();
      if (!c.length) return;
      if (c.length === 1 && c[0].section === env.section) { if (hits.length) { if (at >= 0) hits[at].classList.remove("on"); at = -1; step(by); } return; }
      var order = (env.sections || []).map(function (s) { return s.value; }), here = order.indexOf(env.section);
      var ahead = c.filter(function (h) { return by > 0 ? order.indexOf(h.section) > here : order.indexOf(h.section) < here; });
      var goal = by > 0 ? ahead[0] || c[0] : ahead[ahead.length - 1] || c[c.length - 1];
      go({ section: goal.section }, function () { step(by); });
    }

    /** The words as text nodes, each match in a <mark>. */
    function words(tag, text, rx, cls) {
      var p = el(tag, cls ? { class: cls } : null), from = 0, m;
      if (rx) {
        rx.lastIndex = 0;
        while ((m = rx.exec(text))) {
          if (m.index > from) p.appendChild(document.createTextNode(text.slice(from, m.index)));
          var mark = el("mark", null, m[0]);
          hits.push(mark); p.appendChild(mark);
          from = m.index + m[0].length;
        }
      }
      p.appendChild(document.createTextNode(text.slice(from)));
      return p;
    }
    function table(rows, rx) {
      var body = el("tbody"), head = true;
      rows.forEach(function (r) {
        var cells = r.c.map(function (c) { return typeof c === "string" ? { t: c, span: 1 } : c; }), tr = el("tr"), skip = 0;
        var years = cells.every(function (c, i) { return !i || !c.t || !NUMBER.test(c.t) || /^(19|20)\d\d(\s*\(?[a-z0-9]?\)?)?$/.test(c.t); });
        head = head && years && !(cells[0].t && cells.slice(1).some(function (c) { return NUMBER.test(c.t) && !/^(19|20)\d\d/.test(c.t); }));
        cells.forEach(function (c, i) {
          if (skip) { skip -= 1; if (!c.t) return; skip = 0; }
          var td = words(head ? "th" : "td", c.t, rx, i && (NUMBER.test(c.t) || head) ? "num" : "");
          if (c.span > 1) { td.colSpan = Math.min(c.span, cells.length - i); skip = td.colSpan - 1; }
          tr.appendChild(td);
        });
        if (head) tr.className = "head"; else if (r.b && cells.some(function (c, i) { return i && c.t; }) || /^total\b/i.test(cells[0].t)) tr.className = "sum"; else if (r.b) tr.className = "group";
        body.appendChild(tr);
      });
      return el("div", { class: "fil-table" }, el("table", null, body));
    }
    function draw() {
      var rx = pattern(keep.find), sections = env.sections || [], found = {};
      counts().forEach(function (h) { found[h.section] = h.n; });
      hits = []; at = -1;
      list.textContent = nav.textContent = where.textContent = parts.textContent = "";
      out.href = T.safeUrl(env.document) || T.safeUrl(about.index) || "https://www.sec.gov/";
      nav.hidden = where.hidden = sections.length < 2;
      sections.forEach(function (s) {
        nav.appendChild(el("button", { type: "button", class: "fil-go" + (s.value === env.section ? " on" : ""), "aria-current": s.value === env.section ? "true" : null, title: s.label,
          onclick: function () { go({ section: s.value }).then(function () { var b = nav.querySelector(".on"); if (b) b.focus(); }); } },
          [el("span", null, s.label), found[s.value] ? el("i", { title: found[s.value] + " matches" }, String(found[s.value])) : null]));
      });
      if (sections.length > 1) {
        picker = T.dropdown({ value: env.section, placeholder: "Section", options: sections, width: 360, onChange: function (v) { if (v) go({ section: v }); } });
        where.appendChild(el("label", null, "Section")); where.appendChild(picker);
      } else picker = null;
      (env.quick || []).forEach(function (q) {
        parts.appendChild(el("button", { type: "button", class: q.value === env.section ? "on" : "", "aria-pressed": String(q.value === env.section), onclick: function () { go({ section: q.value }); } }, q.label));
      });
      (env.results || []).forEach(function (b) {
        if (b.kind === "table") list.appendChild(table(b.rows || [], rx));
        else if (b.kind === "img") list.appendChild(el("p", { class: "fil-img" }, "A picture stands here in the document" + (b.text && !/^([\w-]+\.\w{3,4}|graphics?|images?|logo|picture|chart|slide\s*\d*)$/i.test(b.text) ? ": " + b.text : "") + "."));
        else if (b.kind === "h") list.appendChild(words("h" + (2 + (b.level || 3)), b.text, rx));
        else if (b.kind === "pre") list.appendChild(words("pre", b.text, rx));
        else list.appendChild(words("p", b.text, rx, /^[\u2022\u25cf\u25aa\u25e6\u00a7\u00b7]\s/.test(b.text) ? "fil-li" : ""));
      });
      var here = sections.map(function (s) { return s.value; }).indexOf(env.section), more = here >= 0 && sections[here + 1];
      if (more) list.appendChild(el("button", { type: "button", class: "btn fil-next", onclick: function () { go({ section: more.value }).then(function () { list.focus(); }); } }, "Next: " + more.label));
      tell();
      list.scrollTop = keep.top || 0;
      var mark = nav.querySelector(".on");
      if (mark) nav.scrollTop = Math.max(0, mark.offsetTop - nav.clientHeight / 3);
      opts.onCount(sections.length > 1 ? sections.length + " sections" : "");
    }
    list.addEventListener("scroll", function () { if (list.isConnected) keep.top = list.scrollTop; });

    host.appendChild(el("div", { class: "tr fil" }, [bar, el("div", { class: "fil-body" }, [nav, list])]));
    draw();

    function title() { return [about.company, about.form, about.filed ? "filed " + about.filed : ""].filter(Boolean).join(" "); }
    return {
      empty: !(env.results || []).length, label: "text of this section",
      rows: function () { return env.results || []; },
      stop: function () { gone = true; },
      toText: function () {
        var sec = (env.sections || []).filter(function (s) { return s.value === env.section; })[0];
        return [title(), sec ? sec.label : "", env.document, ""].concat((env.results || []).map(function (b) { return (b.kind === "h" ? "\r\n" : "") + b.text.replace(/\n/g, "\r\n"); })).join("\r\n");
      }
    };
  };
})(window.T);
