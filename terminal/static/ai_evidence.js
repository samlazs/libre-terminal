/* Evidence belongs to a single answer. Keep source offsets, rows and links together
   through Markdown rendering, desk changes and plain-text export. */
(function (T) {
  "use strict";
  var el = T.el;
  var states = {
    "Matched to source": "match", "Calculated": "calc", "Unclear": "unclear", "Conflict": "conflict", "Not found": "missing"
  };
  var reasons = {
    sign: "The signs differ.", scale: "The scales differ.", scope: "The reporting scope differs.",
    period: "The periods differ.", entity: "The companies differ.", metric: "The items differ.",
    currency: "The currencies differ.", unit: "The units differ.", absent: "No matching figure in the data shown to the AI.",
    excerpt: "The figure appears in text without a supporting data row.",
    ambiguous: "The data does not identify one clear match.", typed: "A typed value has no source row.",
    formula: "The calculation could not be traced to its inputs.", context: "The wording is ambiguous.",
    identity: "The row lacks enough detail to identify a match.", transformation: "The conversion could not be traced."
  };
  function reason(f) {
    return (f.why || []).map(function (k) { return reasons[k]; }).filter(Boolean).join(" ");
  }
  function value(c) {
    if (c.issue === "excerpt") return c.raw;
    var amount = typeof c.value === "number" ? c.value.toLocaleString("en-US", { maximumSignificantDigits: 17 }) : c.value;
    var scale = { 1: "", 1000: "thousand", 1000000: "million", 1000000000: "billion", 1000000000000: "trillion" };
    var size = scale[c.scale] == null && c.scale ? "× " + c.scale : scale[c.scale];
    return [amount, size, c.unit || "(unit unavailable)"].filter(function (v) { return v !== "" && v != null; }).join(" ");
  }
  function joined(items) {
    return items.filter(function (x, i) { return x && items.indexOf(x) === i; }).join(" · ") || "Unavailable";
  }
  function fields(c) {
    var ctx = c.context || {}, rows = [];
    if (c.issue === "excerpt") return [["Text only", c.field], ["Reference", c.id]];
    rows.push(["Company", joined([ctx.name, c.entity])], ["Period", joined([c.period, ctx.period_ending, ctx.date])],
      ["Basis", joined([c.basis, c.scope, ctx.accounting_standard, ctx.segment])],
      ["As of", joined([c.as_of, ctx.as_of, c.stale && "Stale"])]);
    if (ctx.reported_currency || ctx.presentation_currency) rows.push(["Currency", joined([
      ctx.reported_currency && "Reported in " + ctx.reported_currency, ctx.presentation_currency && "Shown in " + ctx.presentation_currency])]);
    if (c.dataset != null && Number.isInteger(c.row)) rows.push(["Row", joined([c.dataset, String(c.row + 1), c.field])]);
    return rows;
  }
  function sources(c, safe) {
    var out = [], filing = safe(c.filing_url);
    if (filing) out.push(["Open filing", filing]);
    (c.sources || []).forEach(function (s) {
      if (!s) return;
      var url = safe(s.url, [s.url]);
      out.push([typeof s === "string" ? s : joined([s.name || s.source, s.detail]), url === filing ? null : url]);
    });
    return out;
  }
  function describe(f, safe, visit) {
    function row(c, label) {
      var name = joined([label, c.label || c.field]);
      visit(name, value(c), fields(c), sources(c, safe), c.expression);
      Object.keys(c.inputs || {}).forEach(function (key) { row(c.inputs[key], key); });
    }
    if (f.fact) row(f.fact);
    else (f.candidates || []).forEach(function (c, i) { row(c, "Possible match " + (i + 1)); });
  }
  function citation(f, safe) {
    var lines = [joined([f.raw, f.state, reason(f)])];
    describe(f, safe, function (name, amount, rows, links, expression) {
      lines.push([name, amount, expression].filter(Boolean).concat(rows.map(function (r) { return r.join(" "); }),
        links.map(function (s) { return s.filter(Boolean).join(" "); })).join(" · "));
    });
    return lines.join("\n");
  }
  function open(figures, index, safe, copy) {
    var rail = document.activeElement.closest(".ai-chat");
    var modal, count = el("span", { class: "muted small" }), body = el("div", { class: "ai-proof-body", "aria-live": "polite" });
    function move(by) {
      index = (index + by + figures.length) % figures.length;
      var f = figures[index];
      count.textContent = (index + 1) + " of " + figures.length;
      body.replaceChildren(el("div", { class: "ai-proof-head" }, [el("strong", null, f.raw), el("span", { class: states[f.state] }, f.state)]));
      if (reason(f)) body.appendChild(el("div", { class: "ai-proof-note" }, reason(f)));
      describe(f, safe, function (name, amount, rows, links, expression) {
        var section = el("section", null, el("div", { class: "ai-proof-head" }, [el("b", null, name), el("b", null, amount)]));
        if (expression) section.appendChild(el("code", null, expression));
        var details = el("dl");
        rows.forEach(function (r) { details.append(el("dt", null, r[0]), el("dd", null, r[1])); });
        section.appendChild(details);
        var refs = el("div", { class: "ai-proof-links" });
        links.forEach(function (s) {
          refs.appendChild(s[1] ? el("a", { href: s[1], target: "_blank", rel: "noopener noreferrer" }, s[0] + " ↗") : el("span", null, s[0]));
        });
        if (!expression && !refs.querySelector("a")) refs.appendChild(el("span", { class: "muted" }, "Source link unavailable"));
        if (refs.childElementCount) section.appendChild(refs);
        body.appendChild(section);
      });
      body.scrollTop = 0;
    }
    function button(label, by) {
      return el("button", { type: "button", class: "btn", disabled: figures.length < 2, onclick: function () { move(by); } }, label);
    }
    var box = el("div", { class: "modal ai-evidence" }, [
      T.modalTitle("Figure evidence", function () { modal.close(); }, [button("Previous", -1), count, button("Next", 1)]), body,
      el("div", { class: "modal-acts" }, [el("span", { class: "muted small" }, "Compared with data shown to the AI."),
        el("button", { type: "button", class: "btn", onclick: function () { copy(citation(figures[index], safe), this, "Source"); } }, "Copy details")])
    ]);
    box.addEventListener("keydown", function (e) {
      if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || !/^Arrow(Left|Right)$/.test(e.key)) return;
      e.preventDefault(); e.stopPropagation(); move(e.key === "ArrowRight" ? 1 : -1);
    });
    move(0);
    modal = T.modal(box, null, "Figure evidence");
    if (rail && rail.getBoundingClientRect().left > box.offsetWidth + 32) {
      modal.el.classList.add("ai-beside");
      modal.el.style.setProperty("--chat-edge", (innerWidth - rail.getBoundingClientRect().left) + "px");
    }
  }
  T.aiEvidence = function (text, rows, safe, copy) {
    var last = 0;
    var figures = rows.filter(function (f) {
      if (!f || !Object.hasOwn(states, f.state) || !f.raw || !Number.isInteger(f.start) || f.start < last ||
          !Number.isInteger(f.end) || f.end > text.length || text.slice(f.start, f.end) !== f.raw) return false;
      last = f.end;
      return true;
    });
    function show(i) { open(figures, i, safe, copy); }
    function mark(i, str) {
      var f = figures[i], label = f.raw + ", " + f.state;
      return el("button", { class: "ai-figure " + states[f.state], type: "button", "aria-haspopup": "dialog",
        "aria-label": label, title: f.state, onclick: function () { show(i); } }, str);
    }
    var summary = el("div", { class: "ai-proof-summary" });
    Object.keys(states).forEach(function (state) {
      var n = figures.filter(function (f) { return f.state === state; }).length;
      if (n) summary.appendChild(el("button", { type: "button", class: states[state], onclick: function () {
        show(figures.findIndex(function (f) { return f.state === state; }));
      } }, n + " " + (state === "Matched to source" ? "matched" : state.toLowerCase())));
    });
    if (figures.length !== rows.length) summary.appendChild(el("span", null, "Some figure evidence is unavailable."));
    return { ranges: figures.map(function (f, i) { return [f.start, f.end, i]; }), mark: mark, raws: [],
      summary: summary.childElementCount ? summary : null,
      cited: function () {
        var end = 0, parts = [], notes = [];
        figures.forEach(function (f, i) {
          var ref = "[" + (i + 1) + "]";
          parts.push(text.slice(end, f.end), ref);
          end = f.end;
          notes.push(ref + " " + citation(f, safe));
        });
        parts.push(text.slice(end));
        return parts.join("") + (notes.length ? "\n\nFigure evidence\n" + notes.join("\n") : "");
      } };
  };
})(window.T);
