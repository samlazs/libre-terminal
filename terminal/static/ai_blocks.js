/* What an answer puts on a page beside the live cards: a text, a row of key figures, a chart, a table. Every figure in them was
 * read from the terminal's own answers by the server; nothing here computes one. Drawn in the ordinary card frame (desks.js
 * makes it), on a desk and on a dashboard saved from one. Dashboards saved with 1.9 keep their own frame (renderSavedBlocks). */
(function (T) {
  "use strict";
  var el = T.el, kit = T.aiKit, renderMarkdownSafe = kit.markdown, sourcePills = kit.sourcePills, verifyPill = kit.verifyPill;
  function fmtCell(v) {
    if (typeof v === "number" && isFinite(v)) {
      var a = Math.abs(v);
      return v.toLocaleString("en-US", { maximumFractionDigits: a >= 1000 ? 0 : a >= 1 ? 2 : 4 });
    }
    if (v == null) return "";
    if (typeof v === "object") return JSON.stringify(v).slice(0, 200);
    return String(v);
  }
  var CUR_SYM = { USD: "$", EUR: "€", GBP: "£", JPY: "¥", CNY: "¥", INR: "₹", KRW: "₩", CAD: "C$", AUD: "A$", HKD: "HK$", SGD: "S$", NZD: "NZ$", MXN: "MX$", BRL: "R$" };
  function fixed(v, d) { return v.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d }); }
  function compact(a) {
    if (a >= 1e12) return fixed(a / 1e12, 2) + "T";
    if (a >= 1e9) return fixed(a / 1e9, 1) + "B";
    if (a >= 1e6) return fixed(a / 1e6, 1) + "M";
    if (a >= 1e3) return fixed(a / 1e3, 1) + "K";
    return fixed(a, 2);
  }
  function isDeltaFmt(f) { return f === "delta_pct" || f === "delta_fraction_pct" || f === "delta_bp"; }
  /**
   * A value in its declared unit. fmt is the server's declared format; units are never guessed from the size of a
   * number (bn_usd and mn_usd are already in billions / millions, fraction_pct is a fraction, usd_compact is raw dollars).
   */
  function fmtValue(v, fmt, currency) {
    if (v == null || v === "") return "—";
    if (fmt === "text") return String(v);
    if (typeof v === "string" && fmt && v.trim() && isFinite(+v)) v = +v;
    if (typeof v !== "number") return typeof v === "object" ? JSON.stringify(v).slice(0, 200) : String(v);
    if (!isFinite(v)) return "—";
    var a = Math.abs(v), sg = v < 0 ? "-" : "", ds = v > 0 ? "+" : v < 0 ? "-" : "";
    switch (fmt) {
      case "usd": return sg + "$" + fixed(a, 2);
      case "currency": {
        var code = String(currency || "").toUpperCase().replace(/[^A-Z]/g, "").slice(0, 3), sym = CUR_SYM[code];
        return sym ? sg + sym + fixed(a, 2) : sg + fixed(a, 2) + (code ? " " + code : "");
      }
      case "usd_compact": return sg + "$" + compact(a);
      case "bn_usd": return sg + "$" + fixed(a, 1) + "B";
      case "mn_usd": return sg + "$" + fixed(a, 0) + "M";
      case "percent": return sg + fixed(a, 1) + "%";
      case "fraction_pct": return sg + fixed(a * 100, 1) + "%";
      case "bp": return sg + fixed(a, 0) + " bp";
      case "multiple": return sg + fixed(a, 1) + "x";
      case "delta_pct": return ds + fixed(a, 1) + "%";
      case "delta_fraction_pct": return ds + fixed(a * 100, 1) + "%";
      case "delta_bp": return ds + fixed(a, 0) + " bp";
      case "int": return sg + fixed(Math.round(a), 0);
      default: return fmtCell(v);
    }
  }
  /** A delta with an explicit sign: its declared delta format, else the value's format, else a plain signed number. */
  function fmtDelta(d, fmt, currency) {
    if (typeof d !== "number" || !isFinite(d)) return "";
    if (isDeltaFmt(fmt)) return fmtValue(d, fmt, currency);
    return (d > 0 ? "+" : d < 0 ? "-" : "") + fmtValue(Math.abs(d), fmt || "number", currency);
  }
  function signClass(v) { return typeof v === "number" && v > 0 ? "pos" : typeof v === "number" && v < 0 ? "neg" : "flat"; }
  function plain(s) { return String(s == null ? "" : s).replace(/[<>]/g, "").slice(0, 200); }     // Plotly reads tags in labels
  // ---------- the contents: each gives {node, draw?, destroy?, csv?} ----------
  /** One to six key figures: label, value in its declared format, signed change, caption. */
  function kpiBody(it) {
    var tiles = (Array.isArray(it.tiles) ? it.tiles : []).filter(function (t) { return t && typeof t === "object"; }).slice(0, 6);
    var strip = el("div", { class: "ai-kpi-strip n" + Math.max(1, tiles.length) });
    tiles.forEach(function (t) {
      var na = t.value == null || t.value === "";
      var tip = [t.note, t.as_of ? "as of " + String(t.as_of).slice(0, 25) : ""].filter(Boolean).join(" · ");
      var main = el("div", { class: "ai-kpi-main" }, el("span", { class: "ai-kpi-value" + (na ? " na" : "") }, na ? "—" : fmtValue(t.value, t.format, t.currency || it.currency)));
      if (typeof t.delta === "number" && isFinite(t.delta)) {
        main.appendChild(el("span", { class: "ai-kpi-delta " + signClass(t.delta) }, fmtDelta(t.delta, t.delta_format || null, t.delta_currency || t.currency || it.currency)));
      }
      var tile = el("div", { class: "ai-kpi-tile", title: tip || null }, [el("div", { class: "ai-kpi-label", title: String(t.label || "") }, String(t.label || "")), main]);
      if (t.sub) main.appendChild(el("div", { class: "ai-kpi-sub", title: String(t.sub) }, String(t.sub)));
      else if (na && t.note) main.appendChild(el("div", { class: "ai-kpi-sub muted" }, String(t.note)));
      strip.appendChild(tile);
    });
    if (!tiles.length) strip.appendChild(el("div", { class: "muted small" }, "No figures."));
    return { node: strip, csv: function (sep) {
      return lines([["Figure", "Value", "Change", "Note"]].concat(tiles.map(function (t) { return [t.label, t.value, t.delta, t.sub || t.note]; })), sep);
    } };
  }
  function lines(rows, sep) { return rows.map(function (r) { return r.map(function (v) { return T.csvCell(v == null ? "" : v, sep); }).join(sep); }).join("\r\n"); }
  var PIN_LABEL = /^peer (median|mean|average|high|low)$/i;
  function isPinnedRow(r, cols) {
    return !!(r && (r._pin || cols.some(function (c) { return typeof r[c] === "string" && PIN_LABEL.test(r[c].trim()); })));
  }
  /** Rows by one column: numbers, then text, missing values last either way; ties keep their order. */
  function sortRows(rows, by, desc) {
    function rank(v) { return typeof v === "number" && isFinite(v) ? 0 : v == null || v === "" ? 2 : 1; }
    return rows.map(function (r, i) { return { r: r, i: i }; }).sort(function (a, b) {
      var va = a.r[by], vb = b.r[by], ra = rank(va), rb = rank(vb);
      if (ra !== rb) return ra - rb;
      var d = ra === 0 ? va - vb : ra === 1 ? String(va).localeCompare(String(vb), undefined, { numeric: true }) : 0;
      return (desc ? -d : d) || a.i - b.i;
    }).map(function (x) { return x.r; });
  }
  function tableBody(it) {
    var rows = (Array.isArray(it.rows) ? it.rows : []).filter(function (r) { return r && typeof r === "object"; }).slice(0, 500);
    var cols = (Array.isArray(it.columns) && it.columns.length ? it.columns.map(String) : Object.keys(rows[0] || {}))
      .filter(function (c) { return c.charAt(0) !== "_"; });
    var labels = it.column_labels && typeof it.column_labels === "object" ? it.column_labels : {};
    var formats = it.column_formats && typeof it.column_formats === "object" ? it.column_formats : {};
    var numCol = {};
    cols.forEach(function (c) { numCol[c] = rows.some(function (r) { return typeof r[c] === "number"; }); });
    var sort = { by: cols.indexOf(it.sort_by) >= 0 ? it.sort_by : null, dir: it.sort_dir === "desc" ? "desc" : "asc" };
    function label(c) { return labels[c] ? String(labels[c]) : T.prettyField ? T.prettyField(c) : c; }
    var table = document.createElement("table"), thead = document.createElement("thead"), htr = document.createElement("tr"), tb = document.createElement("tbody");
    var ths = cols.map(function (c) {
      var th = el("th", { class: "sortable" + (numCol[c] ? " num" : ""), title: label(c) + " (" + c + "): click to sort", "aria-sort": "none" },
        [el("span", { class: "ai-th-label" }, label(c)), el("span", { class: "ai-sort-mark" })]);
      th.addEventListener("click", function () {
        if (sort.by === c) sort.dir = sort.dir === "asc" ? "desc" : "asc";
        else { sort.by = c; sort.dir = numCol[c] ? "desc" : "asc"; }
        paintBody();
      });
      htr.appendChild(th);
      return th;
    });
    thead.appendChild(htr); table.appendChild(thead); table.appendChild(tb);
    function paintBody() {
      tb.textContent = "";
      var body = rows.filter(function (r) { return !isPinnedRow(r, cols); }), pins = rows.filter(function (r) { return isPinnedRow(r, cols); });
      if (sort.by) body = sortRows(body, sort.by, sort.dir === "desc");
      body.concat(pins).forEach(function (r) {
        var tr = el("tr", { class: isPinnedRow(r, cols) ? "pin" : null });
        cols.forEach(function (c) {
          var v = r[c], f = formats[c] || null, td = document.createElement("td"), cls = [];
          td.textContent = v == null || v === "" ? "" : f ? fmtValue(v, f, it.currency) : fmtCell(v);
          if (typeof v === "number") {
            cls.push("num");
            if (isDeltaFmt(f)) { if (v !== 0) cls.push(signClass(v)); }
            else if (v < 0) cls.push("neg");
          }
          if (cls.length) td.className = cls.join(" ");
          tr.appendChild(td);
        });
        tb.appendChild(tr);
      });
      ths.forEach(function (th, i) {
        var on = cols[i] === sort.by;
        th.classList.toggle("sorted", on);
        th.lastChild.textContent = on ? (sort.dir === "desc" ? " ▼" : " ▲") : "";
        th.setAttribute("aria-sort", on ? (sort.dir === "desc" ? "descending" : "ascending") : "none");
      });
    }
    paintBody();
    return { node: table, csv: function (sep) { return lines([cols.map(label)].concat(rows.map(function (r) { return cols.map(function (c) { return r[c]; }); })), sep); } };
  }
  var CHART_TYPES = ["line", "bar", "stacked_bar", "combo", "scatter"];
  /** Plotly tick settings for a declared format (never inferred). */
  function axisFmt(fmt, currency) {
    switch (fmt) {
      case "usd": return { tickprefix: "$", tickformat: ",.2~f" };
      case "currency": { var code = String(currency || "").toUpperCase().replace(/[^A-Z]/g, "").slice(0, 3); return CUR_SYM[code] ? { tickprefix: CUR_SYM[code], tickformat: ",.2~f" } : { ticksuffix: code ? " " + code : "", tickformat: ",.2~f" }; }
      case "usd_compact": return { tickprefix: "$", exponentformat: "B" };
      case "bn_usd": return { tickprefix: "$", ticksuffix: "B", tickformat: ",~f" };
      case "mn_usd": return { tickprefix: "$", ticksuffix: "M", tickformat: ",~f" };
      case "percent": case "delta_pct": return { ticksuffix: "%" };
      case "fraction_pct": case "delta_fraction_pct": return { tickformat: ".1~%" };
      case "bp": case "delta_bp": return { ticksuffix: " bp" };
      case "multiple": return { ticksuffix: "x" };
      case "int": return { tickformat: ",d" };
      default: return {};
    }
  }
  function axisTitle(s) { return s ? { text: plain(s), font: { size: 11 } } : undefined; }
  /** Bars of periods are named by the month their period ends in; Plotly's own ticks fall between them and name the next year. */
  function periodTicks(xs) {
    if (xs.length < 2 || xs.length > 14 || !xs.every(function (x) { return /^\d{4}-\d\d-\d\d$/.test(x); })) return null;
    var at = xs.map(Date.parse).sort(function (a, b) { return a - b; });
    if (at.some(function (t, i) { return !(t > 0) || i && t - at[i - 1] < 25 * 864e5; })) return null;
    var fmt = new Intl.DateTimeFormat("en-US", { month: "short", year: "numeric", timeZone: "UTC" });
    return { type: "date", tickmode: "array", tickvals: xs, ticktext: xs.map(function (x) { return fmt.format(Date.parse(x)); }) };
  }
  /** The Plotly traces and layout of a chart block. css: computed style for theme colors (optional). */
  function chartSpec(it, css) {
    var rows = (Array.isArray(it.rows) ? it.rows : []).filter(function (r) { return r && typeof r === "object"; });
    var xf = String(it.x_field || ""), type = CHART_TYPES.indexOf(it.chart_type) >= 0 ? it.chart_type : "line", scatter = type === "scatter";
    var ys = Array.isArray(it.y_fields) ? it.y_fields.map(String) : [], y2s = Array.isArray(it.y2_fields) ? it.y2_fields.map(String) : [];
    var extra = (Array.isArray(it.extra_series) ? it.extra_series : []).filter(function (s) { return s && Array.isArray(s.points); });
    var refs = (Array.isArray(it.ref_lines) ? it.ref_lines : []).filter(function (r) { return r && typeof r.value === "number" && isFinite(r.value); });
    var palette = T.PALETTE || ["#3987e5", "#d95926", "#199e70", "#c98500"], ci = 0;
    function v(n, d) { return css ? (css.getPropertyValue(n) || "").trim() || d : d; }
    function num(x) { return typeof x === "number" && isFinite(x) ? x : null; }
    function xval(x) { return typeof x === "number" ? x : plain(x); }
    function col(f) { return rows.map(function (r) { return num(r[f]); }); }
    function name(f) { return plain(T.prettyField ? T.prettyField(f) : f); }
    var x = rows.map(function (r) { return xval(r[xf]); });
    function trace(kind, nm, xs, yv, axis) {
      var c = palette[ci++ % palette.length], t = { name: plain(nm), x: xs, y: yv, hoverinfo: "x+y+name" };
      if (kind === "bar") { t.type = "bar"; t.marker = { color: c }; }
      else if (kind === "markers") { t.type = "scatter"; t.mode = "markers"; t.marker = { color: c, size: 9, opacity: 0.85 }; }
      else { t.type = "scatter"; t.mode = "lines"; t.line = { color: c, width: 1.6 }; t.marker = { color: c }; }
      if (axis === "y2") t.yaxis = "y2";
      return t;
    }
    var data = [];
    if (scatter) {
      var lf = it.label_field ? String(it.label_field) : "", sf = it.size_field ? String(it.size_field) : "";
      var sizes = null;
      if (sf) {
        var sv = col(sf), mx = 0;
        sv.forEach(function (s) { if (s != null) mx = Math.max(mx, Math.abs(s)); });
        sizes = sv.map(function (s) { return s == null || !mx ? 6 : Math.round(6 + 28 * Math.sqrt(Math.abs(s) / mx)); });
      }
      ys.concat(y2s).forEach(function (f, i) {
        var t = trace("markers", name(f), x, col(f), i >= ys.length ? "y2" : "y1");
        if (lf) {
          t.mode = "markers+text"; t.text = rows.map(function (r) { return plain(r[lf]); });
          t.textposition = "top center"; t.textfont = { size: 10, color: v("--text-2", "#c3c2b7") }; t.hoverinfo = "text+x+y+name";
        }
        if (sizes) { t.marker.size = sizes; t.marker.sizemode = "diameter"; }
        data.push(t);
      });
    } else {
      var y1kind = type === "line" ? "line" : "bar";
      ys.forEach(function (f) { data.push(trace(y1kind, name(f), x, col(f), "y1")); });
      y2s.forEach(function (f) { data.push(trace("line", name(f), x, col(f), "y2")); });
    }
    extra.forEach(function (s) {
      var pts = s.points.filter(function (p) { return Array.isArray(p) && p.length >= 2; });
      var kind = s.series_type === "bar" ? "bar" : scatter ? "markers" : "line";
      data.push(trace(kind, s.label || s.y_field || "Series", pts.map(function (p) { return xval(p[0]); }), pts.map(function (p) { return num(p[1]); }), s.axis === "y2" ? "y2" : "y1"));
    });
    var hasY2 = data.some(function (t) { return t.yaxis === "y2"; }) || refs.some(function (r) { return r.axis === "y2"; });
    var shapes = [], annotations = [];
    refs.forEach(function (r) {
      var yref = r.axis === "y2" ? "y2" : "y", f = yref === "y2" ? it.y2_format : it.y_format;
      shapes.push({ type: "line", xref: "paper", x0: 0, x1: 1, yref: yref, y0: r.value, y1: r.value, layer: "above",
        line: { color: v("--warn", "#c98500"), width: 1, dash: "dash" } });
      annotations.push({ xref: "paper", x: 1, xanchor: "right", yref: yref, y: r.value, yanchor: "bottom", showarrow: false,
        text: plain((r.label ? String(r.label) + " · " : "") + fmtValue(r.value, f || "number", it.currency)), font: { size: 10, color: v("--text-2", "#c3c2b7") },
        bgcolor: "rgba(0,0,0,0)" });
    });
    var axisLine = v("--axis", "#383835"), grid = v("--hair", "#2c2c2a");
    var layout = {
      paper_bgcolor: v("--surface-1", "#1a1a19"), plot_bgcolor: v("--surface-1", "#1a1a19"),
      font: { family: v("--font", "system-ui"), size: 11, color: v("--text-2", "#c3c2b7") },
      margin: { l: 52, r: hasY2 ? 56 : 12, t: data.length > 1 ? 24 : 8, b: 32 }, showlegend: data.length > 1,
      legend: { orientation: "h", x: 0, y: 1.02, yanchor: "bottom", bgcolor: "rgba(0,0,0,0)" },
      hovermode: scatter ? "closest" : "x unified", hoverlabel: { bgcolor: v("--surface-2", "#222220"), font: { color: v("--text", "#f0efec") } },
      xaxis: Object.assign({ showgrid: scatter, gridcolor: grid, linecolor: axisLine, tickcolor: axisLine, automargin: true, title: axisTitle(it.x_label) }, axisFmt(it.x_format, it.currency)),
      yaxis: Object.assign({ gridcolor: grid, zerolinecolor: axisLine, automargin: true, title: axisTitle(it.y_label) }, axisFmt(it.y_format, it.currency)),
      barmode: type === "stacked_bar" ? "stack" : "group",
      shapes: shapes, annotations: annotations
    };
    var ends = data.some(function (t) { return t.type === "bar"; }) && periodTicks(data[0].x);
    if (ends) Object.assign(layout.xaxis, ends);
    if (hasY2) {
      layout.yaxis2 = Object.assign({ overlaying: "y", side: "right", showgrid: false, zeroline: false, linecolor: axisLine, automargin: true,
        title: axisTitle(it.y2_label) }, axisFmt(it.y2_format, it.currency));
    }
    return { data: data, layout: layout };
  }
  function chartBody(it) {
    var plot = el("div", { class: "ai-plot" }), drawn = false;
    function draw() {
      if (drawn || !plot.isConnected) return;
      var spec = chartSpec(it, null), any = spec.data.some(function (t) { return t.y.some(function (y) { return y != null; }); });
      if (!window.Plotly || !any) { plot.textContent = any ? "Chart library not available." : "No data rows."; drawn = true; return; }
      drawn = true;
      spec = chartSpec(it, getComputedStyle(document.documentElement));
      T.followBox(plot);
      try { window.Plotly.newPlot(plot, spec.data, spec.layout, { displaylogo: false, displayModeBar: false }); }
      catch (e) { plot.textContent = "The chart could not be drawn."; }
    }
    function csv(sep) {
      var data = chartSpec(it, null).data, xs = [], at = new Map();
      data.forEach(function (t) { t.x.forEach(function (x) { if (!at.has(x)) { at.set(x, xs.length); xs.push(x); } }); });
      var rows = xs.map(function (x) { return [x]; });
      data.forEach(function (t, i) { t.x.forEach(function (x, k) { rows[at.get(x)][i + 1] = t.y[k]; }); });
      return lines([[it.x_label || T.prettyField(String(it.x_field || "x"))].concat(data.map(function (t) { return t.name; }))].concat(rows.map(function (r) { return data.reduce(function (o, _, i) { o.push(r[i + 1]); return o; }, [r[0]]); })), sep);
    }
    return { node: plot, draw: draw, csv: csv, plot: function () { return drawn && plot.data ? plot : null; }, destroy: function () { if (drawn && window.Plotly && plot.data) { try { window.Plotly.purge(plot); } catch (e) { /* gone */ } } } };      // lt-allow: the plot went with its card
  }
  function textBody(it) {
    var md = renderMarkdownSafe(it.markdown, it.verification, it.allowed_urls);
    return { node: md, evidence: md.evidence };
  }
  function bodyOf(it) { return it.kind === "brief" ? textBody(it) : it.kind === "table" ? tableBody(it) : it.kind === "chart" ? chartBody(it) : it.kind === "kpi" ? kpiBody(it) : null; }

  // ---------- in the frame of a card ----------
  /** c: the frame (desks.js). host: what the page can do with it: {onDesk, items, when, refresh(c), write(c, text)}. */
  function fill(c, host) {
    var part = null, busy = false, failed = "", editing = null;
    function it() { return c.item.block; }
    c.node.classList.add("ai-" + (it().kind === "brief" ? "brief" : it().kind));
    function name() { return it().title || (it().kind === "brief" ? "Summary" : "Block"); }
    function button(icon, title, act) { return el("button", { class: "icon-btn", type: "button", icon: icon, title: title, onclick: act }); }
    c.tooled = function () {
      T.keepFocus(c.tools, function () {
        c.tools.textContent = "";
        var b = it(), big = c.node.classList.contains("max");
        if (T.ai && T.ai.canChange(c.item)) c.tools.appendChild(T.ai.changeButton(c.item, name()));
        if (b.kind === "brief") c.tools.appendChild(button("edit", "Edit the text", edit));
        if (b.can_refresh) { var r = button("reload", busy ? "Reading…" : "Read the data again", function () { c.refresh(true); }); r.disabled = busy; c.tools.appendChild(r); }
        c.tools.appendChild(button(big ? "restore" : "expand", big ? "Back to its size" : "Maximize", c.max));
        var more = button("more", "More", function () { T.menu(more, menu()); });
        more.setAttribute("aria-haspopup", "menu");
        c.tools.appendChild(more);
      });
    };
    function menu() {
      var b = it(), out = [], src = "Libre Terminal · " + (b.sources || []).map(function (s) { return typeof s === "string" ? s : s.name; }).filter(Boolean).join(", ") + (b.as_of ? " · as of " + b.as_of : "");
      if (b.kind === "brief") out.push({ label: "Copy the text", onClick: function () { T.copyText(part.evidence ? part.evidence.cited() : b.markdown, "Text"); } });
      if (part.plot && part.plot()) out.push({ label: "Download chart (PNG)", onClick: function () { T.exportPNG(part.plot(), name(), T.fileName(name(), "png"), src, { attribution: T.pngAttribution ? T.pngAttribution() : true }); } });
      if (part.csv) out.push({ label: "Download CSV", onClick: function () { T.download(T.fileName(name(), "csv"), part.csv(",") + "\r\n\r\n" + T.csvCell(src, ","), "text/csv"); } },
        { label: "Copy table (paste into Excel)", onClick: function () { T.copyText(part.csv("\t"), "Table"); } });
      return out.concat(["sep", { label: "Remove", danger: true, onClick: c.onRemove }]);
    }
    /** From where and when the figures are, or when the text was written and what changed since. */
    c.restate = function () {
      if (editing) return;
      var b = it(), left = [], text = b.kind === "brief", stale = text ? T.deskStale(c.item, host.items()) : [];
      c.foot.textContent = "";
      if (text) { if (part.evidence) left.push(part.evidence.summary); else left.push(verifyPill(b.verification)); }
      else {
        var src = (b.sources || []).map(function (s) { return typeof s === "string" ? s : s && s.name; }).filter(Boolean);
        left.push(el("span", { class: "ai-src", title: "Where the figures come from" }, src.length ? Array.from(new Set(src)).join(", ") : "Terminal data"));
        if (b.as_of) left.push(el("span", null, "data as of " + String(b.as_of).slice(0, 10)));
        if (b.currency) left.push(el("span", null, String(b.currency).slice(0, 12)));
        if (b.downsampled && typeof b.points === "number") left.push(el("span", { title: "A sample of the stored points is drawn; calculations use every point." }, (b.rows || []).length.toLocaleString("en-US") + " of " + b.points.toLocaleString("en-US") + " points"));
        if (failed) left.push(el("span", { class: "warn-text", role: "status", title: failed }, "Not read again: " + failed));
      }
      var at = b.edited_at ? "Edited by you " + host.when(b.edited_at) : text ? b.written_at ? "Written " + host.when(b.written_at) : "Date not recorded" : b.read_at ? "Saved " + host.when(b.read_at) : "Saved, date not recorded";
      c.foot.append(el("span", { class: "foot-l" }, left), el("span", { class: "foot-r" }, at));
      var note = c.node.querySelector(".ai-stale");
      if (note) note.remove();
      if (!stale.length) return;
      var names = stale.slice(0, 2).map(function (x) { return "“" + x.title + "”" + (x.now ? " (now “" + x.now + "”)" : ""); }).join(" and ") + (stale.length > 2 ? " and " + (stale.length - 2) + " more" : ""), gone = stale.every(function (x) { return x.gone; });
      note = el("div", { class: "ai-stale", role: "status" }, [el("span", null, names + (gone ? stale.length > 1 ? " were" : " was" : "") + (gone ? " removed after this was written." : " changed after this was written. The text still says what was there before."))]);
      if (T.ai && T.ai.canChange(c.item)) note.appendChild(el("button", { class: "link-btn", type: "button", onclick: function () { T.ai.change(c.item, name(), "Update this text to the figures that are on the page now."); } }, "Ask for a new text"));
      c.node.insertBefore(note, c.body);
    };
    c.redraw = function () {
      if (editing) { editing.stale = true; return; }          // what is typed stays; saving it says that the text changed
      if (part && part.destroy) part.destroy();
      c.title.textContent = c.title.title = name();
      part = bodyOf(it());
      c.body.textContent = "";
      c.body.className = "w-body ai-body ai-body-" + it().kind;
      c.body.appendChild(part ? part.node : el("div", { class: "msg center" }, "This version cannot draw this block."));
      part = part || {};
      if (part.draw) part.draw();
      c.tooled(); c.restate();
    };
    c.check = function () { if (part && part.draw) part.draw(); };
    c.destroy = function () { if (part && part.destroy) part.destroy(); };
    c.refresh = function (asked) {
      if (!asked || busy || !it().can_refresh) return Promise.resolve();
      busy = true; failed = ""; c.tooled();
      return host.refresh(c).catch(function (e) { failed = e.message; }).then(function () { busy = false; if (c.node.isConnected) { c.tooled(); c.restate(); } });
    };
    function edit() {
      if (editing) return;
      var box = el("textarea", { class: "ai-edit", "aria-label": "Text", spellcheck: "true" }), save = el("button", { class: "btn primary", type: "button" }, "Save"), why = el("span", { class: "warn-text", role: "alert" });
      box.value = it().markdown || "";
      var was = box.value;
      editing = { stale: false };
      function close() { editing = null; c.redraw(); var b = c.tools.querySelector("button"); if (b) b.focus({ preventScroll: true }); }
      function keep() {
        if (box.value === was) return close();
        if (!box.value.trim()) { why.textContent = "An empty text is not kept. Remove the block instead."; return; }
        save.disabled = true;      // lt-allow: until the server answers
        host.write(c, box.value, was).then(close, function (e) { save.disabled = false; why.textContent = e.message; });
      }
      save.onclick = keep;
      box.addEventListener("keydown", function (e) {
        if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); if (box.value === was) close(); else why.textContent = "Not saved yet. Save or cancel."; }
        else if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); keep(); }
      });
      c.body.textContent = ""; c.body.appendChild(box);
      c.foot.textContent = "";
      c.foot.append(el("span", { class: "foot-l" }, [why.textContent ? null : el("span", null, "**bold**, ## heading, - list"), why]), el("span", { class: "foot-r" }, [el("button", { class: "btn", type: "button", onclick: close }, "Cancel"), save]));
      c.tools.textContent = "";
      box.focus();
    }
    c.redraw();
  }

  // ---------- dashboards saved with 1.9 ----------
  function oldFoot(it) {
    var foot = el("div", { class: "ai-foot" }), src = sourcePills(it.sources);
    foot.append(el("span", { class: "k" }, "Source: "), src || el("span", { class: "muted" }, it.source_tool ? String(it.source_tool) : "tool data"));
    if (it.as_of) foot.appendChild(el("span", null, " · as of " + String(it.as_of).slice(0, 25)));
    if (it.currency) foot.appendChild(el("span", null, " · " + String(it.currency).slice(0, 12)));
    if (it.binding || it.recipe) foot.appendChild(el("span", { class: "muted" }, " · Saved snapshot"));
    return foot;
  }
  function renderSavedBlocks(container, blocks, wsId) {
    if (!container) return null;
    if (container._aiView) container._aiView.destroy();
    container.textContent = "";
    var parts = [], head = el("div", { class: "ai-saved-head" }, [el("span", { class: "muted small" }, "From a desk · data as captured when saved")]);
    if (wsId) head.appendChild(el("button", { class: "btn jump", type: "button", onclick: function () { T.desks.open(wsId); } }, "Open the desk"));
    var grid = el("div", { class: "ai-grid saved" });
    container.append(head, grid);
    (Array.isArray(blocks) ? blocks : []).forEach(function (it, i) {
      var part = it && it.kind !== "card" ? bodyOf(it) : null;
      if (!part) return;
      var text = it.kind === "brief", node = el("div", { class: "ai-block ai-" + it.kind }), w = Math.max(4, Math.min(40, +it.w || 20)), x = Math.max(0, Math.min(40 - w, +it.x || 0)), h = Math.max(4, +it.h || 10);
      node.append(el("div", { class: "ai-block-head" }, [el("span", { class: "ai-block-title" }, String(it.title || { brief: "Analyst Brief", chart: "Chart", table: "Table", kpi: "Key figures" }[it.kind])), text && !part.evidence ? verifyPill(it.verification) : null]),
        el("div", { class: "ai-block-body" + (it.kind === "table" ? " scroll" : it.kind === "kpi" ? " ai-kpi-body" : "") }, [part.node, text && part.evidence && part.evidence.summary]));
      if (!text) node.appendChild(oldFoot(it));
      node.style.gridColumn = (x + 1) + " / span " + w;
      node.style.gridRow = (it.y != null && isFinite(+it.y) ? +it.y + 1 : "auto") + " / span " + h;
      node.dataset.item = String(it.id || i);
      grid.appendChild(node);
      parts.push(part);
    });
    parts.forEach(function (p) { if (p.draw) p.draw(); });
    var view = { destroy: function () { parts.forEach(function (p) { if (p.destroy) p.destroy(); }); parts = []; if (container._aiView === view) container._aiView = null; } };
    container._aiView = view;
    return view;
  }

  T.aiBlocks = { fill: fill, renderSavedBlocks: renderSavedBlocks, _test: { fmtValue: fmtValue, fmtDelta: fmtDelta, chartSpec: chartSpec, axisFmt: axisFmt, sortRows: sortRows, bodyOf: bodyOf } };
})(window.T);
