/* Libre Terminal: TradingView chart drawings saved per ticker (terminal/chart_drawings.py).
   When a ticker's chart has its bars, the drawings saved for that ticker are put back; every change after that is
   saved under the ticker the chart shows. Switching ticker or interval inside the chart saves the old ticker's
   drawings and loads the new one's. Two charts of one ticker merge each other's saves by drawing id. */
(function () {
  "use strict";
  if (window.__ltChartDrawings) return;
  var API = "/_terminal/chart_drawings";
  var TICK = 700;                     // ms between looks at the drawings
  var RETRY = 5000;                   // ms before a failed load or save is tried again
  var recs = {};                      // chartId -> what this page knows about that chart's ticker
  var api = window.__ltChartDrawings = { recs: recs, tick: tick, saves: 0, loads: 0 };

  function charts() { return window.__PYWRY_TVCHARTS__ || {}; }
  function layers() { return window.__PYWRY_DRAWINGS__ || {}; }
  function now() { return Date.now(); }

  function symOf(entry) {
    var s = "";
    var p = entry && entry.payload;
    if (p && p.series && p.series[0] && p.series[0].symbol) s = p.series[0].symbol;
    else if (entry && entry._resolvedSymbolInfo && entry._resolvedSymbolInfo.main) {
      var m = entry._resolvedSymbolInfo.main;
      s = m.ticker || m.symbol || m.name || "";
    }
    if (!s && window.__obbTvChart) s = window.__obbTvChart.symbol || "";
    s = String(s).trim().toUpperCase();
    var colon = s.lastIndexOf(":");
    if (colon >= 0 && colon < s.length - 1) s = s.slice(colon + 1);       // "NASDAQ:AAPL" -> "AAPL"
    return /^[A-Z0-9^][A-Z0-9^.=_&-]{0,39}$/.test(s) && /[A-Z0-9]/.test(s) ? s : "";   // as norm_symbol
  }

  function mainSeries(entry) {
    var map = entry && entry.seriesMap;
    if (!map) return null;
    var key = map.main ? "main" : Object.keys(map)[0];
    return key && map[key] ? { key: key, series: map[key] } : null;
  }

  function hasBars(entry) {
    if (!entry) return false;
    var raw = entry._seriesRawData;
    return !!((raw && raw.main && raw.main.length) || (entry._rawData && entry._rawData.length));
  }

  function uid() { return "d" + now().toString(36) + Math.random().toString(36).slice(2, 10); }

  // A drawing as saved: everything but this page's own bookkeeping (chartId, the page-local _id).
  function clean(d) {
    var out = {};
    for (var k in d) {
      if (!Object.prototype.hasOwnProperty.call(d, k) || k === "chartId" || k === "_id") continue;
      var v = d[k];
      if (typeof v === "function" || (v && typeof v === "object" && v.nodeType)) continue;
      out[k] = v;
    }
    return out;
  }

  // The chart's drawings as saved, as one JSON string; gives a stable id (_lt) to drawings that have none, and a new
  // one to a copy that carries another drawing's id (pywry's Clone copies every field).
  function snapshot(ds) {
    var list = [], ids = {};
    var src = (ds && ds.drawings) || [];
    for (var i = 0; i < src.length; i++) {
      var d = src[i];
      if (!d || typeof d !== "object" || typeof d.type !== "string") continue;
      if (!d._lt || ids[d._lt]) d._lt = uid();
      ids[d._lt] = 1;
      try { JSON.stringify(d.points || null); list.push(clean(d)); } catch (e) { /* not serialisable: skip */ }
    }
    try { return JSON.stringify(list); } catch (e) { return null; }
  }

  function byId(list) {
    var m = {};
    for (var i = 0; i < list.length; i++) if (list[i] && list[i]._lt) m[list[i]._lt] = JSON.stringify(list[i]);
    return m;
  }

  // Three-way merge by drawing id: base = what this page last loaded or saved, mine = this page now,
  // theirs = what another chart of the same ticker saved meanwhile.
  function merge(base, mine, theirs) {
    var mineById = {}, theirsById = {}, out = [], i, d;
    for (i = 0; i < mine.length; i++) if (mine[i]._lt) mineById[mine[i]._lt] = mine[i];
    for (i = 0; i < theirs.length; i++) if (theirs[i] && theirs[i]._lt) theirsById[theirs[i]._lt] = theirs[i];
    for (i = 0; i < theirs.length; i++) {
      d = theirs[i];
      if (!d || !d._lt) { out.push(d); continue; }
      var m = mineById[d._lt];
      if (!m) {
        // deleted here: drop it unless the other chart changed it since
        if (base[d._lt] !== undefined && base[d._lt] === JSON.stringify(d)) continue;
        out.push(d);
      } else if (base[d._lt] === undefined || JSON.stringify(m) !== base[d._lt]) {
        out.push(m);                                        // changed here
      } else {
        out.push(d);
      }
    }
    for (i = 0; i < mine.length; i++) {
      d = mine[i];
      if (!d._lt || theirsById[d._lt]) continue;
      // new here, or changed here while the other chart deleted it (kept, as a change there is kept over a delete here)
      if (base[d._lt] === undefined || JSON.stringify(d) !== base[d._lt]) out.push(d);
    }
    return out;
  }

  // Put a list of saved drawings on the chart, replacing its synced ones and keeping any drawn before they arrived.
  function apply(chartId, entry, ds, list) {
    var keep = [], ids = {}, i;
    var cur = ds.drawings || [];
    for (i = 0; i < cur.length; i++) {
      if (!cur[i]) continue;
      if (!cur[i]._lt) keep.push(cur[i]);
      else if (cur[i]._id != null) ids[cur[i]._lt] = cur[i]._id;   // keep pywry's _id, which its undo stack looks up
    }
    try { if (typeof _tvDeselectAll === "function") _tvDeselectAll(chartId); } catch (e) { /* ignore */ }
    var ms = mainSeries(entry);
    var old = ds.priceLines || [];
    for (i = 0; i < old.length; i++) {
      var pl = old[i];
      if (!pl) continue;
      var ser = entry.seriesMap && entry.seriesMap[pl.seriesId];
      if (ser) { try { ser.removePriceLine(pl.priceLine); } catch (e) { /* already gone */ } }
    }
    var next = [];
    for (i = 0; i < list.length; i++) {
      var d = {};
      for (var k in list[i]) if (Object.prototype.hasOwnProperty.call(list[i], k)) d[k] = list[i][k];
      d.chartId = chartId;
      d._id = ids[d._lt] != null ? ids[d._lt] : (typeof _drawIdCounter === "number") ? ++_drawIdCounter : now() + i;
      next.push(d);
    }
    for (i = 0; i < keep.length; i++) next.push(keep[i]);
    ds.drawings = next;
    // a horizontal line also has the chart's own price line (its axis label), kept at the drawing's index as pywry's
    // delete expects; every other index holds a placeholder no series matches, since pywry's eraser reads each entry
    ds.priceLines = [];
    for (i = 0; i < next.length; i++) {
      var h = next[i];
      ds.priceLines[i] = { seriesId: "__lt_none__", priceLine: null };
      if (h.type !== "hline" || !ms) continue;
      try {
        ds.priceLines[i] = {
          seriesId: ms.key,
          priceLine: ms.series.createPriceLine({
            price: h.price, color: h.color, lineWidth: h.lineWidth || 2, lineStyle: h.lineStyle || 0,
            axisLabelVisible: h.showPriceLabel !== false, title: h.title || ""
          })
        };
      } catch (e) { /* the line is still drawn on the canvas */ }
    }
    try { if (typeof _tvRenderDrawings === "function") _tvRenderDrawings(chartId); } catch (e) { /* ignore */ }
  }

  function getJSON(url, opts) {
    return fetch(url, opts).then(function (r) {
      return r.json().then(function (j) { return { status: r.status, body: j }; },
                           function () { return { status: r.status, body: null }; });
    });
  }

  function load(chartId, rec) {
    rec.phase = "loading";
    api.loads++;
    getJSON(API + "?symbol=" + encodeURIComponent(rec.sym), { cache: "no-store" }).then(function (res) {
      if (recs[chartId] !== rec) return;                    // the chart moved on meanwhile
      if (res.status !== 200 || !res.body || !Array.isArray(res.body.drawings)) throw new Error("load " + res.status);
      if (rec.rev !== undefined && res.body.rev === rec.rev) { rec.phase = "ready"; return; }   // a refresh: unchanged
      apply(chartId, rec.entry, rec.ds, res.body.drawings);
      rec.rev = res.body.rev || 0;
      rec.base = byId(res.body.drawings);
      rec.saved = JSON.stringify(res.body.drawings);
      rec.seen = snapshot(rec.ds);
      rec.prev = rec.seen;
      rec.phase = "ready";
    }).catch(function () {
      if (recs[chartId] !== rec) return;
      rec.phase = "wait";                                    // never save over drawings that did not load
      rec.retryAt = now() + RETRY;
    });
  }

  // Save a ticker's drawings (json: a snapshot). On a conflict the other chart's work is merged in (and shown, if
  // this chart still shows the ticker), then saved again. A save asked for while one is in flight runs after it.
  function save(rec, json, opts) {
    opts = opts || {};
    if (json == null || json === rec.saved) return;
    if (rec.saving) { rec.pending = json; return; }
    var list = JSON.parse(json);
    rec.saving = true;
    api.saves++;
    var body = JSON.stringify({ symbol: rec.sym, rev: rec.rev, drawings: list });
    var init = { method: "PUT", headers: { "Content-Type": "application/json" }, body: body, cache: "no-store" };
    // keepalive: a save still on its way when the page closes is not cancelled (the browser caps such bodies at 64 KB)
    if (body.length < 60000) init.keepalive = true;
    function failed() {
      rec.retryAt = now() + RETRY;
      // a chart that moved on is no longer looked at: try its last save again a few times
      if (recs[rec.chartId] !== rec && (rec.tries = (rec.tries || 0) + 1) <= 3) {
        setTimeout(function () { save(rec, rec.pending || json, opts); }, RETRY);
      }
    }
    getJSON(API, init).then(function (res) {
      rec.saving = false;
      if (res.status === 200 && res.body) {
        rec.rev = res.body.rev;
        rec.base = byId(list);
        rec.saved = json;
        rec.tries = 0;
        var p = rec.pending;
        rec.pending = null;
        if (p != null && p !== rec.saved) save(rec, p, opts);
        return;
      }
      if (res.status === 409 && res.body && Array.isArray(res.body.drawings)) {
        var live = recs[rec.chartId] === rec && layers()[rec.chartId] === rec.ds && rec.phase === "ready";
        var mine = live ? snapshot(rec.ds) : (rec.pending || json);
        rec.pending = null;
        var merged = merge(rec.base || {}, JSON.parse(mine), res.body.drawings);
        rec.rev = res.body.rev;
        rec.base = byId(res.body.drawings);
        rec.saved = JSON.stringify(res.body.drawings);
        if (live) {
          apply(rec.chartId, rec.entry, rec.ds, merged);
          rec.seen = snapshot(rec.ds);
          rec.prev = rec.seen;                               // saved again on the next look
        } else {
          save(rec, JSON.stringify(merged), opts);
        }
        return;
      }
      failed();
    }, function () {
      rec.saving = false;
      failed();
    });
  }

  function look(chartId, rec) {
    if (rec.phase !== "ready") return;
    var json = snapshot(rec.ds);
    if (json == null) return;
    rec.seen = json;
    // save once the drawings have held still for one look (not on every step of a drag)
    if (json !== rec.saved && json === rec.prev && !rec.saving && now() >= (rec.retryAt || 0)) save(rec, json);
    rec.prev = json;
  }

  // Save what a chart holds right now (not what the last look saw). closing: the page is going away, so a change
  // queued behind a save in flight would never be sent: send it now, from the revision that save will make.
  function flush(rec, closing) {
    if (!rec || rec.phase !== "ready") return;
    var json = rec.ds ? snapshot(rec.ds) : rec.seen;
    if (json == null) return;
    rec.seen = json;
    rec.retryAt = 0;
    if (closing && rec.saving && json !== rec.saved && json.length < 60000) {
      rec.pending = null;
      try {
        fetch(API, { method: "PUT", headers: { "Content-Type": "application/json" }, cache: "no-store", keepalive: true,
                     body: JSON.stringify({ symbol: rec.sym, rev: rec.rev + 1, drawings: JSON.parse(json) }) });
      } catch (e) { /* nothing more can be done while the page closes */ }
      return;
    }
    save(rec, json);
  }

  // true while an earlier chart of this ticker still has a save on its way (or queued), for at most 5 s
  function waiting(rec) {
    var a = rec.after;
    if (!a) return false;
    if ((a.saving || a.pending != null) && now() < rec.afterUntil) return true;
    rec.after = null;
    return false;
  }

  function tick() {
    var all = charts(), ids = Object.keys(all), i;
    for (i = 0; i < ids.length; i++) {
      var chartId = ids[i], entry = all[chartId];
      if (!entry || !entry.chart) continue;
      var ds = layers()[chartId] || null;
      var sym = symOf(entry);
      var rec = recs[chartId];
      if (!rec || rec.entry !== entry || rec.ds !== ds || rec.sym !== sym) {
        var old = rec;
        if (old) {
          // the chart was rebuilt (interval change) or shows another ticker: save what the old one had (a rebuild
          // drops the drawing layer from the page's registry, but the old layer object still holds its drawings)
          flush(old, false);
          // Symbol Search changes the ticker on the same layer and leaves the old ticker's drawings on it: mark them
          // all as synced so the new ticker's load replaces them instead of keeping them as drawn on the new one
          if (old.ds && old.ds === ds && old.sym !== sym) snapshot(ds);
        }
        rec = recs[chartId] = { chartId: chartId, entry: entry, ds: ds, sym: sym, phase: "wait", retryAt: 0 };
        // the same ticker reloaded: wait for that save, so the load does not bring back the drawings before it
        if (old && old.sym === sym) { rec.after = old; rec.afterUntil = now() + 5000; }
      }
      if (!sym || !ds) continue;
      if (rec.phase === "wait" && now() >= rec.retryAt && !waiting(rec) && hasBars(entry) && mainSeries(entry)) load(chartId, rec);
      else look(chartId, rec);
    }
    for (var id in recs) if (!all[id]) { flush(recs[id], false); delete recs[id]; }
  }

  // Back from another tab or window: pick up what another chart of this ticker saved meanwhile.
  function refresh() {
    for (var id in recs) {
      var rec = recs[id];
      if (rec.phase === "ready" && !rec.saving && rec.pending == null && snapshot(rec.ds) === rec.saved) rec.phase = "wait";
    }
  }

  function flushAll(keepalive) { for (var id in recs) flush(recs[id], keepalive); }

  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "hidden") flushAll(false);
    else refresh();
  });
  window.addEventListener("pagehide", function () { flushAll(true); });
  setInterval(tick, TICK);
})();
