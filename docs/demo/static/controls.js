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

  /** Is a menu or a list open that belongs to something in `node`? */
  T.popFrom = function (node) { return popStack.some(function (p) { return !!p.anchor && node.contains(p.anchor); }); };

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
    place(anchor, node);
    popStack.push({ node: node, anchor: anchor, onClose: opts.onClose, onEscape: opts.onEscape });
    watchAnchor();
    return node;
  };
  /** Its content changed: the same place under its anchor, or above it, with the room there is now. */
  T.placePop = function (node) {
    var p = popStack.filter(function (x) { return x.node === node; })[0];
    if (p && p.anchor && p.anchor.isConnected) place(p.anchor, node);
  };
  function place(anchor, node) {
    node.style.maxHeight = node.style.overflowY = "";
    var r = anchor.getBoundingClientRect();
    var w = node.offsetWidth, h = node.offsetHeight;
    var left = Math.max(8, Math.min(r.left, window.innerWidth - w - 8));
    // under its anchor, or above it where there is more room; never over it: on a short screen the list scrolls instead
    var top = r.bottom + 4, below = window.innerHeight - 8 - top, above = r.top - 4 - 8;
    if (h > below) {
      var room = Math.max(below, above);
      if (h > room && room >= 60) { node.style.maxHeight = room + "px"; if (!node.querySelector("[role=listbox]")) node.style.overflowY = "auto"; h = room; }
      if (above > below || h > below) top = Math.max(8, r.top - h - 4);
    }
    node.style.left = left + "px"; node.style.top = top + "px";
  }

  function normOpts(list) {
    return (list || []).map(function (o) {
      if (o != null && typeof o === "object") return { label: o.label == null ? String(o.value) : String(o.label), value: o.value, extra: o.extraInfo && o.extraInfo.description };
      return { label: (/_|^(all|any)$/.test(o) && T.sayWord && T.sayWord(o)) || String(o), value: o };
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
      if (cfg.said && String(v) === String(cfg.value)) return cfg.said;
      return /^https?:/.test(v) ? "Document" : (/_|^(all|any)$/.test(v) && T.sayWord && T.sayWord(v)) || String(v);        // the name it was picked by, until the choices include it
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
          var row = el("div", { class: "opt" + (on ? " sel" : "") + (i === hl ? " hl" : ""), title: o.extra || o.label }, [cfg.multi ? el("span", { class: "ck" }, on ? T.icon("check") : null) : null, o.label]);
          row.addEventListener("mousedown", function (e) { e.preventDefault(); pick(o); });
          list.appendChild(row);
        });
        var total = opts.length;
        foot.textContent = "";
        foot.appendChild(el("span", null, loading ? "Loading options…" : err ? err : !total ? "No options" + (cfg.allowFree ? " — type a value and press Enter" : "") : shown.length + (shown.length < total ? " of " + total : "") + " options"));
        if (vals().length && !cfg.always) {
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

  /** items: [{label, onClick, danger, on} | "sep"]. on: true or false for a choice; the menu then keeps a column for the mark. */
  T.menu = function (anchor, items) {
    var box = el("div", { class: "menu" });
    var list = el("div", { class: "pop-list", style: { padding: "4px" } });
    var marks = items.some(function (it) { return it && it.on != null; });
    items.forEach(function (it) {
      if (!it) return;
      if (it === "sep") { if (list.lastChild && !list.lastChild.classList.contains("sep")) list.appendChild(el("div", { class: "sep" })); return; }
      var row = el("div", { class: "opt", role: it.on == null ? "menuitem" : "menuitemcheckbox", "aria-checked": it.on == null ? null : String(!!it.on), tabindex: "0" },
        [marks ? el("span", { class: "ck" }, it.on ? T.icon("check") : null) : null, it.label]);
      if (it.danger) row.style.color = "var(--down)";
      row.addEventListener("click", function () {
        var here = box.contains(document.activeElement);
        T.closePop();
        if (here && anchor && anchor.isConnected) anchor.focus({ preventScroll: true });      // what it opens goes on from here, and comes back here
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

  // ---------- the keyboard inside a dialog ----------
  // Open dialogs, newest last. Only the newest answers: what lies behind it is inert, Tab goes round inside it, and
  // closing it gives the focus back to what opened it.
  var layers = [], dialogId = 0;
  var FOCUSABLE = 'a[href], button, input, select, textarea, summary, iframe, [contenteditable="true"], [tabindex]';
  function focusables(node) {
    return [].filter.call(node.querySelectorAll(FOCUSABLE), function (x) {
      return !x.disabled && x.tabIndex >= 0 && x.type !== "hidden" && x.getClientRects().length > 0 && !x.closest("[inert]");
    });
  }
  function topLayer() { return layers[layers.length - 1]; }
  /** Everything but the newest dialog and the popovers it opens is out of reach; an element made inert by others is left as it is. */
  function setInert() {
    layers.forEach(function (l) { l.off.forEach(function (x) { x.inert = false; }); l.off = []; });
    var top = topLayer();
    if (!top) return;
    var root = document.getElementById("modal-root"), behind = [].slice.call(document.body.children);
    if (root && root.contains(top.node)) behind = behind.concat([].slice.call(root.children));
    behind.forEach(function (x) {
      if (x.inert || x.id === "pop-root" || x.contains(top.node) || /^(SCRIPT|STYLE)$/.test(x.tagName) || x.classList.contains("toast")) return;
      x.inert = true; top.off.push(x);
    });
  }
  function nameOf(b) { return b.getAttribute("aria-label") || b.textContent; }
  /** What to give the focus back to: the element itself, else the one that replaced it (a card draws its buttons again). */
  function remember(node) {
    if (!node || node === document.body) return function () { return null; };
    var card = node.closest(".w"), uid = card && card.dataset.uid, id = node.id, label = nameOf(node);
    return function () {
      if (node.isConnected && !node.closest("[inert]") && node.getClientRects().length) return node;
      if (id) return document.getElementById(id);
      var now = uid && [].filter.call(document.querySelectorAll(".w"), function (w) { return w.dataset.uid === uid; })[0];
      return now ? [].filter.call(now.querySelectorAll("button"), function (b) { return nameOf(b) === label && b.getClientRects().length; })[0] : null;
    };
  }
  /**
   * Make a node a modal dialog for the keyboard and for assistive technology. name: what it is called (default: its first
   * heading). Returns the function that ends it.
   */
  T.trapFocus = function (node, name) {
    var layer = { node: node, off: [], back: remember(document.activeElement) };
    node.setAttribute("role", "dialog");
    node.setAttribute("aria-modal", "true");
    var head = node.querySelector("h1, h2, h3, b");
    if (name) node.setAttribute("aria-label", name);
    else if (!node.hasAttribute("aria-label") && !node.hasAttribute("aria-labelledby")) {
      if (head) { if (!head.id) head.id = "dialog-name-" + (++dialogId); node.setAttribute("aria-labelledby", head.id); }
      else node.setAttribute("aria-label", (node.textContent || "").trim().slice(0, 120) || "Dialog");
    }
    if (!node.hasAttribute("tabindex")) node.tabIndex = -1;
    layers.push(layer);
    setInert();
    if (!node.contains(document.activeElement)) (focusables(node)[0] || node).focus({ preventScroll: true });
    return function () {
      var i = layers.indexOf(layer), was = i === layers.length - 1;
      if (i < 0) return;
      layer.off.forEach(function (x) { x.inert = false; }); layer.off = [];
      layers.splice(i, 1);
      setInert();
      if (!was) return;
      var to = layer.back(), top = topLayer();
      if (top && !(to && top.node.contains(to))) to = focusables(top.node)[0] || top.node;
      if (to) to.focus({ preventScroll: true });
    };
  };
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Tab" || e.ctrlKey || e.altKey || e.metaKey || !layers.length) return;
    var at = document.activeElement, pop = topPop(), box = pop && pop.node.contains(at) ? pop.node : topLayer().node;
    var list = focusables(box).concat([].slice.call(document.querySelectorAll(".toast.offer button"))), i = list.indexOf(at);
    if (!list.length) { e.preventDefault(); box.focus(); return; }
    if (i > 0 && i < list.length - 1 || i === 0 && !e.shiftKey && list.length > 1 || i > 0 && e.shiftKey) return;      // the browser's own next step
    if (i < 0 && box.contains(at) && at !== box) return;
    e.preventDefault();
    list[e.shiftKey ? list.length - 1 : 0].focus();
  }, true);
  // a card behind that finishes loading and takes the focus gives it back
  document.addEventListener("focusin", function (e) {
    var top = topLayer();
    if (!top || top.node.contains(e.target) || (e.target.closest && e.target.closest("#pop-root, .toast, .copy-ta"))) return;
    (focusables(top.node)[0] || top.node).focus({ preventScroll: true });
  });
  /** Redraw part of a page and put the focus back on the button of the same name (or the one given by find). */
  T.keepFocus = function (host, draw, find) {
    var at = document.activeElement, had = at && at !== host && host.contains(at), name = had && nameOf(at);
    draw();
    if (!had || host.contains(document.activeElement)) return;
    var to = find ? find() : [].filter.call(host.querySelectorAll("button"), function (b) { return nameOf(b) === name; })[0];
    if (to) to.focus({ preventScroll: true });
  };

  /** The head of a dialog: its name and the way out, in the same place in every dialog. more: what stands between the two. */
  T.modalTitle = function (name, close, more) {
    return el("div", { class: "modal-title" }, [el("b", null, name)].concat(more || [],
      el("button", { class: "icon-btn modal-x", type: "button", icon: "close", title: "Close (Esc)", "aria-label": "Close", onclick: close })));
  };

  // open modals, newest last: Escape closes only the one on top (a dialog over the watchlist editor used to close both)
  var modals = [];
  T.modal = function (node, onClose, name) {
    var bg = el("div", { class: "modal-bg" }, node), release;
    modals.push(bg);
    function close() {
      var open = bg.isConnected;
      bg.remove(); document.removeEventListener("keydown", key, true);
      var i = modals.indexOf(bg); if (i >= 0) modals.splice(i, 1);
      if (open) release();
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
    release = T.trapFocus(node, name);
    return { close: close, el: bg };
  };

  var toastT;
  T.toast = function (msg, bad, ms) {
    var old = document.querySelector(".toast:not(.offer)"); if (old) old.remove();
    var t = el("div", { class: "toast" }, msg);
    document.body.appendChild(t);
    clearTimeout(toastT);
    toastT = setTimeout(function () { t.remove(); }, ms || 2600);
  };

  /** A message with one action, for 10 seconds, longer while the pointer or the focus is on it. It stays through other
   *  messages. focus: put the focus on the action, for someone who works by keyboard. Returns {el, close}. */
  T.offer = function (msg, label, act, focus) {
    var timer, button = el("button", { class: "btn", type: "button", title: label + " (Ctrl+Z)", onclick: act }, label);
    var t = el("div", { class: "toast offer", role: "status" }, [msg + " · ", button]);
    function close() { clearTimeout(timer); t.remove(); }
    function wait() { clearTimeout(timer); timer = setTimeout(function () { if (t.matches(":hover, :focus-within")) wait(); else close(); }, 10000); }
    document.body.appendChild(t);
    wait();
    if (focus) button.focus({ preventScroll: true });
    return { el: t, close: close };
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
  /** The browser refused the clipboard: the text itself, alone in a field, for Ctrl+A and Ctrl+C. */
  T.manualCopy = function (text, what) {
    var ta = el("textarea", { class: "copy-text", readonly: "", rows: "10", spellcheck: "false", "aria-label": (what || "Text") + " to copy" }), m;
    ta.value = text;
    m = T.modal(el("div", { class: "modal copy-box" }, [
      el("div", { class: "modal-head" }, [el("b", null, "Copy " + (what || "text").toLowerCase()), el("div", { class: "muted small" }, "The browser refused clipboard access. Press Ctrl+C to copy the selected text.")]),
      ta,
      el("div", { class: "le-foot" }, [el("span"), el("button", { class: "btn primary", type: "button", onclick: function () { m.close(); } }, "Close")])
    ]));
    ta.focus(); ta.select();
    return m;
  };
  /** Copy text to the clipboard; tab-separated text pastes into Excel or Sheets as cells. Answers whether it was copied. */
  T.copyText = function (text, what) {
    function ok() { T.toast((what || "Text") + " copied to the clipboard"); }
    function fallback() {
      var at = document.activeElement, top = topLayer();
      var ta = el("textarea", { class: "copy-ta", "aria-hidden": "true", tabindex: "-1", style: { position: "fixed", left: "-9999px", top: "0" } });
      ta.value = text; (top ? top.node : document.body).appendChild(ta); ta.select();
      var done = false;
      try { done = document.execCommand("copy"); } catch (e) { /* ignore */ }
      ta.remove();
      if (at && at.isConnected) at.focus({ preventScroll: true });
      if (done) ok(); else T.manualCopy(text, what);
      return done;
    }
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) return navigator.clipboard.writeText(text).then(function () { ok(); return true; }, fallback);
    } catch (e) { /* refused at once */ }      // lt-allow: a refusal is answered by the fallback on the next line, which opens the text to copy by hand
    return Promise.resolve(fallback());
  };
  /** A safe file name from a card title. */
  T.fileName = function (title, ext) {
    var d = new Date(), day = d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
    return (String(title || "data").replace(/[^\w\-. ]+/g, " ").replace(/\s+/g, "_").replace(/^_+|_+$/g, "").slice(0, 80) || "data") + "_" + day + "." + ext;
  };
})(window.T);
