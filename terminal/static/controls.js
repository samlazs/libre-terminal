/* Popovers, searchable dropdowns, menus, modals, toasts. */
(function (T) {
  "use strict";
  var el = T.el;
  var popStack = [];
  function topPop() { return popStack.length ? popStack[popStack.length - 1] : null; }
  function closeFrom(idx) {
    while (popStack.length > idx) {
      var p = popStack.pop();
      p.node.remove();
      if (p.onClose) p.onClose();
    }
    watchAnchor();
  }

  T.closePop = function (node) {
    if (node) {
      var idx = popStack.findIndex(function (p) { return p.node === node; });
      if (idx >= 0) closeFrom(idx);
      return;
    }
    closeFrom(0);
  };

  document.addEventListener("mousedown", function (e) {
    if (!popStack.length) return;
    var keep = -1;
    for (var i = popStack.length - 1; i >= 0; i--) {
      var p = popStack[i];
      if (p.node.contains(e.target) || (p.anchor && p.anchor.contains(e.target))) { keep = i; break; }
    }
    if (keep < popStack.length - 1) closeFrom(keep + 1);
  }, true);
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape" || !popStack.length) return;
    var p = topPop();
    var esc = p.onEscape, from = p.anchor, inside = p.node.contains(document.activeElement);
    closeFrom(popStack.length - 1);
    if (inside && from && from.isConnected) from.focus();                       // back to the button that opened it
    if (esc) esc();
    e.preventDefault();
    e.stopImmediatePropagation();
  }, true);
  window.addEventListener("resize", function () { T.closePop(); });
  // a popover is placed once under its anchor: it closes only when the page or an ancestor of its anchor scrolls,
  // never when a sibling card scroller or a list inside the popover scrolls (review D3 / D-S2)
  document.addEventListener("scroll", function (e) {
    if (!popStack.length) return;
    var t = e.target;
    for (var i = 0; i < popStack.length; i++) {
      var p = popStack[i];
      if (t && t.nodeType === 1 && p.node.contains(t)) return;
      if (t === document || t === document.documentElement || t === document.body ||
          (t && t.nodeType === 1 && p.anchor && t.contains(p.anchor))) {
        closeFrom(i);
        return;
      }
    }
  }, true);
  // The anchor check runs only while a popover is open and the page is visible, so a long
  // session keeps no timer running for nothing (P1-09).
  var anchorTimer = null;
  function anchorGone() {
    for (var i = 0; i < popStack.length; i++) {
      if (popStack[i].anchor && !popStack[i].anchor.isConnected) { closeFrom(i); return; }
    }
  }
  function watchAnchor() {
    var want = popStack.some(function (p) { return !!p.anchor; }) && !document.hidden;
    if (want && !anchorTimer) anchorTimer = setInterval(anchorGone, 400);
    else if (!want && anchorTimer) { clearInterval(anchorTimer); anchorTimer = null; }
  }
  document.addEventListener("visibilitychange", function () { if (!document.hidden) anchorGone(); watchAnchor(); });

  /** Show `node` as a popover under `anchor`. Keeps parent popovers when `anchor` lives inside one. */
  T.popover = function (anchor, node, opts) {
    var parentIdx = -1;
    for (var i = popStack.length - 1; i >= 0; i--) {
      if (popStack[i].node.contains(anchor)) { parentIdx = i; break; }
    }
    closeFrom(parentIdx + 1);
    opts = opts || {};
    node.classList.add("pop");
    if (opts.width) node.style.width = Math.min(opts.width, window.innerWidth - 16) + "px";
    document.getElementById("pop-root").appendChild(node);
    var r = anchor.getBoundingClientRect();
    var w = node.offsetWidth, h = node.offsetHeight;
    var left = Math.max(8, Math.min(r.left, window.innerWidth - w - 8));
    var top = r.bottom + 4;
    if (top + h > window.innerHeight - 8) top = Math.max(8, r.top - h - 4);
    node.style.left = left + "px"; node.style.top = top + "px";
    popStack.push({ node: node, anchor: anchor, onClose: opts.onClose, onEscape: opts.onEscape });
    watchAnchor();
    return node;
  };

  function normOpts(list) {
    return (list || []).map(function (o) {
      if (o != null && typeof o === "object") return { label: o.label == null ? String(o.value) : String(o.label), value: o.value, extra: o.extraInfo && o.extraInfo.description };
      return { label: String(o), value: o };
    });
  }

  /**
   * Searchable dropdown button.
   * cfg: { value, options: [] | () => Promise<[]>, multi, placeholder, allowFree, width, onChange(v) }
   */
  T.dropdown = function (cfg) {
    var value = cfg.value;
    var known = Array.isArray(cfg.options) ? normOpts(cfg.options) : null;
    var btn = el("button", { class: "dd-btn", type: "button" }), relist = null;

    function vals() { return value == null || value === "" ? [] : Array.isArray(value) ? value : cfg.multi ? String(value).split(",").filter(Boolean) : [value]; }
    function labelOf(v) {
      if (known) for (var i = 0; i < known.length; i++) if (String(known[i].value) === String(v)) return known[i].label;
      return cfg.said && String(v) === String(cfg.value) ? cfg.said : String(v);        // the name it was picked by, until the choices include it
    }
    function paint() {
      var v = vals();
      btn.classList.toggle("empty", !v.length);
      btn.textContent = !v.length ? (cfg.placeholder || "—") : v.length === 1 ? labelOf(v[0]) : labelOf(v[0]) + " +" + (v.length - 1);
      btn.title = v.map(labelOf).join(", ");
    }
    paint();
    // options fetched on demand: name the current value once they arrive (Congress committees showed "hsju00" until the
    // list was opened; review H2). Late, so it does not compete with the card's own data request.
    if (!known && typeof cfg.options === "function" && vals().length) {
      setTimeout(function () {
        if (known || !btn.isConnected) return;
        Promise.resolve().then(cfg.options).then(function (o) { if (!known && Array.isArray(o) && o.length) { known = normOpts(o); paint(); } }).catch(function () { /* the raw value stays */ });
      }, 1500);
    }

    function open() {
      var search = el("input", { type: "search", placeholder: cfg.allowFree ? "Search or type a value, Enter to apply…" : "Search…", autocomplete: "off" });
      var list = el("div", { class: "pop-list" });
      var foot = el("div", { class: "pop-foot" });
      var box = el("div", null, [search, list, foot]);
      var opts = known || [], hl = 0, shown = [];

      function commit(v) { value = v; paint(); if (cfg.onChange) cfg.onChange(v); }
      function pick(o) {
        if (cfg.multi) {
          var cur = vals().map(String), s = String(o.value), i = cur.indexOf(s);
          if (i >= 0) cur.splice(i, 1); else cur.push(s);
          commit(cur);
          draw();
        } else { commit(o.value); T.closePop(box); }
      }
      function draw() {
        var q = search.value.trim().toLowerCase(), cur = vals().map(String);
        var terms = q ? q.split(/\s+/) : [];
        shown = [];
        for (var i = 0; i < opts.length && shown.length < 200; i++) {
          var hay = (opts[i].label + " " + opts[i].value).toLowerCase();
          if (terms.every(function (t) { return hay.indexOf(t) >= 0; })) shown.push(opts[i]);
        }
        // exact value matches first
        if (q) shown.sort(function (a, b) { return (String(b.value).toLowerCase() === q) - (String(a.value).toLowerCase() === q); });
        list.textContent = "";
        if (hl >= shown.length) hl = 0;
        shown.forEach(function (o, i) {
          var on = cur.indexOf(String(o.value)) >= 0;
          var row = el("div", { class: "opt" + (on ? " sel" : "") + (i === hl ? " hl" : ""), title: o.extra || o.label }, [cfg.multi ? el("span", { class: "ck" }, on ? "✓" : "") : null, o.label]);
          row.addEventListener("mousedown", function (e) { e.preventDefault(); pick(o); });
          list.appendChild(row);
        });
        var total = opts.length;
        foot.textContent = "";
        foot.appendChild(el("span", null, loading ? "Loading options…" : err ? err : !total ? "No options" + (cfg.allowFree ? " — type a value and press Enter" : "") : shown.length + (shown.length < total ? " of " + total : "") + " options"));
        if (vals().length) {
          var clr = el("a", { href: "#", style: { marginLeft: "auto" } }, "Clear");
          clr.addEventListener("mousedown", function (e) { e.preventDefault(); commit(cfg.multi ? [] : null); if (!cfg.multi) T.closePop(box); else draw(); });
          foot.appendChild(clr);
        }
      }
      var loading = false, err = "";
      relist = function () {                          // other choices while the list is open: the search and the line marked stay
        if (!box.isConnected) return;
        var on = shown[hl];
        opts = known; draw();
        hl = Math.max(0, shown.findIndex(function (o) { return on && o.value === on.value; })); draw();
      };
      search.addEventListener("input", function () { hl = 0; draw(); });
      search.addEventListener("keydown", function (e) {
        if (e.key === "ArrowDown") { hl = Math.min(hl + 1, shown.length - 1); draw(); e.preventDefault(); }
        else if (e.key === "ArrowUp") { hl = Math.max(hl - 1, 0); draw(); e.preventDefault(); }
        else if (e.key === "Enter") {
          e.preventDefault();
          var q = search.value.trim();
          var exact = shown.filter(function (o) { return String(o.value).toLowerCase() === q.toLowerCase(); })[0];
          if (exact) pick(exact);
          else if (cfg.allowFree && q && (!shown.length || e.ctrlKey || !known || !known.length)) {
            if (cfg.multi) { var cur = vals().map(String); q.split(",").forEach(function (p) { p = p.trim(); if (p && cur.indexOf(p) < 0) cur.push(p); }); commit(cur); search.value = ""; draw(); }
            else { commit(q); T.closePop(box); }
          } else if (shown[hl]) pick(shown[hl]);
          else if (cfg.allowFree && q) { commit(cfg.multi ? vals().concat([q]) : q); if (!cfg.multi) T.closePop(box); }
        }
      });
      T.popover(btn, box, { width: cfg.width || 320 });
      draw();
      search.focus();
      if (typeof cfg.options === "function") {
        loading = true; draw();
        Promise.resolve().then(cfg.options).then(function (res) { known = opts = normOpts(res); loading = false; paint(); if (document.body.contains(box)) draw(); })
          .catch(function (e) { loading = false; err = "Could not load options: " + T.userText(e); if (document.body.contains(box)) draw(); });
      }
    }
    btn.addEventListener("click", function () {
      var cur = popStack.findIndex(function (p) { return p.anchor === btn; });
      if (cur >= 0) closeFrom(cur); else open();
    });
    btn.setValue = function (v) { value = v; paint(); };
    btn.setOptions = function (list, v) { known = normOpts(list); value = v; paint(); if (relist) relist(); };
    return btn;
  };

  /** items: [{label, onClick, danger} | "sep"] */
  T.menu = function (anchor, items) {
    var box = el("div", { class: "menu" });
    var list = el("div", { class: "pop-list", style: { padding: "4px" } });
    items.forEach(function (it) {
      if (!it) return;
      if (it === "sep") { list.appendChild(el("div", { class: "sep" })); return; }
      var row = el("div", { class: "opt", role: "menuitem", tabindex: "0" }, it.label);
      if (it.danger) row.style.color = "var(--down)";
      row.addEventListener("click", function () {
        var keys = document.activeElement === row && row.matches(":focus-visible");
        T.closePop();
        if (keys && anchor && anchor.isConnected) anchor.focus();               // a menu it opens in turn goes on from the keyboard
        it.onClick();
      });
      list.appendChild(row);
    });
    list.setAttribute("role", "menu");
    list.addEventListener("keydown", function (e) {
      var rows = [].slice.call(list.querySelectorAll(".opt")), i = rows.indexOf(document.activeElement);
      if (i < 0) return;
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); rows[i].click(); }
      else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); rows[(i + (e.key === "ArrowDown" ? 1 : rows.length - 1)) % rows.length].focus(); }
    });
    box.appendChild(list);
    var keyed = anchor && anchor.matches && anchor.matches(":focus-visible");          // opened from the keyboard: go on from there
    T.popover(anchor, box, { width: 230 });
    if (keyed && list.querySelector(".opt")) list.querySelector(".opt").focus();
  };

  // open modals, newest last: Escape closes only the one on top (a dialog over the watchlist editor used to close both)
  var modals = [];
  T.modal = function (node, onClose) {
    var bg = el("div", { class: "modal-bg" }, node);
    modals.push(bg);
    function close() {
      bg.remove(); document.removeEventListener("keydown", key, true);
      var i = modals.indexOf(bg); if (i >= 0) modals.splice(i, 1);
      if (onClose) onClose();
    }
    function key(e) {
      if (e.key !== "Escape" || popStack.length || e.defaultPrevented || modals[modals.length - 1] !== bg) return;
      if (e.target && e.target.closest && e.target.closest("[data-own-esc]")) return;     // a field that cancels itself on Escape
      e.stopPropagation(); e.preventDefault(); close();
    }
    bg.addEventListener("mousedown", function (e) { if (e.target === bg) close(); });
    document.addEventListener("keydown", key, true);
    document.getElementById("modal-root").appendChild(bg);
    return { close: close, el: bg };
  };

  var toastT;
  T.toast = function (msg) {
    var old = document.querySelector(".toast"); if (old) old.remove();
    var t = el("div", { class: "toast" }, msg);
    document.body.appendChild(t);
    clearTimeout(toastT);
    toastT = setTimeout(function () { t.remove(); }, 2600);
  };

  T.download = function (name, text, mime) {
    // a byte-order mark lets Excel open UTF-8 CSV files (accents, €, ×) correctly
    var body = /csv/.test(mime || "") ? "﻿" + text : text;
    var a = el("a", { href: URL.createObjectURL(new Blob([body], { type: mime || "text/plain" })), download: name });
    document.body.appendChild(a); a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 500);
  };
  T.downloadURL = function (name, url) {
    var a = el("a", { href: url, download: name });
    document.body.appendChild(a); a.click();
    setTimeout(function () { a.remove(); }, 500);
  };
  /** Copy text to the clipboard; tab-separated text pastes into Excel or Sheets as cells. */
  T.copyText = function (text, what) {
    function ok() { T.toast((what || "Text") + " copied to the clipboard"); }
    function fallback() {
      var ta = el("textarea", { style: { position: "fixed", left: "-9999px", top: "0" } });
      ta.value = text; document.body.appendChild(ta); ta.select();
      var done = false;
      try { done = document.execCommand("copy"); } catch (e) { /* ignore */ }
      ta.remove();
      if (done) ok(); else T.toast("Copy failed: the browser refused clipboard access");
    }
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(ok, fallback);
    else fallback();
  };
  /** A safe file name from a card title. */
  T.fileName = function (title, ext) {
    var d = new Date(), day = d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
    return (String(title || "data").replace(/[^\w\-. ]+/g, " ").replace(/\s+/g, "_").replace(/^_+|_+$/g, "").slice(0, 80) || "data") + "_" + day + "." + ext;
  };
})(window.T);
