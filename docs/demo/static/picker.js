/*
 * The list under a box one types in: the search box at the top, Symbol, a watchlist, Add widget. What Enter may do is
 * decided by T.search.choice (search.js); this file only shows it and passes keys, the pointer and an input method on.
 */
(function (T) {
  "use strict";
  var el = T.el, count = 0;

  /** The usual row: what it is, its name, what it says or is set to, and where it leads. */
  T.pickRow = function (r, M) {
    var o = r.open || {};
    if (o.wide || o.lookup) {
      var state = M.wide && M.wide.state, from = o.from || "Yahoo Finance";
      if (state) return [el("span", { class: "tag" }, r.kind), el("span", { class: "gn" }, state === "asking" ? "Asking " + from + "…" : state === "done" ? "From " + from + " for “" + M.wide.q + "”" : from + " did not answer. Enter asks again.")];
    }
    var where = String(r.where || "").replace(/^→ /, "");
    return [el("span", { class: "tag" }, r.kind), el("span", { class: "gl" }, r.label), r.name ? el("span", { class: "gn" }, r.name) : null,
      r.about && r.about !== r.name ? el("span", { class: "ga" }, r.about) : null, el("span", { class: "gw" }, where === r.kind ? "" : where)];
  };
  function said(r) { return r.label + (r.name && r.name !== r.label ? " · " + r.name : ""); }
  /** What the next Enter does, in the line below the list. */
  T.pickFoot = function (M, does) {
    var row = M.all().filter(function (r) { return r.key === M.key; })[0];
    if (M.composing) return "";
    if (M.asking) return "Press Enter again: " + row.label;
    if (row && row.open && (row.open.wide || row.open.lookup)) return M.wide && M.wide.state === "asking" ? "You can go on typing." : M.wide && M.wide.state === "done" ? M.hint || "↓ goes to what it found." : "Enter sends this to " + (row.open.from || "Yahoo Finance") + ".";
    return (M.hint ? M.hint + " " : "") + (row ? "Enter " + (does || "opens") + " " + said(row).replace(/\.$/, "") + "." : M.all().length && !/pick/i.test(M.hint) ? "Choose with ↑ ↓, then Enter." : "");
  };

  /**
   * opts: find(text) -> { rows, first, hint, ask }; run(row): the one Enter or a click takes; wide(words) -> Promise of securities, for a row that asks
   * outside; list (a list that is already in the page, else a popover under the box) and foot; row(r, M) -> what a row shows; line(M) -> the line
   * below; name; width; focus: true shows the list as soon as the box has the focus; leave(): Escape.
   * Returns the choice, with close().
   */
  T.picker = function (input, opts) {
    var id = "pick" + (++count), own = !!opts.list, box = null, list = opts.list || null, foot = opts.foot || null, nodes = new Map(), at = null;
    var M = T.search.choice({ find: opts.find, change: draw });
    Object.entries({ role: "combobox", "aria-autocomplete": "list", "aria-expanded": "false", "aria-controls": id }).forEach(function (a) { input.setAttribute(a[0], a[1]); });
    function dress(node) {
      list = node; list.id = id; list.setAttribute("role", "listbox"); list.setAttribute("aria-label", opts.name || "Matches");
      list.classList.add("picks");
      list.addEventListener("mousemove", function (e) {
        var key = keyOf(e);
        if (!e.movementX && !e.movementY) return;        // the list moved under a pointer that rests
        if (key != null) M.point(key); else M.leave();
      });
      list.addEventListener("mouseleave", function () { M.leave(); });
      list.addEventListener("pointerdown", function (e) { var key = keyOf(e); if (key != null) M.press(key); });
      list.addEventListener("mousedown", function (e) { if (keyOf(e) != null) e.preventDefault(); });        // the box keeps the focus
      list.addEventListener("click", function (e) { var key = keyOf(e); if (key != null) take(M.tap(key, e)); });
    }
    function keyOf(e) { var n = e.target.closest && e.target.closest("[role=option]"); return n && list.contains(n) ? n.dataset.key : null; }
    if (own) dress(opts.list);
    function open() {
      list = null;
      foot = el("div", { class: "pop-foot" }, [el("span", { role: "status" })]);
      var node = el("div", { class: "goto-list" });
      dress(el("div", { class: "pop-list" }));
      node.append(list, foot);
      node.addEventListener("mousedown", function (e) { e.preventDefault(); });      // also its scrollbar and its last line leave the focus in the box
      nodes.clear();
      T.popover(input, node, { width: opts.width || 560, onEscape: gone, onClose: function () { if (box === node) { box = null; shut(); M.hide(); } } });
      box = node;
    }
    function shut() { input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); at = null; }
    function close() { var was = box; box = null; if (was) T.closePop(was); shut(); }
    function gone() { M.clear(); if (opts.leave) opts.leave(); }
    function draw() {
      if (!own) {
        if (!M.open || (!M.all().length && !M.hint)) { if (box) close(); return; }
        if (!box) open();
      }
      var rows = M.all(), kids = rows.map(function (r, i) {
        var had = nodes.get(r.key), sign = JSON.stringify([r.label, r.name, r.about, r.where, r.kind, r.open && (r.open.wide || r.open.lookup) ? M.wide : null]), node = had && had.sign === sign ? had.node : null;
        if (!node) {
          node = el("div", { class: opts.item || "opt", role: "option", id: id + "-" + (++count) }, (opts.row || T.pickRow)(r, M));
          node.dataset.key = r.key;
          if (r.open && r.open.wide) node.classList.add("part");
          nodes.set(r.key, { node: node, sign: sign });
        }
        node.classList.toggle("hl", r.key === M.key);
        node.setAttribute("aria-selected", String(r.key === M.key));
        return node;
      });
      // rows that stay keep their node: a finger that is down on one still lands on it
      var same = kids.length === list.children.length && kids.every(function (n, i) { return n === list.children[i]; });
      if (!same) list.replaceChildren.apply(list, kids);
      Array.from(nodes.keys()).forEach(function (k) { if (!rows.some(function (r) { return r.key === k; })) nodes.delete(k); });
      var on = kids.filter(function (n) { return n.dataset.key === M.key; })[0];
      if (on) input.setAttribute("aria-activedescendant", on.id); else input.removeAttribute("aria-activedescendant");
      input.setAttribute("aria-expanded", String(kids.length > 0));
      if (on && M.key !== at && !on.matches(":hover")) on.scrollIntoView({ block: "nearest" });
      if (!on && !same) list.scrollTop = 0;
      at = M.key;
      if (foot) (foot.querySelector("[role=status]") || foot).textContent = opts.line ? opts.line(M) : T.pickFoot(M);
      if (box) T.placePop(box);
    }
    function take(row) {
      if (!row) return;
      var o = row.open || {};
      if (!o.wide && !o.lookup) { close(); return opts.run(row); }
      var asked = M.ask();
      if (asked) opts.wide(o.lookup || asked.q).then(function (x) { M.answer(asked, T.search.found(x)); }, function () { M.answer(asked, null); });
    }
    input.addEventListener("input", function () { M.type(input.value); });
    input.addEventListener("compositionstart", function () { M.compose(true); });
    input.addEventListener("compositionend", function () { M.compose(false, input.value); });
    function back() { if (document.activeElement === input && (opts.focus || input.value.trim())) { M.show(); if (!M.open) M.type(input.value); } }
    if (!own) {
      input.addEventListener("focus", function () { if (opts.focus) back(); });
      input.addEventListener("click", function () { if (opts.focus) back(); else M.show(); });
      input.addEventListener("blur", function () { if (document.activeElement !== input) { M.clear(); close(); } });
      window.addEventListener("blur", away);
      window.addEventListener("resize", sized);
    }
    function away() { if (!live(away, "blur")) return; M.clear(); close(); }
    // a list has one place on the screen: after a resize it is put there again, with the same row chosen
    function sized() { if (live(sized, "resize") && document.activeElement === input) M.show(); }
    function live(fn, name) { if (input.isConnected) return true; window.removeEventListener(name, fn); return false; }
    input.addEventListener("keydown", function (e) {
      if (e.isComposing || e.keyCode === 229) return;                      // the key belongs to the input method
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        if (!M.open) back(); else M.move(e.key === "ArrowDown" ? 1 : -1);
        if (M.open) { e.preventDefault(); e.stopImmediatePropagation(); }
      } else if (e.key === "Enter") {
        if (!M.open && !input.value.trim()) return;
        e.preventDefault(); e.stopImmediatePropagation();
        if (!M.open) back(); else take(M.enter(e));                        // a list that is not on show has nothing for Enter: it shows first
      } else if (e.key === "Escape" && !own) { if (opts.leave) { e.preventDefault(); e.stopImmediatePropagation(); gone(); } }
    });
    M.end = function () { M.clear(); close(); };
    return M;
  };
})(window.T = window.T || {});
