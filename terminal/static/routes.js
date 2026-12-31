/* Where this window is: the address of a page, Back and Forward, and the way to a second window.
 *
 * The address names shipped pages and the public things chosen on them, nothing else. The full place (own dashboards, sort, scroll, the
 * row one came from) stays in sessionStorage, which belongs to this one window; the browser's history holds a number that points to it.
 * page: what app.js hands over (see T.routes below). */
(function (T) {
  "use strict";
  var KEY = "terminal.window", HAND = "terminal.hand", KEEP = 40, OWN = "#/own", PAGES = "#/pages", DESK = "#/desk/";
  var has = function (o, k) { return !!o && Object.prototype.hasOwnProperty.call(o, k); };
  function stored(key) { try { return JSON.parse(sessionStorage.getItem(key) || "null"); } catch (e) { return null; } }
  function drop(key) { try { sessionStorage.removeItem(key); } catch (e) { /* nothing was stored */ } }     // lt-allow: no storage, so nothing to remove

  // A window opened from another one starts with a copy of that window's storage: what was handed over is taken, the rest is the other's.
  var hand = stored(HAND);
  drop(HAND);
  if (hand) { drop(KEY); drop("terminal.unsaved"); }

  // ---------- what may stand in an address ----------
  var SYMBOL = /^(?:FRED:[A-Z0-9_.]{1,40}|YIELD:[A-Z]{2,3}\d{1,2}[YM]|\^?[A-Z0-9][A-Z0-9.=&_-]{0,31})$/;
  var KINDS = {
    symbol: function (v) { return SYMBOL.test(v); },
    company: function (v) { return SYMBOL.test(v) || !!(T.sec && T.sec.index && T.sec.index.companies.name.indexOf(v) >= 0); },
    country: /^[a-z][a-z_0-9]{1,40}$/, report: /^\d{4}-\d\d-\d\d$/, cusip: function (v) { return T.cusipOk(v); }, rssd_id: /^[1-9]\d{0,9}$/,
    bill_id: /^[1-9]\d{0,2}-(?:hr|s|hjres|sjres|hconres|sconres|hres|sres)-[1-9]\d{0,6}$/, vote_id: /^\d{2,3}-[hs]-[1-3]-\d{1,5}$/, law_id: /^\d{2,3}-\d{1,4}$/,
    amendment_id: /^\d{2,3}-[hs]amdt-\d{1,6}$/, bioguide_id: /^[A-Z]\d{6}$/, committee: /^[a-z]{4}\d{2}$/i,
    agency: /^[A-Z][A-Za-z .,&'()\/-]{2,120}$/, industry: /^\d{2,6}$/,
    recipient_id: /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}-[PCR]$/i, award_id: /^(?:CONT|ASST)_[A-Z]+_[A-Za-z0-9 ._()\/&+,:#-]{1,200}$/
  };
  /** Rows picked on one card for another one, where the page has no box for them: key in the address -> card, parameters. */
  var ROWS = {
    rssd: { card: /^ffiec_(ubpr|executive_summary)_/, take: function (v) { return KINDS.rssd_id.test(v) && { rssd_id: v }; }, say: function (p) { return p.rssd_id; } },
    series: { card: /^economy_fred_series_fred_obb$/, take: function (v) { return /^[A-Z0-9_.]{1,40}$/.test(v) && { symbol: v }; }, say: function (p) { return p.symbol; } },
    bls: { card: /^economy_survey_bls_series_bls_obb$/, take: function (v) { var m = /^([a-z_]{2,30}):([A-Z0-9_-]{4,40})$/.exec(v); return m && { category: m[1], symbol: m[2] }; },
      say: function (p) { return p.category && p.symbol && p.category + ":" + p.symbol; } },
    event: { card: /^imf_portwatch_disruption_sankey_imf_obb$/, take: function (v) { return /^[1-9]\d{0,9}$/.test(v) && { event_id: v }; }, say: function (p) { return p.event_id; } },
    port: { card: /^economy_shipping_port_volume_imf_obb$/, take: function (v) { return /^port[1-9]\d{0,5}$/.test(v) && { port_code: v }; }, say: function (p) { return p.port_code; } }
  };
  function fits(g, v) {
    var rule = has(KINDS, g.paramName) && KINDS[g.paramName];
    if (typeof v !== "string" || !rule || !(rule.test ? rule.test(v) : rule(v))) return false;
    return !(g.options && g.options.length) || g.options.some(function (o) { return String(o && typeof o === "object" ? o.value : o) === v; });
  }
  /** The value of a picker as an address says it, "" when there is none, null when it is nobody else's business or not known to be public. */
  function said(g, value) {
    if (value == null || value === "" || Array.isArray(value) && !value.length) return "";
    var all = g.multi ? Array.isArray(value) ? value : String(value).split(",") : [String(value)];
    return all.length <= 12 && all.every(function (v) { return fits(g, v); }) ? all.join(",") : null;
  }
  function nameOf(id) { return id.indexOf("d:") === 0 ? id.slice(2) : id; }
  function esc(v) { return encodeURIComponent(v).replace(/%(3A|2C|5E|3D|20)/g, function (m) { return { "%3A": ":", "%2C": ",", "%5E": "^", "%3D": "=", "%20": "+" }[m]; }); }
  /** A card's name in an address: its data, and its place where a page shows that data more than once. */
  function cardName(tab, uid) {
    var it = tab.items.find(function (x) { return x.uid === uid; });
    return it ? it.widgetId + (tab.items.filter(function (x) { return x.widgetId === it.widgetId; }).length > 1 ? "~" + uid : "") : null;
  }
  function cardOf(tab, name) {
    var m = name.split("~"), all = tab.items.filter(function (x) { return x.widgetId === m[0]; });
    return (m.length === 1 ? all.length === 1 && all[0] : all.find(function (x) { return x.uid === m[1]; }) || all.length === 1 && all[0]) || null;
  }
  function drives(g, items) { return items.some(function (it) { return (it.groups || []).indexOf(g.name) >= 0; }); }

  T.address = {
    /** at: {dash, tab, groups: [{name, value}], live: Map(uid -> {widgetId, params}), solo: uid}. shipped(id) gives the dashboard as it came. bare: without what was chosen. */
    write: function (at, shipped, bare) {
      if (/^desk:/.test(at.dash)) return DESK + (/^desk:_/.test(at.dash) ? "new" : at.dash.slice(5));       // a number the terminal gave it: it says nothing about what is on it
      var d = shipped(at.dash), tab = d && d.tabs.find(function (t) { return t.id === at.tab; }), out = [], card = tab && at.solo ? cardName(tab, at.solo) : "";
      if (!tab || at.solo && !card) return OWN;
      var items = at.solo ? tab.items.filter(function (x) { return x.uid === at.solo; }) : tab.items;
      if (!bare) {
        d.groups.forEach(function (g) {
          var now = drives(g, items) && at.groups.find(function (x) { return x.name === g.name; }), v = now && said(g, now.value);
          if (v) out.push(esc(g.name) + "=" + esc(v));
        });
        Object.keys(ROWS).forEach(function (k) {
          items.some(function (it) {
            var row = at.live && at.live.get(it.uid), v = row && ROWS[k].card.test(it.widgetId) && row.widgetId === it.widgetId && ROWS[k].say(row.params || {});
            if (v && ROWS[k].take(String(v))) { out.push(k + "=" + esc(String(v))); return true; }
            return false;
          });
        });
      }
      if (card) out.push("card=" + esc(card));
      return "#/" + encodeURIComponent(nameOf(at.dash)).replace(/%3A/g, ":") + "/" + encodeURIComponent(at.tab) + (out.length ? "?" + out.join("&") : "");
    },
    /** What an address asks for: null (none), {own}, {start}, {bad: words, dash, tab} or {dash, tab, picks, live, solo}. It opens nothing. */
    read: function (hash, shipped) {
      hash = String(hash || "");
      if (/^#?\/?$/.test(hash)) return null;
      if (hash === OWN) return { own: true };
      if (hash === PAGES) return { pages: true };
      var desk = /^#\/desk\/([a-z0-9_-]{3,40})$/.exec(hash);
      if (desk && window.T.deskPages) return { dash: "desk:" + (desk[1] === "new" ? "_draft_0" : desk[1]), tab: "main", picks: {}, live: new Map(), solo: null };
      var old = /^#(d:[a-z0-9-]{1,60})(?:\/([a-z0-9-]{1,80}))?$/.exec(hash);                  // 1.9 and the preview on the web
      var m = old || hash.length < 1500 && /^#\/((?:app:)?[^\/?#]{1,120})(?:\/([^\/?#]{1,120}))?(?:\?(.*))?$/.exec(hash), dash, tabId, picks = {}, live = new Map(), solo = null, seen = {}, bad = null;
      function cut(v) { v = String(v).replace(/[\u0000-\u001f\u200e-\u202e\u2066-\u2069]/g, ""); return "“" + (v.length > 48 ? v.slice(0, 48) + "…" : v) + "”"; }
      function plain(v) { try { return decodeURIComponent(v.replace(/\+/g, " ")); } catch (e) { return null; } }
      if (!m || (dash = plain(m[1])) == null) return { bad: "This address is not one of this terminal's." };
      if (!old && dash.indexOf("app:") !== 0) dash = "d:" + dash;
      tabId = m[2] == null ? null : plain(m[2]);
      var d = shipped(dash);
      if (!d) return { bad: "This version has no page called " + cut(nameOf(dash)) + ".", unknown: dash };
      if (tabId == null) tabId = d.tabs[0].id;
      if (has(d.renamed, tabId)) tabId = d.renamed[tabId];
      var tab = d.tabs.find(function (t) { return t.id === tabId; });
      if (!tab) return { bad: d.name + " has no page called " + cut(tabId) + ".", dash: dash };
      (old ? [] : (m[3] || "").split("&").filter(Boolean)).forEach(function (part) {
        var i = part.indexOf("="), key = plain(i < 0 ? part : part.slice(0, i)), v = i < 0 ? "" : plain(part.slice(i + 1));
        var g = d.groups.find(function (x) { return x.name === key; }), it, params;
        if (bad) return;
        if (key == null || v == null || has(seen, key)) { bad = "says " + cut(key || part) + (key != null && has(seen, key) ? " twice" : ""); return; }
        seen[key] = 1;
        if (g) {
          if (/^(symbol|cusip)$/.test(g.paramName)) v = v.toUpperCase();
          if (!said(g, g.multi ? v.split(",") : v)) bad = "asks for " + g.name + " " + cut(v) + ", which is none";
          else picks[g.name] = g.multi && v.indexOf(",") > 0 ? v.split(",") : v;
        } else if (key === "card") {
          it = cardOf(tab, v);
          if (it) solo = it.uid; else bad = "asks for the card " + cut(v) + ", which is not on this page";
        } else if (has(ROWS, key)) {
          it = tab.items.find(function (x) { return ROWS[key].card.test(x.widgetId); }); params = ROWS[key].take(v);
          if (it && params) live.set(it.uid, { widgetId: it.widgetId, params: params }); else bad = "asks for " + key + " " + cut(v) + ", which is not on this page";
        } else bad = "says " + cut(key) + ", which this version does not know";
      });
      return bad ? { bad: "The address of " + d.name + " › " + tab.name + " " + bad + ".", dash: dash, tab: tabId } : { dash: dash, tab: tabId, picks: picks, live: live, solo: solo };
    }
  };

  /**
   * The steps of this window. page: {S, shipped(id), addressed() (may the address say what was chosen?), frame() (the place now, nothing on a page
   * that is none), shows(frame) (is it still there?), show(frame, quiet), gone(o), start(named: asked for by its address, else what the terminal opens with), title(address), paintBack(frame), focus()}.
   * quiet: the reader did not ask for this place here, so nothing of it is saved.
   */
  T.routes = function (page) {
    var S = page.S, alone = window.top === window, on = false, k = "", n = 0, frames = {}, picks = {}, pending = null, marking = false, moving = false;
    var at = 0, going = null, owed = 0;                       // at: the entry the browser is on. going: a move we asked it for. owed: steps made meanwhile, for which it has no entry yet
    function pack(f) { return f && Object.assign({}, f, { live: f.live ? Array.from(f.live) : [] }); }
    function unpack(f) { return f && Object.assign({}, f, { live: new Map(f.live || []) }); }
    function save() {
      if (!on) return;
      try { sessionStorage.setItem(KEY, JSON.stringify({ v: 1, scope: S.stateScope || null, k: k, n: n, frames: frames, picks: picks })); }
      catch (e) { /* the steps of this page still work, a reload starts at the address */ }   // lt-allow: no storage, or none left
    }
    /** The address of the place on screen. */
    function here() { return S.view ? S.view.address || location.hash || "#/" : addressOf(page.frame(true)); }
    function addressOf(f) {
      return f && f.pages ? PAGES : f ? T.address.write({ dash: f.dash, tab: f.tab, solo: f.solo, live: f.live, groups: Object.keys(f.groups).map(function (g) { return { name: g, value: f.groups[g] }; }) }, page.shipped, !page.addressed()) : "#/";
    }
    function entry(how, i, url) {
      var rest = new URLSearchParams(location.search);
      rest.delete("goto");                                     // a link of 1.9 is read once; the page has its own address now
      try { history[how]({ n: i, k: k }, "", location.pathname + (String(rest) ? "?" + rest : "") + url); }
      catch (e) { /* the browser allows 200 changes in 10 seconds */ }   // lt-allow: the address follows at the next change
    }
    /** The name and the address of what is on screen. While the browser is on its way to another entry, the one it leaves keeps its own. */
    function put() {
      page.title(here());
      if (!alone) at = n; else if (at === n) entry("replaceState", n, here());
    }
    function settle() {
      if (!alone) { at = n; owed = 0; return; }
      if (at !== n - owed) return travel();
      for (; owed; owed--) { at++; entry("pushState", at, at === n ? here() : addressOf(unpack(frames[at]))); }
    }
    function back() { return pending || frames[prev(n, -1)]; }
    /** The next place in this direction that is still there, or null. */
    function prev(from, by) {
      for (var i = from + by; has(frames, i); i += by) if (page.shows(frames[i])) return i;
      return null;
    }
    function step() {
      if (!on || moving || pending || S.previewing) return;
      var f = page.frame();
      if (!f) return;
      pending = pack(f);
      page.paintBack(pending);
      queueMicrotask(commit);
    }
    function commit() {
      if (!pending) return;
      frames[n] = pending; pending = null; n++; owed++;
      Object.keys(frames).forEach(function (i) { if (i >= n || i < n - KEEP) delete frames[i]; });
      if (!going) settle();
      page.title(here()); page.paintBack(back()); page.focus(); save();
    }
    /** What is on screen changed, but it is no step of its own. */
    function mark() {
      if (!on || marking) return;
      marking = true;
      queueMicrotask(function () { marking = false; if (!pending) { put(); save(); } });
    }
    function keep() { var f = page.frame() || S.view && S.view.waits && S.view.frame; if (f) frames[n] = pack(f); else delete frames[n]; }
    /** A place that is not there, or not there yet. */
    function lost(f) { page.gone({ frame: f, title: "That page is gone", text: page.goneText(f), address: location.hash }); }
    /** Show entry `to`. dir: the way the reader went, so that a place that is gone is passed on that side. */
    function move(to, dir) {
      if (pending) commit();
      keep();
      var f = frames[to], gone = f && !page.shows(f), next = gone ? prev(to, dir) : null;
      if (gone && next != null) { page.passed(f); to = next; f = frames[to]; }
      n = to; owed = 0;
      moving = true;
      try { if (f && page.shows(f)) page.show(unpack(f)); else if (f) lost(f); else open(location.hash); }
      finally { moving = false; }
      page.paintBack(back()); page.focus(true); save();
      put(); travel();
    }
    /** Bring the browser to the entry this page shows. Its answer comes later; a second step meanwhile is made up for then. */
    function travel() {
      if (!alone || at === n - owed || going) return;
      going = setTimeout(function () {                         // no answer: the browser had nowhere to go
        going = null;
        if (at !== n - owed) at = n - owed;
        settle(); put();
      }, 1500);
      history.go(n - owed - at);
    }
    /** Something lies over the page: a list, a dialog. The browser's Back takes that away first. */
    function uncover() {
      var over = document.querySelector(".modal-bg, #pop-root > *");
      if (over) document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
      return !!over;
    }
    window.addEventListener("popstate", function (e) {
      if (!on || !alone) return;
      var st = e.state;
      if (!st || st.k !== k) {                                 // an address typed or pasted into this window
        if (pending) commit();
        keep(); n++; owed = 0; at = n;
        Object.keys(frames).forEach(function (i) { if (i >= n) delete frames[i]; });
        moving = true;
        try { open(location.hash); } finally { moving = false; }
        put(); page.paintBack(back()); page.focus(); save();
        return;
      }
      at = st.n;
      if (going) { clearTimeout(going); going = null; settle(); put(); return; }
      if (at === n) return;
      if (uncover()) return travel();
      move(at, at < n ? -1 : 1);
    });
    /** Open what an address names, or say why not. Never anything else in its place. */
    function open(hash) {
      var r = T.address.read(hash, page.shipped);
      if (!r) return page.start();
      if (r.pages) return page.start(true);
      if (r.own) return page.gone({ own: true, title: "A page of your own", text: "An address never says which one it is: only the window that had it open knows. Your dashboards are in the list on the left.", address: hash });
      if (r.bad) return page.gone(Object.assign(r, { title: r.unknown || r.dash && !r.tab ? "No such page" : "This address is not right", text: r.bad, address: hash }));
      page.show({ dash: r.dash, tab: r.tab, groups: r.picks, live: r.live, starts: [], scroll: 0, solo: r.solo, asked: true, address: hash }, true);
    }
    function pages() { return { n: n, k: k, frames: frames }; }
    window.addEventListener("pagehide", function () { if (on && !pending) { keep(); save(); } });

    return {
      step: step, mark: mark, pages: pages, address: function () { return here(); },
      /** Another try for an address whose page was not there yet. */
      again: function () {
        var v = S.view;
        if (!v || !v.address) return;
        if (v.again) return v.again();                         // a page that looks after itself
        moving = true;
        try { if (v.frame && page.shows(v.frame)) page.show(unpack(v.frame), true); else if (!v.frame) open(v.address); } finally { moving = false; }
        mark(); page.focus(); save();
      },
      back: function () { if (pending) commit(); var to = prev(n, -1); if (to != null) move(to, -1); },
      /** At the start: the place this window had, what another window handed over, the address, or nothing of these (false). */
      begin: function (search) {
        var was = stored(KEY), st = alone && history.state, legacy = new URLSearchParams(search).has("goto");
        on = true;
        if (was && was.v === 1 && was.k && was.scope === (S.stateScope || null)) { frames = was.frames || {}; picks = was.picks || {}; }
        var f = hand ? hand : was && st && st.k === was.k && !legacy ? frames[st.n] : null;
        if (f && !hand) { k = was.k; n = st.n; }
        else if (alone && !hand && !st && has(frames, was && was.n)) {          // an address opened over this page: one step on
          k = was.k; n = was.n + 1;
          Object.keys(frames).forEach(function (i) { if (i >= n) delete frames[i]; });
        } else { frames = {}; picks = {}; n = 0; k = Math.random().toString(36).slice(2, 10); }
        if (alone) history.scrollRestoration = "manual";
        moving = true; at = n;
        try {
          if (f && page.shows(f)) page.show(unpack(f), true);
          else if (f) lost(f);
          else if (!legacy && T.address.read(location.hash, page.shipped)) open(location.hash);
          else { mark(); return false; }                       // the caller opens what ?goto= names, or where the reader left off
          put();
        } finally { moving = false; hand = null; page.paintBack(back()); save(); }
        return true;
      },
      /** This window keeps what it chose on a dashboard, whatever another window chooses. started: values the page filled in by itself. */
      chose: function (d, started) {
        var mine = picks[d.id] = {};
        d.groups.forEach(function (g) { if (!g.value || started.get(g) !== g.value) mine[g.name] = g.value; });
      },
      chosen: function (id) { return picks[id] || null; },
      /** id: a dashboard that was deleted. None: the work was put back to a copy, so all of it. */
      forget: function (id) { if (id) delete picks[id]; else picks = {}; save(); },
      /** The page or one card (solo: its uid) in a second window. Returns false when the browser refuses. */
      open: function (f, size) {
        var url = addressOf(f), w = null;
        try {
          sessionStorage.setItem(HAND, JSON.stringify(pack(f)));
          w = window.open(location.pathname + url, "_blank", size ? "popup,width=" + size[0] + ",height=" + size[1] : "");
        } catch (e) { w = null; }
        drop(HAND);
        return !!w;
      }
    };
  };
})(window.T);
