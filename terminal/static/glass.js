/* The look of the page: today's (no data-style), Pro or Glass Desk. Runs in <head>, so the look is there before the first
   paint. It never edits a layout: it sets one attribute, recolours the charts in place and draws the edge of the glass. */
window.T = window.T || {};
(function (T) {
  "use strict";
  var root = document.documentElement, KEY = "lt.ui.style", LOOKS = ["", "pro", "glass"];
  var ready = false, picked = false, stack = null;
  function valid(s) { return LOOKS.indexOf(s) > 0 ? s : ""; }
  function stored() { try { return valid(localStorage.getItem(KEY)); } catch (e) { return ""; } }
  function set(s) { if (s) root.dataset.style = s; else delete root.dataset.style; }
  function now() { return root.dataset.style || ""; }
  set(stored());

  // ---------- charts: every colour is known by its role, whatever look drew it ----------
  var OFF = { text: "#f0efec", "text-2": "#c3c2b7", muted: "#898781", hair: "#2c2c2a", axis: "#383835", "plot-ground": "#1a1a19", "plot-hover": "#222220",
    "chart-1": "#3987e5", "chart-2": "#d95926", "chart-3": "#199e70", "chart-4": "#c98500", "chart-5": "#d55181", "chart-6": "#008300", "chart-7": "#9085e9", "chart-8": "#e66767",
    "chart-up": "#0ca30c", "chart-down": "#d03b3b", "chart-warn": "#fab219", "heat-up": "#16803c", "heat-mid": "#2a2a2d", "heat-down": "#b71c1c", foot: "#6f6d68" };
  var inks = { "": OFF }, roles = {}, SKIP = /^(x|y|z|text|hovertext|customdata|ids|labels|values|parents|template|meta|open|high|low|close|geojson|locations)$/;
  function key(c) { var m = /^rgba?\((\d+), *(\d+), *(\d+)/.exec(c); return m ? m.slice(1, 4).join() : c.length === 7 ? [1, 3, 5].map(function (i) { return parseInt(c.substr(i, 2), 16); }).join() : ""; }
  function learn(ink) { Object.keys(ink).forEach(function (r) { var k = key(ink[r]); if (k && !(k in roles)) roles[k] = r; }); }
  learn(OFF);
  // the colours the data service gives its own charts, in their order
  ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd", "#8c564b", "#e377c2", "#bcbd22"].forEach(function (c, i) { roles[key(c)] = "chart-" + (i + 1); });
  var plain = new WeakMap();                              // per chart: the colours it came with, for the way back to no look
  /** The colours of a look, read from tokens.css once. */
  function ink(look) {
    if (inks[look]) return inks[look];
    var was = now(), out = {};
    set(look);
    var css = getComputedStyle(root);
    Object.keys(OFF).forEach(function (r) { out[r] = css.getPropertyValue("--" + (r === "foot" ? "muted" : r)).trim().toLowerCase(); });
    set(was);
    if (!out["chart-1"]) return OFF;                      // tokens.css did not load
    learn(out);
    return (inks[look] = out);
  }
  function tint(v, to) {
    var r = typeof v === "string" && /^(#[0-9a-f]{6}$|rgb)/i.test(v) && roles[key(v.toLowerCase())];
    if (!r || !to[r]) return v;
    var a = /^rgba\(.*, *([\d.]+)\)$/.exec(v);            // a see-through fill keeps its own strength
    if (a && !+a[1]) return v;
    var see = a && (r === "plot-ground" ? Math.max(0.92, a[1]) : a[1]);      // the box behind a note hides the lines under it
    return a && r !== "hair" && key(to[r]) ? "rgba(" + key(to[r]) + "," + see + ")" : to[r];
  }
  /** Walk a figure: `leaf(path, value)` for each colour that changes. Lists of colours count as one value. */
  function walk(node, to, path, leaf) {
    Object.keys(node).forEach(function (k) {
      if (SKIP.test(k) || k.charAt(0) === "_") return;
      var v = node[k], p = Array.isArray(node) ? path + "[" + k + "]" : path ? path + "." + k : k, t;
      if (typeof v === "string") {
        t = tint(v, to);
        if (/^(paper|plot)_bgcolor$/.test(p) && t === to["plot-ground"]) t = "rgba(0,0,0,0)";     // the card is the ground
        if (t !== v) leaf(p, t, v);
      }
      else if (Array.isArray(v) && /color/i.test(k)) {
        t = v.map(function (c) { return Array.isArray(c) ? [c[0], roles[key(String(c[1]))] === "hair" ? to["heat-mid"] : tint(c[1], to)] : tint(c, to); });
        if (JSON.stringify(t) !== JSON.stringify(v)) leaf(p, t, v);
      } else if (v && typeof v === "object" && !ArrayBuffer.isView(v)) walk(v, to, p, leaf);
    });
  }
  /** The layout, and a readable hover box where the figure names none (Plotly would write dark grey on the line's colour). */
  function walkLayout(lay, to, leaf) {
    walk(lay, to, "", leaf);
    if (!lay || (lay.hoverlabel && lay.hoverlabel.bgcolor)) return;
    leaf("hoverlabel.bgcolor", to["plot-hover"], null); leaf("hoverlabel.bordercolor", to.axis, null); leaf("hoverlabel.font.color", to.text, null);
  }
  function put(obj, path, value) {                        // along the path only: the rows of data are shared, not copied
    var keys = path.replace(/\[(\d+)\]/g, ".$1").split("."), o = obj;
    keys.forEach(function (k, i) {
      if (i === keys.length - 1) o[k] = value;
      else o = o[k] = Array.isArray(o[k]) ? o[k].slice() : Object.assign({}, o[k]);
    });
  }
  function dyed(node, to, was, lay) {
    var out = Object.assign({}, node);
    (lay ? walkLayout : walk)(node || {}, to, lay ? leaf : "", leaf);
    function leaf(p, v, v0) { put(out, p, v); if (was) was[p] = v0; }
    return out;
  }
  /** Recolour the charts on screen by single values, so zoom, camera, hidden series and picks stay. */
  function repaint() {
    var to = ink(now());
    return Promise.all([].map.call(document.querySelectorAll(".js-plotly-plot"), function (gd) {
      if (!gd.data || !gd.layout) return null;
      var lay = {}, tr = {}, n = gd.data.length, was = plain.get(gd), fresh = was ? null : { lay: {}, tr: [] };
      function one(i, p, v) { (tr[p] = tr[p] || new Array(n))[i] = v; }
      (now() ? walkLayout : function (l, t, leaf) { walk(l, t, "", leaf); })(gd.layout, to, function (p, v, v0) { lay[p] = v; if (fresh) fresh.lay[p] = v0; });
      gd.data.forEach(function (t, i) { var f = {}; walk(t, to, "", function (p, v, v0) { one(i, p, v); f[p] = v0; }); if (fresh) fresh.tr[i] = f; });
      if (now()) { if (fresh) plain.set(gd, fresh); }
      else if (was) {
        Object.assign(lay, was.lay); plain.delete(gd);
        was.tr.slice(0, n).forEach(function (t, i) { Object.keys(t).forEach(function (p) { one(i, p, t[p]); }); });
      }
      if (!Object.keys(lay).length && !Object.keys(tr).length) return null;
      return Promise.resolve(window.Plotly.update(gd, tr, lay)).catch(function (e) { if (gd.isConnected && gd.data) throw e; });
    }));
  }
  /** Python and page charts all pass here on their way to Plotly. With no look on, nothing is touched. */
  function hookCharts() {
    var P = window.Plotly;
    if (!P) return;
    ["react", "newPlot"].forEach(function (fn) {
      var draw = P[fn];
      P[fn] = function (gd, data, layout, config) {
        if (!now() || !Array.isArray(data)) { plain.delete(gd); return draw.apply(P, arguments); }
        var to = ink(now()), was = { lay: {}, tr: data.map(function () { return {}; }) };
        if (gd && gd.nodeType) plain.set(gd, was);
        return draw.call(P, gd, data.map(function (t, i) { return dyed(t, to, was.tr[i]); }), dyed(layout, to, was.lay, true), config);
      };
    });
    var image = P.toImage;                                // a saved picture is the same from both looks: Pro ink on its card ground
    P.toImage = function (fig, opts) {
      if (now() && fig && fig.data && !fig.nodeType) {
        var to = ink("pro");
        fig = { data: fig.data.map(function (t) { return dyed(t, to); }), layout: dyed(fig.layout, to) };
        fig.layout.paper_bgcolor = fig.layout.plot_bgcolor = to["plot-ground"];
      }
      return image.call(P, fig, opts);
    };
  }

  // ---------- the edge of the glass: refraction on overlays and on the scrolled bar (Chromium; others keep the blur) ----------
  var less = matchMedia("(prefers-reduced-transparency: reduce), (prefers-contrast: more)");
  var optics = !!(window.chrome && window.ResizeObserver && window.SVGFEDisplacementMapElement && CSS.supports("backdrop-filter", "url(#l) blur(1px)"));
  var maps = new Map(), lenses = new Map(), bank, sizes, hosts, serial = 0;
  function svg(name, attrs) { var n = document.createElementNS("http://www.w3.org/2000/svg", name); Object.keys(attrs).forEach(function (k) { n.setAttribute(k, attrs[k]); }); return n; }
  // A rounded rectangle with a round bevel: rays bend from air into glass (n = 1.5) in the outer band, the middle is flat.
  function normals(w, h, radius) {
    var c = document.createElement("canvas"), x, y;
    w = c.width = Math.ceil(w / 2); h = c.height = Math.ceil(h / 2);
    var r = Math.min(radius / 2, w / 2, h / 2), bevel = Math.min(6, r, h / 4), ctx = c.getContext("2d");
    ctx.fillStyle = "#808000"; ctx.fillRect(0, 0, w, h);
    var px = ctx.getImageData(0, 0, w, h);
    for (y = 0; y < h; y++) for (x = 0; x < w; x++) {
      if (y > r && y < h - r && x > r && x < w - r) x = Math.floor(w - r);
      var dx = x + .5 - w / 2, dy = y + .5 - h / 2, qx = Math.abs(dx) - w / 2 + r, qy = Math.abs(dy) - h / 2 + r;
      var nx = Math.max(0, qx), ny = Math.max(0, qy), len = Math.hypot(nx, ny), depth = r - len - Math.min(0, Math.max(qx, qy));
      if (depth >= bevel || !len) continue;
      var sin = 1 - Math.max(0, depth) / bevel, off = Math.min(1, Math.tan(Math.asin(sin) - Math.asin(sin / 1.5))) * 126 / len, i = (y * w + x) * 4;
      px.data[i] = 128 - Math.sign(dx) * nx * off; px.data[i + 1] = 128 - Math.sign(dy) * ny * off;
    }
    ctx.putImageData(px, 0, 0);
    return c.toDataURL("image/png");
  }
  // Tones behind the glass: the dark page comes through nearly as it is, a white document is held at a third of its light.
  // Blue weighs little in how light a ground is, so it may stay stronger: the glass keeps the colour of the sky.
  var TONES = { R: "0 .22 .29 .32 .33", G: "0 .23 .3 .32 .33", B: "0 .25 .44 .5 .5" };
  function hold() {
    var f = svg("feComponentTransfer", {});
    Object.keys(TONES).forEach(function (c) { f.append(svg("feFunc" + c, { type: "table", tableValues: TONES[c] })); });
    return f;
  }
  function lens(node) {
    var w = node.offsetWidth, h = node.offsetHeight, f = lenses.get(node);
    if (!w || !h) return;
    if (!f) {
      var id = "lt-lens-" + (++serial);
      f = svg("filter", { id: id, x: 0, y: 0, width: "100%", height: "100%", "color-interpolation-filters": "sRGB" });
      f.append(svg("feImage", { x: 0, y: 0, preserveAspectRatio: "none", result: "n" }),
        svg("feDisplacementMap", { in: "SourceGraphic", in2: "n", scale: node === stack ? 8 : 20, xChannelSelector: "R", yChannelSelector: "G" }), hold());
      bank.append(f); lenses.set(node, f);
      node.style.setProperty("--lens", "url(#" + id + ")");
    }
    var img = f.firstChild, dims = [Math.ceil(w / 8) * 8, Math.ceil(h / 4) * 4, parseInt(getComputedStyle(node).borderTopLeftRadius, 10) || 12], id2 = dims.join("-");
    img.setAttribute("width", w); img.setAttribute("height", h);
    if (img.dataset.size === id2) return;
    // while a size is changing the old map is stretched; the new one is drawn once it settles
    clearTimeout(f.timer);
    if (img.dataset.size) f.timer = setTimeout(bake, 140); else bake();
    function bake() {
      if (!img.isConnected) return;
      if (!maps.has(id2)) { if (maps.size > 16) maps.delete(maps.keys().next().value); maps.set(id2, normals.apply(null, dims)); }
      img.setAttribute("href", maps.get(id2)); img.dataset.size = id2;
    }
  }
  function material() {
    if (!optics) return;
    var on = now() === "glass" && !less.matches;
    if (on && !bank) {
      bank = svg("svg", { width: 0, height: 0, "aria-hidden": "true", style: "position:absolute" });
      document.body.append(bank);
      sizes = new ResizeObserver(function (list) { list.forEach(function (e) { if (lenses.has(e.target)) lens(e.target); }); });
      hosts = new MutationObserver(material);             // where overlays come and go; never inside a card
    }
    if (!bank) return;
    var live = on ? [].slice.call(document.querySelectorAll("#command-stack, .modal, .pop, #chat-drawer")) : [];
    lenses.forEach(function (f, node) {
      if (live.indexOf(node) >= 0) return;
      sizes.unobserve(node); node.style.removeProperty("--lens"); clearTimeout(f.timer); f.remove(); lenses.delete(node);
    });
    live.forEach(function (node) { if (!lenses.has(node)) { lens(node); sizes.observe(node); } });
    hosts.disconnect();
    if (on) document.querySelectorAll("body, #pop-root, #modal-root, .modal-bg").forEach(function (n) { hosts.observe(n, { childList: true }); });
  }

  // ---------- the switch ----------
  function paint() { document.querySelectorAll(".style-switch button").forEach(function (b) { b.setAttribute("aria-pressed", String(b.dataset.look === now())); }); }
  function choose(look, user) {
    look = valid(look);
    var changed = look !== now();
    if (changed) set(look);
    try { if (look) localStorage.setItem(KEY, look); else localStorage.removeItem(KEY); } catch (e) { /* the saved state still has it */ }   // lt-allow: this copy only avoids a flash at start; the choice itself is kept in the saved state below
    if (changed) {
      paint(); measure();
      if (T.S && T.S.grid) T.S.grid.layout(false);          // places the cards again; positions are not touched
      if (T.fitTopbar) T.fitTopbar();
      material();
      T.appearance.settled = window.Plotly ? repaint() : Promise.resolve();
    }
    if (!user) return;
    picked = true;
    if (!ready) return;
    T.S.state.ui = T.S.state.ui || {};
    if (look) T.S.state.ui.style = look; else delete T.S.state.ui.style;
    if (T.saveState && !T.S.stateBroken) T.saveState();
  }
  function measure() {
    if (!stack) return;
    stack.parentElement.style.setProperty("--stack", (now() ? stack.offsetHeight : 0) + "px");
    stack.classList.toggle("scrolled", document.getElementById("canvas-wrap").scrollTop > 0);
  }
  function switcher() {
    var box = document.createElement("div");
    box.className = "seg style-switch"; box.setAttribute("role", "group"); box.setAttribute("aria-label", "Look of the terminal");
    [["", "Standard"], ["pro", "Pro"], ["glass", "Glass"]].forEach(function (d) {
      var b = document.createElement("button");
      b.type = "button"; b.dataset.look = d[0]; b.textContent = d[1]; b.onclick = function () { choose(d[0], true); };
      box.append(b);
    });
    return box;
  }
  T.appearance = {
    settled: Promise.resolve(), choose: choose, switcher: switcher, paint: paint,
    /** The saved choice, once the state is read. A choice made before that wins. */
    restore: function () {
      ready = true;
      if (picked) choose(now(), true); else choose(((T.S.state || {}).ui || {}).style, false);
      picked = false;
    }
  };
  document.addEventListener("DOMContentLoaded", function () {
    var wrap = document.getElementById("canvas-wrap"), foot = document.querySelector(".side-foot");
    stack = document.getElementById("command-stack");
    hookCharts();
    if (foot) foot.append(switcher());
    paint();
    if (stack && wrap) {
      new ResizeObserver(measure).observe(stack);
      // tables: which edges have something passing under them right now
      document.addEventListener("scroll", function (e) {
        var n = e.target;
        if (n === wrap) return stack.classList.toggle("scrolled", n.scrollTop > 0);
        if (!n.classList || !/\b(tv|ai-block-body)\b/.test(n.className)) return;
        n.classList.toggle("sx", n.scrollLeft > 0); n.classList.toggle("sy", n.scrollTop > 0);
      }, { capture: true, passive: true });
    }
    less.addEventListener("change", material);
    measure(); material();
  });
})(window.T);
