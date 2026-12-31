/* Reader for one earnings call (/x/earnings_transcript): the call and the part shown, search with highlights, one speaker
 * at a time, links to listen. Roles, companies and times appear only where the source gives them. Every word of a call is
 * put on the page as text, never as HTML. */
(function (T) {
  "use strict";
  var el = T.el;

  /** "2026Q4 2026-11-02 Post Call" (an entry of the answer's lists) as "Q4 FY2026 · 2026-11-02 · Post Call". */
  function callName(key) {
    var m = /^(\d{4})(\S+) (\d{4}-\d{2}-\d{2})(?: (.+))?$/.exec(key);
    return m ? [m[2] + " FY" + m[1], m[3], m[4]].filter(Boolean).join(" · ") : key;
  }
  function day(key) { return (/\d{4}-\d{2}-\d{2}/.exec(key) || [""])[0]; }

  /** Choices of the call picker, newest first; the calls no source has the words of are listed too, and say so. */
  T.transcriptCalls = function (env) {
    var calls = (env.quarters || []).map(function (k) { return { value: k, label: callName(k) }; })
      .concat((env.quarters_missing || []).map(function (k) { return { value: k, label: callName(k) + " · no text" }; }));
    return calls.sort(function (a, b) { return day(b.value).localeCompare(day(a.value)); });
  };

  /** The report to ask for: the call picked in the card, while the tab is still on the company and report it was picked for. */
  T.transcriptReport = function (pick, params) {
    var same = pick && typeof pick === "object" && typeof pick.call === "string" &&
      pick.symbol === String(params.symbol || "").toUpperCase() && pick.report === String(params.report || "");
    return same ? pick.call : params.report;
  };

  /** Pages outside the terminal to hear or read a company's calls: the answer's own, or worked out when there is no answer. */
  T.transcriptLinks = function (symbol, listen) {
    var sym = String(symbol || "").toUpperCase().replace(/^([A-Z]{1,5})\.([A-C])$/, "$1-$2"), at = encodeURIComponent(sym);
    var pages = listen || (!sym ? [] : [{ name: "Yahoo Finance", url: "https://finance.yahoo.com/quote/" + at + "/earnings-calls/" }]
      .concat(T.marketOf(sym) === "us" ? [{ name: "MarketBeat", url: "https://www.marketbeat.com/stocks/NYSE/" + at + "/earnings/" }] : []));
    pages = pages.filter(function (p) { return p && T.safeUrl(p.url); });
    return el("span", { class: "tr-listen" }, !pages.length ? null : ["Listen: "].concat(pages.map(function (p) {
      return el("a", { href: T.safeUrl(p.url), target: "_blank", rel: "noopener noreferrer" }, p.name + " ↗");
    })));
  };

  /** What is typed in the search box as a pattern: any case, straight or curly quotes, any spacing. Null below two characters. */
  function pattern(q) {
    q = String(q || "").trim();
    if (q.length < 2) return null;
    return new RegExp(q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/['\u2018\u2019]/g, "['\u2018\u2019]").replace(/["\u201c\u201d]/g, "[\"\u201c\u201d]")
      .replace(/\s+/g, "\\s+"), "giu");
  }

  /**
   * T.transcript(host, { env, symbol, keep, onPick(call), onCount(text) }) draws the reader into host.
   * keep: an object of the card that outlives a redraw ({q, part, speaker, call, top}). Returns { rows() , toCSV(sep), toText() }: the
   * paragraphs shown, for the export menu; and setCalls(env, same): the picker with the calls of a later answer; setNotes(env): its notes. The page is left as it is.
   */
  T.transcript = function (host, opts) {
    var env = opts.env, keep = opts.keep, rows = env.results || [], call = env.call || {};
    var which = (env.symbol || opts.symbol) + " " + call.key;             // companies report the same quarter on the same day
    if (keep.call !== which) { keep.call = which; keep.speaker = keep.part = ""; keep.top = 0; }
    var parts = ["Prepared remarks", "Q&A"].filter(function (p) { return rows.some(function (r) { return r.section === p; }); });
    if (parts.length < 2) keep.part = "";
    var bar = el("div", { class: "tr-bar" }), list = el("div", { class: "tr-list", tabindex: "0" }), hits = [], at = -1, shown = rows;

    var picker = T.dropdown({ value: call.key || "", placeholder: "Choose a call", options: T.transcriptCalls(env), width: 300,
      onChange: function (v) { opts.onPick(v || ""); } });
    var note = el("div", { class: "tr-note" }, (env.notes || []).join(" "));
    bar.appendChild(el("div", { class: "p", title: "Which call. Calls marked “no text” are listed by Yahoo Finance or the archive without their words." }, [el("label", null, "Call"), picker]));

    keep.part = keep.part || "";
    var tabs = [["", "All"], [parts[0], "Prepared"], [parts[1], "Q&A"]].map(function (c) {
      return { part: c[0], button: el("button", { type: "button", onclick: function () { keep.part = c[0]; chips(); keep.top = 0; draw(); } }, c[1]) };
    });
    function chips() {                                // the same buttons, so the one pressed keeps the focus
      tabs.forEach(function (t) { t.button.className = keep.part === t.part ? "on" : ""; t.button.setAttribute("aria-pressed", String(keep.part === t.part)); });
    }
    if (parts.length === 2) { chips(); bar.appendChild(el("div", { class: "ptabs" }, tabs.map(function (t) { return t.button; }))); }

    var who = {};
    rows.forEach(function (r) {
      if (!r.speaker || r.section === "Participants") return;
      var s = who[r.speaker] = who[r.speaker] || { value: r.speaker, label: [r.speaker, r.role].filter(Boolean).join(", "), n: 0 };
      s.n += r.speech.length;
    });
    var speakers = Object.keys(who).map(function (k) { return who[k]; }).sort(function (a, b) { return b.n - a.n; });
    // the answer of the other source can spell a name another way or start the questions elsewhere: a choice that leaves nothing is let go
    if (speakers.length < 2 || !rows.some(function (r) { return r.speaker === keep.speaker && (!keep.part || r.section === keep.part); })) keep.speaker = "";
    if (speakers.length > 1) bar.appendChild(el("div", { class: "p" }, [el("label", null, "Speaker"), T.dropdown({
      value: keep.speaker || "", placeholder: "Everyone", options: [{ value: "", label: "Everyone" }].concat(speakers), width: 320,
      onChange: function (v) { keep.speaker = v || ""; keep.top = 0; draw(); } })]));

    var count = el("span", { class: "tr-count", role: "status" });
    function on(i) { at = keep.hit = i; hits[i].classList.add("on"); count.textContent = (i + 1) + " of " + hits.length; }
    function step(by) {
      if (!hits.length) return;
      if (at >= 0) hits[at].classList.remove("on");
      at = at < 0 && by < 0 ? hits.length - 1 : (at + by + hits.length) % hits.length;
      on(at);
      list.scrollTop += hits[at].getBoundingClientRect().top - list.getBoundingClientRect().top - list.clientHeight / 3;   // the list only, never the page
    }
    var find = el("input", { type: "search", class: "w-filter tr-find", placeholder: "Search this call", "aria-label": "Search this call", value: keep.q || "",
      oninput: T.debounce(function () { if (!find.isConnected || keep.q === find.value) return; keep.q = find.value; draw(); step(1); }, 160),
      onkeydown: function (e) {
        if (e.key !== "Enter") return;
        e.preventDefault();
        if (keep.q !== find.value) { keep.q = find.value; draw(); step(1); } else step(e.shiftKey ? -1 : 1);
      } });
    var prev = el("button", { type: "button", class: "icon-btn", title: "Previous match (Shift+Enter)", icon: "up", onclick: function () { step(-1); } });
    var next = el("button", { type: "button", class: "icon-btn", title: "Next match (Enter)", icon: "down", onclick: function () { step(1); } });
    if (rows.length) bar.appendChild(el("div", { class: "tr-search" }, [find, prev, next, count]));

    bar.appendChild(el("span", { class: "tr-end" }, [
      call.from ? el("span", { class: "stmt-std tr-src", title: call.from === "yahoo" ? "Transcript by Quartr, from Yahoo Finance" : "Transcript from the DefeatBeta archive: speakers only, no roles or times" },
        call.from === "yahoo" ? "Yahoo / Quartr" : "DefeatBeta") : null,
      T.transcriptLinks(opts.symbol, env.listen)]));

    /** The words as text nodes, each match in a <mark>. */
    function words(text, rx) {
      var p = el("p"), from = 0, m;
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
    function draw() {
      var rx = pattern(keep.q), turn = null, last = null, section = null, box = null;
      hits = []; at = -1; keep.hit = null;
      list.textContent = "";
      shown = rows.filter(function (r) { return (!keep.part || r.section === keep.part) && (!keep.speaker || r.speaker === keep.speaker); });
      shown.forEach(function (r) {
        if (r.section && r.section !== section) { list.appendChild(el("h4", null, r.section === "Q&A" ? "Questions and answers" : r.section)); turn = null; }
        section = r.section;
        if (r.turn !== turn) {
          var about = [r.role, r.company].filter(Boolean).join(" · ");
          box = el("div", { class: "tr-turn" }, el("div", { class: "tr-who" }, [el("b", null, r.speaker || "Speaker not named"), about ? el("span", null, about) : null,
            r.at ? el("time", { title: "Time in the call" }, r.at) : null]));
          list.appendChild(box);
        }
        turn = r.turn; last = r;
        box.appendChild(words(r.speech, rx));
      });
      if (!last) list.appendChild(el("div", { class: "msg center" }, el("span", null, rows.length ? "Nobody by that name speaks in this part." : (env.notes || [])[0] || "No text of this call.")));
      count.textContent = !rx ? "" : hits.length ? hits.length + (hits.length === 1 ? " match" : " matches") : "No match";
      prev.disabled = next.disabled = !hits.length;
      list.scrollTop = keep.top || 0;
      var n = shown.length === rows.length ? "" : shown.length + " of " + rows.length + " paragraphs";
      if (opts.onCount) opts.onCount(n, rows.length + " paragraphs, " + speakers.length + " speakers");
    }
    list.addEventListener("scroll", function () { if (list.isConnected) keep.top = list.scrollTop; });

    var box = el("div", { class: "tr" }, [bar, rows.length ? note : null, list]);
    host.appendChild(box);
    var hit = keep.hit;
    draw();
    if (hit >= 0 && hits[hit]) on(hit);                                    // the passage the reader had found

    var FIELDS = ["turn", "section", "speaker", "role", "company", "at", "speech"];
    return {
      rows: function () { return shown; },
      empty: !rows.length,
      setCalls: function (e, same) {                        // same: e is about the call shown, perhaps under the other source's name for it
        var list = T.transcriptCalls(e), kept = !same || list.some(function (o) { return o.value === call.key; });
        picker.setOptions(list, (kept ? call : e.call || {}).key || "");
      },
      setNotes: function (e) {
        note.textContent = (e.notes || []).join(" ");
        if (!rows.length && JSON.stringify(e.notes) !== JSON.stringify(env.notes)) { env = e; draw(); }      // they are all there is to read
      },
      toCSV: function (sep) {
        var cols = FIELDS.filter(function (f) { return rows.some(function (r) { return r[f] != null; }); });
        return [cols].concat(shown.map(function (r) { return cols.map(function (f) { return r[f]; }); }))
          .map(function (r) { return r.map(function (v) { return T.csvCell(v == null ? "" : v, sep); }).join(sep); }).join("\r\n");
      },
      toText: function () {
        var out = [[env.company || opts.symbol, call.title, "earnings call", call.date].filter(Boolean).join(" ")], turn = null;
        shown.forEach(function (r) {
          if (r.turn !== turn) out.push("", [r.speaker || "Speaker not named", r.role, r.company].filter(Boolean).join(", ") + (r.at ? " [" + r.at + "]" : "") + ":");
          turn = r.turn;
          out.push(r.speech);
        });
        return out.join("\r\n");
      }
    };
  };
})(window.T);
