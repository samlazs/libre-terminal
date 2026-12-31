/* Evidence belongs to a single answer. Keep source offsets, rows and links together
   through Markdown rendering, desk changes and plain-text export. */
(function (T) {
  "use strict";
  var el = T.el;
  var states = {
    "Named": "named", "Calculated": "calc", "Unclear": "unclear", "Conflict": "conflict", "Not found": "missing"
  };
  var reasons = {
    uncited: "The AI did not cite a cell for this number.", amount: "The amount differs from the cited cell.",
    sign: "The signs differ.", scale: "The scales differ.", scope: "The reporting scope differs.",
    period: "The periods differ.", entity: "The subjects differ.", metric: "The items differ.",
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
  function display(s) {
    return String(s || "").replace(/_/g, " ").replace(/^./, function (ch) { return ch.toUpperCase(); });
  }
  function sourceLine(c) {
    var ctx = c.context || {}, dims = c.dimensions || {};
    var period = String(c.period || "").replace(/^Q([1-4]) /, "quarter $1, ").replace(/\bFY(\d{4})/, "fiscal year $1")
      .replace(/^LTM to /, "12 months to ");
    if (period && period === c.date && c.date_kind && c.date_kind !== "Date") period = c.date_kind.toLowerCase() + " " + period;
    var name = ctx.name || c.entity, heading = c.heading || display(c.label || c.field);
    var parts = [name, (dims.name || dims.symbol || dims.pair) && c.entity, dims.segment, dims.insider, dims.kind,
      dims.security, dims.held_as, dims.maturity, dims.days && dims.days + " days", dims.period, period, heading, c.scope, c.basis];
    // Express the source amount in readable units without copying the answer's rounding.
    var n = c.value * c.scale, size = Math.abs(n);
    var scale = size >= 1e12 ? 1e12 : size >= 1e9 ? 1e9 : size >= 1e6 ? 1e6 : 1;
    var amount = Number.isFinite(n) ? value({ value: Number((n / scale).toPrecision(15)), scale: scale, unit: c.unit }) : value(c);
    return joined(parts.concat([amount, c.stale && "Stale"]));
  }
  // Keep the hint outside scrolling cards and the copyable answer.
  var hint;
  function hideHint() {
    if (hint) hint.remove();
    hint = null;
    window.removeEventListener("scroll", hideHint, true);
    window.removeEventListener("resize", hideHint);
  }
  function showHint(button, text) {
    hideHint();
    var rect = button.getBoundingClientRect();
    hint = el("div", { class: "ai-cell-hint", "aria-hidden": "true" }, text);
    document.body.appendChild(hint);
    hint.style.left = Math.max(8, Math.min(innerWidth - hint.offsetWidth - 8, rect.left)) + "px";
    hint.style.top = (rect.top > hint.offsetHeight + 12 ? rect.top - hint.offsetHeight - 6 : rect.bottom + 6) + "px";
    window.addEventListener("scroll", hideHint, true);
    window.addEventListener("resize", hideHint);
  }
  function fields(c, internal) {
    var ctx = c.context || {}, rows = [], dims = c.dimensions || {};
    if (c.issue === "excerpt") return [["Text only", c.field], ["Reference", c.id]];
    function add(label, values) {
      if (values.some(Boolean)) rows.push([label, joined(values)]);
    }
    add("Subject", [ctx.name, c.entity]);
    if (c.period !== c.date) add("Period", [c.period]);
    add(c.date_kind || "Period end", [c.date || ctx.period_ending || ctx.date]);
    add("Filed", [ctx.filing_date]);
    add("Price date", [ctx.price_date]);
    add("Basis", [c.basis, c.scope, ctx.accounting_standard, c.sign]);
    Object.keys(dims).forEach(function (k) {
      if ([c.basis, c.entity, c.period].indexOf(dims[k]) === -1) add(display(k), [dims[k]]);
    });
    add("Data as of", [c.as_of, c.stale && "Stale"]);
    add("Currency", [ctx.reported_currency && "Reported in " + ctx.reported_currency,
      ctx.presentation_currency && "Shown in " + ctx.presentation_currency]);
    if (c.dataset != null && Number.isInteger(c.row)) {
      var table = { financials: "Financial statements", holders_13f: "13F holders", yield_curve_table: "Yield curve",
        capital_alloc: "Capital allocation", calc: "Calculation", sec_ftd: "Failures to deliver" };
      add("Row", [table[c.view] || display(c.view) || "Source table", "row " + (c.row + 1), c.heading || display(c.label || c.field)]);
      if (internal) add("Cell", [c.dataset, String(c.row + 1), c.field]);
    }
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
  function describe(f, safe, visit, internal) {
    function row(c, label, shared) {
      var name = joined([label, c.heading || display(c.label || c.field)]);
      var all = fields(c, internal);
      var rows = all.filter(function (r) { return !shared || shared[r[0]] !== r[1]; });
      visit(name, value(c), rows, sources(c, safe), c.expression);
      var common = Object.fromEntries(all);
      Object.keys(c.inputs || {}).forEach(function (key) { row(c.inputs[key], internal ? key : "", common); });
    }
    if (f.fact) row(f.fact);
    else (f.candidates || []).forEach(function (c, i) { row(c, "Possible match " + (i + 1)); });
  }
  function citation(f, safe) {
    var lines = [joined([f.raw, f.state, reason(f)])];
    describe(f, safe, function (name, amount, rows, links, expression) {
      lines.push([name, amount, expression].filter(Boolean).concat(rows.map(function (r) { return r.join(" "); }),
        links.map(function (s) { return s.filter(Boolean).join(" "); })).join(" · "));
    }, true);
    return lines.join("\n");
  }
  function open(figures, index, safe, copy) {
    var rail = document.activeElement.closest(".ai-chat");
    var modal, count = el("span", { class: "muted small" }), body = el("div", { class: "ai-proof-body", "aria-live": "polite" });
    function move(by) {
      index = (index + by + figures.length) % figures.length;
      var f = figures[index];
      count.textContent = (index + 1) + " of " + figures.length;
      body.replaceChildren();
      if (f.fact) body.appendChild(el("strong", { class: "ai-source-line" }, sourceLine(f.fact)));
      if (f.state !== "Named") body.appendChild(el("div", { class: "ai-proof-head" },
        [el("strong", null, f.raw), el("span", { class: states[f.state] }, f.state)]));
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
      el("div", { class: "modal-acts" }, [el("span", { class: "muted small" }, "Source data shown to the AI."),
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
    var last = 0, uncited = 0;
    var figures = rows.map(function (f) {
      return f && f.state === "Matched to source" ? Object.assign({}, f, { state: "Named" }) : f;
    }).filter(function (f) {
      if (f && (f.state === "Uncited" || (f.why || []).includes("uncited"))) { uncited++; return false; }
      if (!f || !Object.hasOwn(states, f.state) || !f.raw || !Number.isInteger(f.start) || f.start < last ||
          !Number.isInteger(f.end) || f.end > text.length || text.slice(f.start, f.end) !== f.raw) return false;
      last = f.end;
      return true;
    });
    function show(i) { open(figures, i, safe, copy); }
    function mark(i, str) {
      var f = figures[i], c = f.fact;
      var label = joined([f.state !== "Named" && f.state, c && sourceLine(c), reason(f)]);
      function reveal() { showHint(this, label); }
      return el("button", { class: "ai-figure " + states[f.state], type: "button", "aria-haspopup": "dialog",
        "aria-label": joined([f.raw, label]), onmouseenter: reveal, onfocus: reveal, onmouseleave: hideHint, onblur: hideHint,
        onkeydown: function (e) { if (e.key === "Escape") hideHint(); }, onclick: function () { hideHint(); show(i); } }, str);
    }
    var summary = el("div", { class: "ai-proof-summary" });
    var problems = ["Conflict", "Not found", "Unclear"], counts = [];
    problems.forEach(function (state) {
      var n = figures.filter(function (f) { return f.state === state; }).length;
      if (n) counts.push(n + " " + state.toLowerCase() + (state === "Conflict" && n > 1 ? "s" : ""));
    });
    if (figures.length && (counts.length || !uncited)) {
      var first = problems.find(function (state) { return figures.some(function (f) { return f.state === state; }); });
      var total = figures.length + (figures.length === 1 ? " figure" : " figures");
      summary.appendChild(el("button", { type: "button", onclick: function () {
        show(first ? figures.findIndex(function (f) { return f.state === first; }) : 0);
      } }, counts.length ? counts.join(", ") + " of " + total : total + " with sources"));
    }
    if (uncited) summary.appendChild(el("span", null, uncited + (uncited === 1 ? " figure" : " figures") + " without a source"));
    if (figures.length + uncited !== rows.length) summary.appendChild(el("span", null, "Some figure evidence is unavailable."));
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
