/* News cards: what is shown (list, theme, company, type, source, age, words), and where a story leads.
   widgets.js owns the card and its requests; this file owns everything between the settings bar and the footer of a news feed.
   Feed text is untrusted: it only ever becomes a text node, and a link only through T.safeUrl. */
(function (T) {
  "use strict";
  var el = T.el;
  var THEMES = [["rates", "Rates"], ["macro", "Macro"], ["tech", "Technology"], ["energy", "Energy"], ["geopolitics", "Geopolitics"], ["credit", "Credit"]];
  var SECTIONS = [["markets", "Stocks"], ["companies", "Companies"]].concat(THEMES);
  var TYPES = [["press", "Press"], ["filing", "Company filings"], ["release", "Company releases"], ["official", "Official (central banks, statistics, regulators)"]];
  var AGES = [["", "As the card is set"], ["3", "Last 3 hours"], ["12", "Last 12 hours"], ["24", "Last 24 hours"], ["72", "Last 3 days"], ["168", "Last 7 days"]];
  var PAGE = 80;                         // stories drawn at once; the rest on request
  var MATCH = { context: "Named by a product or person of the company", exact: "Ticker, provider tag or the company's own filing" };

  // ---------- prices beside the stories ----------
  // One small request to this computer for all cards, kept ten minutes; symbols of a private list travel in its body, never in an address.
  var MOVES_MS = 600000, moves = new Map(), asking = new Map();
  function movesFor(symbols, done) {
    if (T.DEMO) return;
    var now = Date.now(), want = Array.from(new Set(symbols)).filter(function (s) {
      var m = moves.get(s);
      return !(m && now - m.at < MOVES_MS) && !asking.has(s);
    }).slice(0, 60);
    var waits = symbols.map(function (s) { return asking.get(s); }).filter(Boolean);
    if (want.length) {
      var p = T.inTurn("/api/list-view/moves", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ symbols: want.join(",") }), timeout: 45000 }, function () { return 1; })
        .then(function (a) { return a.response.ok ? JSON.parse(a.text) : null; }).catch(function () { return null; }).then(function (d) {
          var got = new Map(((d && d.results) || []).map(function (m) { return [m.symbol, m]; }));
          want.forEach(function (s) { asking.delete(s); moves.set(s, { at: d ? Date.now() : Date.now() - MOVES_MS + 60000, move: got.get(s) || null }); });
        });
      want.forEach(function (s) { asking.set(s, p); });
      waits.push(p);
    }
    if (waits.length) Promise.all(waits).then(done);
  }
  function moveOf(symbol) { var m = moves.get(symbol); return m && m.move; }
  function sizeOf(m) { return !m ? 0 : m.chg_bp != null ? m.chg_bp / 100 : m.chg_pct || 0; }
  function moveNode(symbol) {
    var m = moveOf(symbol);
    var v = m && (m.chg_bp != null ? m.chg_bp : m.chg_pct != null ? m.chg_pct * 100 : null);
    if (v == null) return el("span", { class: "news-mv", "data-sym": symbol });
    var text = m.chg_bp != null ? v.toFixed(1) + " bp" : v.toFixed(1) + "%", flat = !/[1-9]/.test(text);
    if (flat) text = text.replace("-", ""); else if (v > 0) text = "+" + text;
    return el("span", { class: "news-mv " + (flat ? "" : v > 0 ? "up" : "down"), "data-sym": symbol,
      title: "Since the previous close · prices of " + m.as_of + " (Yahoo Finance, delayed)" }, text);
  }

  // ---------- since the last visit ----------
  // Two times kept in this browser: when news was last on screen, and the end of the visit before this one. A pause of half an hour ends a visit.
  var SEEN = "terminal.news.seen", VISIT_MS = 1800000;
  function visit(now) {
    var s = {};
    try { s = JSON.parse(localStorage.getItem(SEEN) || "{}") || {}; } catch (e) { /* starts again */ }
    var last = Number(s.last) || 0, before = Number(s.before) || 0;
    if (last && now - last > VISIT_MS) before = last;
    if (document.hidden) return before;                  // refreshed in the background: nobody saw it
    try { localStorage.setItem(SEEN, JSON.stringify({ last: now, before: before })); } catch (e) { /* private window */ }
    return before;
  }

  function ageText(ms) {
    var min = Math.floor(ms / 60000);
    return min < 1 ? "now" : min < 60 ? min + " min" : min < 1440 ? Math.floor(min / 60) + " h" : Math.floor(min / 1440) + " d";
  }
  function when(s) { var d = new Date(String(s || "")); return isNaN(d) ? 0 : d.getTime(); }
  function words(s) { return String(s || "").toLowerCase().split(",").map(function (w) { return w.trim(); }).filter(Boolean).slice(0, 20); }
  function keyOf(r) { return String(r.url || r.link || "") + "|" + String(r.title || r.headline || ""); }
  function sourceOf(r) { return T.plain((r.publishers && r.publishers[0] && r.publishers[0].name) || r.author || r.source || "").replace(/ \+\d+$/, ""); }
  function strings(v, allowed) {
    return Array.isArray(v) ? v.filter(function (x) { return typeof x === "string" && x.length < 100 && (!allowed || allowed.some(function (a) { return a[0] === x; })); }).slice(0, 40) : [];
  }
  /** Saved choices are read as data: a hand-edited or imported layout can hold anything. */
  function clean(raw) {
    raw = raw && typeof raw === "object" && !Array.isArray(raw) ? raw : {};
    var out = {};
    if (raw.list === true) out.list = true;
    if (strings(raw.themes, SECTIONS).length) out.themes = strings(raw.themes, SECTIONS);
    if (strings(raw.types, TYPES).length) out.types = strings(raw.types, TYPES);
    if (strings(raw.sources).length) out.sources = strings(raw.sources);
    if (AGES.some(function (a) { return a[0] && a[0] === raw.age; })) out.age = raw.age;
    ["words", "without"].forEach(function (k) { if (typeof raw[k] === "string" && raw[k].trim()) out[k] = raw[k].slice(0, 200); });
    if (typeof raw.company === "string" && /^[A-Z0-9^][A-Z0-9.&=^-]{0,19}$/.test(raw.company)) out.company = raw.company;
    return out;
  }
  T.newsPref = clean;

  function hop(symbol, name, row) {
    var ref = T.entities.resolve("symbol", symbol, { name: name });
    return [
      { label: "Price and news that day", onClick: function () { openDay(symbol, row); } },
      ref && ref.kind === "listing" && T.marketOf(symbol) === "us" ? { label: "Filings", onClick: function () { T.jumpTo({ dash: "d:filings", tab: "search-read", group: "Symbol", value: symbol, entity: ref }); } } : null
    ].concat(T.entities.actions(ref));
  }
  /** The company's news page on the day a story came out: the server turns its time into a trading day. */
  function openDay(symbol, row) {
    T.jumpTo({ dash: "d:news", tab: "company", group: "Symbol", value: symbol });
    var at = !row ? "" : row.time_known === false ? String(row.day || row.date || "").slice(0, 10) : String(row.first_seen || row.date || "");
    if (/^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}:\d{2}Z)?$/.test(at)) pickDay(symbol + "@" + at);
  }
  function pickDay(value) { T.S.cards.forEach(function (c) { if (c.def && c.hasParam("day")) c.setParamValue("day", value); }); }
  function readFiling(url) {
    T.jumpTo({ dash: "d:filings", tab: "search-read", param: "document_url", value: url, label: "Filing" });
  }

  /**
   * host: { item, def, bar, eff(), reload(), pref(key, value), stamp(info), place }
   * Returns what widgets.js calls: lists(), clear(), render(rows, meta), request(params), rows(), listOn(), place(), destroy().
   */
  T.newsCard = function (host) {
    var item = host.item, own = host.def.widgetId === "x_news", asks = own && !T.DEMO, bar = host.bar;
    var cfg = clean(item.news), rows = null, meta = {}, root = null, shown = [], open = new Set(), drawn = PAGE, asked = null, fresh = false, before = 0, clock = null, sizer = null, resetScroll = false;
    var company = "", place = host.place || null;       // a company picked while a private list is on stays in this page
    if (place) { fresh = !!place.fresh; company = place.company || ""; (place.open || []).forEach(function (k) { open.add(k); }); drawn = Math.max(PAGE, place.drawn || 0); }

    function save() { cfg = clean(cfg); host.pref("news", Object.keys(cfg).length || (item._vbase && item._vbase.news) ? clean(cfg) : undefined); }
    function set(key, value) {
      if (value === "" || value == null || (Array.isArray(value) && !value.length) || value === false) delete cfg[key]; else cfg[key] = value;
      save(); drawn = PAGE; resetScroll = true;
    }
    function listOn() { return !!cfg.list; }
    function theCompany() { return company || cfg.company || ""; }
    function setCompany(symbol) {
      company = listOn() ? symbol : "";
      if (!listOn() || !symbol) set("company", listOn() ? "" : symbol);
      drawn = PAGE; paint();
    }
    function list() { return T.lists.current(item); }
    function symbols() { return (list().symbols || []).join(","); }
    function byTheme() { return !!meta.sections && meta.order === "theme"; }

    // ---------- bar ----------
    var toggle = el("button", { class: "icon-btn wl-filter-btn", type: "button", onclick: function () { company = ""; set("list", !listOn()); changed(true); } }, "My list");
    var chooser = el("select", { class: "news-wl-select", "aria-label": "News watchlist", onchange: function () { company = ""; T.lists.select(item, chooser.value); changed(false); } });
    var chips = el("span", { class: "news-themes", role: "group", "aria-label": "Themes" });
    var filter = el("button", { class: "icon-btn wl-filter-btn news-filter", type: "button", "aria-haspopup": "dialog", icon: "filter", onclick: function () { openFilter(); } }, "Filter");
    var newer = el("button", { class: "icon-btn wl-filter-btn news-new hidden", type: "button", onclick: function () { fresh = !fresh; drawn = PAGE; paint(); } });
    var count = el("span", { class: "news-wl-count", "aria-live": "polite" });
    [toggle, chooser, filter, chips, newer, count].forEach(function (n) { bar.appendChild(n); });

    function press(b, on) { b.classList.toggle("on", !!on); b.setAttribute("aria-pressed", String(!!on)); }
    function paintBar() {
      var selected = list();
      chooser.textContent = "";
      T.lists.all().forEach(function (l) { chooser.appendChild(el("option", { value: l.id }, l.name)); });
      chooser.value = selected.id;
      chooser.title = selected.name;
      chooser.classList.toggle("hidden", !listOn());
      press(toggle, listOn());
      toggle.title = listOn() ? (asks ? "Back to this card's subject" : "Show all stories")
        : asks ? "News about this watchlist's companies. The list itself stays on this computer." : "Show only stories about this watchlist";
      filter.classList.toggle("on", !!hiding().length);
      chips.textContent = "";
      var known = byTheme() ? SECTIONS : THEMES, has = known.filter(function (t) { return (cfg.themes || []).indexOf(t[0]) >= 0 || (rows || []).some(function (r) { return inTheme(r, t[0]); }); });
      if (own && has.length > 2) has.forEach(function (t) {
        var b = el("button", { class: "news-theme", type: "button", onclick: function () { flip("themes", t[0]); } }, t[1]);
        press(b, (cfg.themes || []).indexOf(t[0]) >= 0);
        chips.appendChild(b);
      });
    }
    function flip(key, value) {
      var now = (cfg[key] || []).slice(), i = now.indexOf(value);
      if (i >= 0) now.splice(i, 1); else now.push(value);
      set(key, now); paint();
    }
    /** The switch or the list changed: ask again (a late answer about the previous one is dropped) or filter what is here. */
    function changed(switched) {
      paintBar();
      if (asks && (switched || (listOn() && asked !== symbols()))) { root = null; host.reload(); } else paint();
    }

    // ---------- filters ----------
    /** Which filters hide stories, in words. */
    function hiding() {
      var name = function (all) { return function (k) { return (all.find(function (x) { return x[0] === k; }) || ["", k])[1]; }; }, out = [];
      if (cfg.themes) out.push(cfg.themes.map(name(SECTIONS)).join(" or "));
      if (theCompany()) out.push("about " + theCompany());
      if (cfg.types) out.push(cfg.types.map(name(TYPES)).join(" or ").replace(/ \(.*?\)/g, ""));
      if (cfg.sources) out.push("from " + cfg.sources.join(", "));
      if (cfg.age && !meta.day) out.push(name(AGES)(cfg.age).toLowerCase());
      if (words(cfg.words).length) out.push("with " + words(cfg.words).join(" or "));
      if (words(cfg.without).length) out.push("without " + words(cfg.without).join(", "));
      if (fresh) out.push("new only");
      return out;
    }
    function clearFilters() {
      var aged = !!cfg.age;
      company = ""; fresh = false; drawn = PAGE; resetScroll = true;
      ["themes", "company", "types", "sources", "age", "words", "without"].forEach(function (k) { delete cfg[k]; });
      save();
      if (aged && asks) host.reload(); else paint();
    }
    function inTheme(r, t) { return byTheme() ? r.section === t : (r.themes || []).indexOf(t) >= 0; }
    function about(r, symbol) {
      return (r.matched_symbols || []).indexOf(symbol) >= 0 || (r.companies || []).some(function (c) { return c.symbol === symbol; });
    }
    function wordTest(list) {
      if (!list.length) return null;
      var esc = list.map(function (w) { return w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); });
      return new RegExp("(?:^|[^\\p{L}\\p{N}])(?:" + esc.join("|") + ")(?![\\p{L}\\p{N}])", "iu");      // whole words, as typed: "oil" is not "turmoil"
    }
    function test(matches) {
      var yes = wordTest(words(cfg.words)), no = wordTest(words(cfg.without)), oldest = cfg.age ? Date.now() - cfg.age * 3600000 : 0;
      return function (r) {
        if (matches && !matches.has(r)) return false;
        if (cfg.themes && !cfg.themes.some(function (t) { return inTheme(r, t); })) return false;
        if (theCompany() && !about(r, theCompany())) return false;
        if (cfg.types && cfg.types.indexOf(r.kind || "press") < 0) return false;
        if (cfg.sources) {
          var names = [sourceOf(r)].concat((r.publishers || []).map(function (p) { return T.plain(p.name); }));
          if (!names.some(function (n) { return cfg.sources.indexOf(n) >= 0; })) return false;
        }
        if (oldest && !meta.day && when(r.date) && when(r.date) < oldest) return false;
        var text = T.plain(r.title || r.headline || "") + "\n" + T.plain(r.summary || r.excerpt || "");
        if (yes && !yes.test(text)) return false;
        if (no && no.test(text)) return false;
        return !fresh || isNew(r);
      };
    }
    function openFilter() {
      var box = el("div", { class: "news-form", role: "dialog", "aria-label": "News filter" });
      function group(label, key, options) {
        if (!options.length) return;
        var g = el("div", { class: "nf-row" }, el("div", { class: "nf-l" }, label)), set_ = el("div", { class: "nf-set" });
        options.forEach(function (o) {
          var on = (cfg[key] || []).indexOf(o[0]) >= 0;
          var b = el("button", { class: "news-theme", type: "button", onclick: function () { flip(key, o[0]); press(b, (cfg[key] || []).indexOf(o[0]) >= 0); } }, o[1].replace(/ \(.*?\)/g, ""));
          b.title = o[1]; press(b, on); set_.appendChild(b);
        });
        g.appendChild(set_); box.appendChild(g);
      }
      if (own) { group("Theme", "themes", byTheme() ? SECTIONS : THEMES); group("Type", "types", TYPES); }
      var seen = new Map();
      (rows || []).forEach(function (r) { var s = sourceOf(r); if (s) seen.set(s, (seen.get(s) || 0) + 1); });
      (cfg.sources || []).forEach(function (s) { if (!seen.has(s)) seen.set(s, 0); });
      var names = Array.from(seen.keys()).sort(function (a, b) { return seen.get(b) - seen.get(a) || a.localeCompare(b); });
      if (names.length > 1) {
        var srcs = T.dropdown({ value: cfg.sources || [], multi: true, placeholder: "Every source", options: names.map(function (n) { return { label: n + " (" + seen.get(n) + ")", value: n }; }),
          onChange: function (v) { set("sources", v || []); paint(); } });
        box.appendChild(el("div", { class: "nf-row" }, [el("div", { class: "nf-l" }, "Source"), srcs]));
      }
      var age = el("select", { "aria-label": "Age", onchange: function () { set("age", age.value); if (asks) host.reload(); else paint(); } });
      AGES.forEach(function (a) { age.appendChild(el("option", { value: a[0] }, a[1])); });
      age.value = cfg.age || "";
      if (!meta.day) box.appendChild(el("label", { class: "nf-row" }, [el("div", { class: "nf-l" }, "Age"), age]));
      [["words", "Only with", "oil, OPEC"], ["without", "Leave out", "podcast, live blog"]].forEach(function (f) {
        var input = el("input", { type: "text", placeholder: f[2], value: cfg[f[0]] || "", maxlength: "200", oninput: T.debounce(function () { set(f[0], input.value); paint(); }, 250) });
        box.appendChild(el("label", { class: "nf-row" }, [el("div", { class: "nf-l" }, f[1]), input]));
      });
      box.appendChild(el("div", { class: "nf-foot" }, [el("span", null, "Words are matched whole, separated by commas. Filters are kept for this card."),
        el("button", { class: "btn", type: "button", onclick: function () { T.closePop(); clearFilters(); } }, "Clear all")]));
      T.popover(filter, box, { width: 460 });
    }

    // ---------- stories ----------
    function isNew(r) { return !!before && when(r.first_seen || r.date) > before && r.time_known !== false; }
    function stampNode(r) {
      var s = r.date;
      if (r.time_known === false) return el("span", { class: "news-age", title: "The source gives the date (" + (r.day || T.fmtDate(s)) + ") and no time" }, String(r.day || T.fmtDate(s)).slice(5, 10));
      if (!s) return el("span", { class: "news-age", title: "The source gives no time" }, "no time");
      var full = T.fmtDate(s), age = Date.now() - when(s), timed = when(s) && /[T ]\d/.test(String(s)) && full.length > 10;
      // a frozen preview and a bare date have no age
      if (T.DEMO || !timed || age < -3600000) return el("span", { class: "news-age", title: full }, full.slice(5));
      return el("span", { class: "news-age", title: full + " ET", "data-at": String(when(s)) }, ageText(Math.max(0, age)));
    }
    function shut(row, key) { open.delete(key); var d = row.querySelector(".news-more-box"); if (d) d.remove(); row.querySelector(".news-open").setAttribute("aria-expanded", "false"); }
    function toggleOpen(row, r, key) {
      if (open.has(key)) return shut(row, key);
      open.add(key); row.appendChild(detail(r)); row.querySelector(".news-open").setAttribute("aria-expanded", "true");
    }
    function link(url, text, cls) { return el("a", { class: cls || null, href: url, target: "_blank", rel: "noopener noreferrer" }, text); }
    function detail(r) {
      var box = el("div", { class: "news-more-box" }), pubs = r.publishers || [], sum = T.plain(r.summary || "");
      var full = r.body || r.content, url = T.safeUrl(r.url || r.link);
      // a body that is only a link to the article (x_news fills it for contract clients) adds nothing: the title opens the article
      if (full && url && /^\s*\[[^\]]*\]\([^)\s]*\)\s*$/.test(full)) full = null;
      if (full) { var md = el("div", { class: "md" }); md.innerHTML = T.md(full); box.appendChild(md); }        // T.md escapes all input and emits only whitelisted tags
      else if (sum || (!pubs.length && r.excerpt)) box.appendChild(el("div", { class: "e" }, sum || T.plain(r.excerpt)));
      if (pubs.length > 1) box.appendChild(el("div", { class: "news-pubs" }, pubs.map(function (p) {
        var to = T.safeUrl(p.url), text = T.plain(p.title);
        return el("div", null, [el("span", { class: "news-pub" }, T.plain(p.name)), el("span", { class: "news-age" }, T.fmtDate(p.date).slice(5)), to ? link(to, text) : el("span", null, text)]);
      })));
      var acts = el("div", { class: "news-acts" });
      function act(label, fn, title) { acts.appendChild(el("button", { class: "btn", type: "button", title: title || null, onclick: fn }, label)); }
      if (own && !T.DEMO) {
        companiesOf(r).forEach(function (c) { act(c.name + ": price and news that day", function () { openDay(c.symbol, r); }, c.symbol); });
        if (T.safeUrl(r.document) && /^https:\/\/www\.sec\.gov\//.test(r.document)) act("Read the filing here", function () { readFiling(r.document); });
      }
      if (url) acts.appendChild(link(url, "Open at " + (sourceOf(r) || "the source") + " \u2197", "btn"));
      if (!sum && !full && pubs.length < 2) box.appendChild(el("div", { class: "e" }, "The source gives a headline and no summary."));
      if (acts.childNodes.length) box.appendChild(acts);
      return box;
    }
    /** The companies a story leads to: those a list matched first, then the others its headline names. */
    function companiesOf(r) {
      var out = [], names = {};
      (r.companies || []).forEach(function (c) { if (c && c.symbol) names[c.symbol] = T.plain(c.name); });
      (r.matched_symbols || []).concat(Object.keys(names)).forEach(function (s) {
        if (typeof s === "string" && !out.some(function (c) { return c.symbol === s; })) out.push({ symbol: s, name: names[s] || s });
      });
      return out;
    }
    function chip(c, r, how) {
      var label = el("span", { class: how == null ? "news-co-name" : "news-tag news-match", title: how || c.name }, c.symbol);
      if (T.DEMO || !own) return label;
      return el("button", { class: "news-co", type: "button", "aria-haspopup": "menu", title: c.name + (how ? " · " + how : ""), onclick: function (e) {
        T.menu(e.currentTarget, hop(c.symbol, c.name, r).concat([{ label: theCompany() === c.symbol ? "All companies again" : "Only stories about " + c.symbol,
          onClick: function () { setCompany(theCompany() === c.symbol ? "" : c.symbol); } }]));
      } }, [label, meta.day ? null : moveNode(c.symbol)]);        // beside a past day, today's move would be read as that day's
    }
    function story(r, match) {
      var key = keyOf(r), url = T.safeUrl(r.url || r.link), title = T.plain(r.title || r.headline || "(untitled)");
      var rowNode = el("div", { class: "news-item" + (isNew(r) ? " is-new" : "") });
      var event = r.event_type ? T.plain(r.event_type) + (r.stage === "preview" || r.stage === "update" ? " " + r.stage : "") : "";      // a preview is not the result itself
      var src = sourceOf(r), n = Number(r.sources_n) || 0, flow = el("div", { class: "news-flow" });
      var t = url ? link(url, title, "t") : el("span", { class: "t", role: "button", tabindex: "0", onclick: function () { toggleOpen(rowNode, r, key); } }, title);
      var m = el("span", { class: "m" }, [src ? el("span", { class: "news-src" }, src) : null,
        n > 1 ? el("button", { class: "news-n", type: "button", title: "Show the sources with this story", onclick: function () { toggleOpen(rowNode, r, key); } }, n + " sources") : null,
        r.tag && r.tag !== "Official" ? el("span", { class: "news-tag", title: "Shown as a driver of the subject: " + r.tag }, T.plain(r.tag)) : null,
        r.kind === "official" || r.kind === "filing" || r.kind === "release" || r.tag === "Official" ? el("span", { class: "news-tag", title: r.kind === "release" ? "The company's own release" : "Primary source: the institution's own release" },
          r.kind === "filing" ? "Filing" : r.kind === "release" ? "Release" : "Official") : null,
        event && event !== "Filing" ? el("span", { class: "news-tag news-event", title: "Kind of event, read from the headline" }, event) : null]);
      var pills = el("span", { class: "news-syms" }), listed = match ? match.symbols : [];
      var how = !match ? null : MATCH[match.how] || (match.exact ? MATCH.exact : match.how ? "Company name in the headline" : "Ticker or company name in the text");
      var all = companiesOf(r), subject = String((host.eff() || {}).symbol || "").toUpperCase();
      if (match && !all.length) all = listed.map(function (s) { return { symbol: s, name: s }; });
      if (!match && own) all = all.filter(function (c) { return meta0().order === "theme" || c.symbol.split(".")[0] !== subject.split(".")[0] || !subjectCard(); });
      all.slice(0, 4).forEach(function (c) { pills.appendChild(chip(c, r, listed.indexOf(c.symbol) >= 0 ? how : null)); });
      if (all.length > 4) pills.appendChild(el("span", { class: "news-more", title: all.slice(4).map(function (c) { return c.symbol; }).join(", ") }, "+" + (all.length - 4)));
      [t, m, pills].forEach(function (x) { flow.appendChild(x); });
      if (!own && r.excerpt || !own && r.summary) flow.appendChild(el("div", { class: "e" }, T.plain(r.excerpt || r.summary)));
      var more = el("button", { class: "news-open", type: "button", "aria-expanded": "false", "aria-label": "More about this story", title: "Summary, sources and where it leads", onclick: function () { toggleOpen(rowNode, r, key); }, icon: "down" });
      [stampNode(r), flow, more].forEach(function (x) { rowNode.appendChild(x); });
      if (open.has(key)) { rowNode.appendChild(detail(r)); more.setAttribute("aria-expanded", "true"); }
      return rowNode;
    }
    function meta0() { return meta; }
    /** A card about one company: naming it on every line says nothing. */
    function subjectCard() { var p = host.eff() || {}; return !listOn() && (!p.subject || p.subject === "symbol") && !!p.symbol; }

    /** The answer's stories, those the filters keep, and what each is matched to. */
    function pick() {
      var matches = null;
      if (listOn() && !asks) matches = T.newsMatches(rows, list().symbols);
      else if (listOn()) { matches = new Map(); rows.forEach(function (r) { if (Array.isArray(r.matched_symbols)) matches.set(r, { symbols: r.matched_symbols, how: r.match_kind }); }); }
      shown = rows.filter(test(listOn() && !asks ? matches : null));
      return matches || new Map();
    }
    function coverage(c) {
      if (!c || !listOn()) return "";
      var none = Array.isArray(c.without_news_source) ? c.without_news_source : [];
      return [c.over_limit ? "Only the first " + (c.symbols - c.over_limit) + " of " + c.symbols + " symbols are followed." : "",
        c.waiting ? c.waiting + (c.waiting === 1 ? " company's own feed is" : " companies' own feeds are") + " read on the next refreshes." : "",
        none.length ? "No company news for " + none.join(", ") + "." : ""].filter(Boolean).join(" ");
    }
    /** The list at a glance: each company's move and its number of stories; a click shows its stories alone. */
    function strip() {
      var box = el("div", { class: "news-strip" }), syms = (list().symbols || []).slice(0, 25);
      syms.map(function (s) { return { s: s, n: rows.filter(function (r) { return about(r, s); }).length, m: Math.abs(sizeOf(moveOf(s))) }; })
        .sort(function (a, b) { return b.m - a.m || b.n - a.n; }).forEach(function (x) {
          var b = el("button", { class: "news-co", type: "button", title: x.s + ": " + x.n + (x.n === 1 ? " story" : " stories"), onclick: function () { setCompany(theCompany() === x.s ? "" : x.s); } },
            [el("span", { class: "news-co-name" }, x.s), moveNode(x.s), el("span", { class: "news-co-n" }, String(x.n))]);
          press(b, theCompany() === x.s); if (!x.n) b.classList.add("none");
          box.appendChild(b);
        });
      return box;
    }
    function dayLine(d) {
      var name = d.symbol, pct = d.chg_pct == null ? "" : (d.chg_pct * 100).toFixed(1) + "%", flat = !pct || !/[1-9]/.test(pct);
      if (flat) pct = pct.replace("-", ""); else if (d.chg_pct > 0) pct = "+" + pct;
      var text = d.day ? "Stories from the close before to the close of " + d.day + (d.city ? " (" + d.city + ")" : "") : "Stories since the last close";
      return el("div", { class: "news-day" }, [el("b", null, text), pct ? el("span", { class: flat ? null : d.chg_pct > 0 ? "up" : "down" }, name + " " + pct + (d.since ? " since " + d.since : " that day")) : null,
        el("span", null, "Same day, not a cause."), el("button", { class: "btn", type: "button", onclick: function () { pickDay(""); } }, "Latest news")]);
    }
    function lines(into, list_, matches) { list_.forEach(function (r) { into.appendChild(story(r, matches.get(r))); }); }
    /** Every theme shows three stories; the room left goes round the themes, one more story each, as long as all of them stay on the card. */
    function sections(into, matches) {
      var live = meta.sections.filter(function (s) { return shown.some(function (r) { return r.section === s.key; }); }), flow = el("div", { class: "news-sections" + (live.length < 2 ? " one" : "") });
      var blocks = live.map(function (s) {
        var mine = shown.filter(function (r) { return r.section === s.key; }), key = "section:" + s.key, all = open.has(key) || live.length < 3;
        var sec = el("section", { class: "news-sec" }, el("div", { class: "news-sec-h" }, [el("h4", null, s.name), el("span", { class: "news-watch" }, T.DEMO ? null : (s.watch || []).map(function (w) {
          return el("button", { class: "news-co", type: "button", title: "Chart " + w.name, onclick: function () { T.jumpTo({ dash: "d:markets", tab: "chart", group: "Symbol", value: w.symbol }); } },
            [el("span", { class: "news-co-name" }, w.name), moveNode(w.symbol)]);
        }))]));
        lines(sec, mine, matches);
        var items = Array.prototype.slice.call(sec.querySelectorAll(".news-item")), n = all ? items.length : Math.min(3, items.length);
        items.forEach(function (x, i) { x.hidden = i >= n; });
        flow.appendChild(sec);
        return { sec: sec, s: s, key: key, all: all, items: items, n: n };
      });
      function rest(b) {
        var old = b.sec.querySelector(".news-rest"), left = b.items.length - b.n;
        if (old) old.remove();
        if (live.length >= 3 && (left || b.all && b.n > 3)) b.sec.appendChild(el("button", { class: "news-rest", type: "button", onclick: function () { if (open.has(b.key)) open.delete(b.key); else open.add(b.key); paint(); } },
          b.all ? "Fewer" : left + " more on " + b.s.name));
      }
      blocks.forEach(rest);
      into.appendChild(flow);
      var room = function () { return into.scrollHeight <= into.clientHeight; }, going = into.clientHeight ? blocks.filter(function (b) { return b.n < b.items.length; }) : [];
      while (going.length && room()) going = going.filter(function (b) {
        b.items[b.n++].hidden = false; rest(b);
        if (!room()) { b.items[--b.n].hidden = true; rest(b); return false; }
        return b.n < b.items.length;
      });
    }
    function paint() {
      paintBar();
      if (!rows || !root) return;
      var scroller = root.querySelector(".news"), top = resetScroll ? 0 : (scroller ? scroller.scrollTop : 0);
      resetScroll = false;
      var matches = pick(), hid = hiding(), c = listOn() && asks && meta.coverage, body = el("div", { class: "news" + (byTheme() ? " by-theme" : "") });
      count.textContent = c ? rows.length + (rows.length === 1 ? " story" : " stories") + " · " + c.with_news + "/" + c.symbols + " symbols"
        : listOn() && !asks ? shown.length + "/" + rows.length + " stories" : "";
      var n = rows.filter(isNew).length;
      newer.classList.toggle("hidden", !own || T.DEMO || (!n && !fresh));
      newer.textContent = n + " new"; newer.title = "Published since your last visit, " + T.mtlParts(new Date(before)).slice(0, 16);
      press(newer, fresh);
      root.textContent = "";
      var said = coverage(meta.coverage);
      if (meta.day) root.appendChild(dayLine(meta.day));
      if (said) root.appendChild(el("div", { class: "news-cover" }, said));
      if (c) root.appendChild(strip());
      if (hid.length) root.appendChild(el("div", { class: "news-hid", role: "status" }, [el("span", null, "Filtered: " + hid.join(" · ") + " — " + shown.length + " of " + rows.length + " stories shown"),
        el("button", { class: "btn", type: "button", onclick: clearFilters }, "Clear")]));
      root.appendChild(body);
      if (!shown.length) body.appendChild(el("div", { class: "news-item news-wl-empty" }, listOn() && !asks && !hid.length ? "No stories match this watchlist." : "No story here passes the filter."));
      else if (byTheme()) sections(body, matches);
      else {
        var sure = meta.day ? shown.filter(function (r) { return !r.undated; }) : shown.slice(0, drawn), unsure = meta.day ? shown.filter(function (r) { return r.undated; }) : [];
        lines(body, sure, matches);
        if (unsure.length) {
          body.appendChild(el("div", { class: "news-undated" }, "Dated without a time: these may have come out before or after a close, so also on the day beside this one"));
          lines(body, unsure, matches);
        }
        if (!meta.day && shown.length > drawn) body.appendChild(el("button", { class: "news-rest", type: "button", onclick: function () { drawn += PAGE; paint(); } }, "Show " + Math.min(PAGE, shown.length - drawn) + " more"));
      }
      body.scrollTop = top;
    }
    function watched() {
      if (!own) return [];
      var out = listOn() ? (list().symbols || []).slice(0, 25) : [];
      if (byTheme()) (meta.sections || []).forEach(function (s) { (s.watch || []).forEach(function (w) { out.push(w.symbol); }); });
      shown.slice(0, 60).forEach(function (r) { companiesOf(r).slice(0, 4).forEach(function (c) { out.push(c.symbol); }); });
      return Array.from(new Set(out)).slice(0, 60);
    }
    function fillMoves() {
      movesFor(watched(), function () {
        if (!root || !root.isConnected) return;
        if (byTheme() && !root.contains(document.activeElement)) return paint();      // the moves make some headlines longer: fit the themes again
        var old = root.querySelector(".news-strip");
        if (old) old.replaceWith(strip());               // the largest move first, now that the moves are known
        Array.prototype.forEach.call(root.querySelectorAll(".news-mv"), function (n) { if (!n.textContent) n.replaceWith(moveNode(n.dataset.sym)); });
      });
    }
    paintBar();

    return {
      lists: function () { changed(false); },
      listOn: listOn, asksList: function () { return listOn() && asks; },
      /** What to ask for the list: null when the card asks for its own subject, "" for a list without symbols. */
      request: function (p) {
        if (!listOn() || !asks) return null;
        asked = symbols();
        if (!asked) return "";
        var monitor = p.mode === "monitor";              // as on the card itself, the feeds choice belongs to the monitor
        return { url: "/api/list-view/news", body: { symbols: asked, mode: monitor ? "monitor" : "top", feeds: monitor ? String(p.feeds || "all") : "all", hours: cfg.age || (p.hours == null ? "" : String(p.hours)) } };
      },
      /** The card's own parameters with the chosen age, which decides how far back is asked. */
      params: function (p) { return cfg.age && asks && !p.day ? Object.assign({}, p, { hours: cfg.age }) : p; },
      clear: function () { root = null; rows = null; shown = []; meta = {}; count.textContent = ""; newer.classList.add("hidden"); if (clock) { clearInterval(clock); clock = null; } if (sizer) { sizer.disconnect(); sizer = null; } },
      rows: function () { return shown; },
      empty: function (m) { return listOn() && asks ? coverage((m || {}).coverage) : ""; },
      dayLine: function (d) { return d ? dayLine(d) : null; },
      render: function (body, got, m) {
        rows = got.slice(); meta = m || {};
        if (meta.order !== "rank" && meta.order !== "theme") rows.sort(function (a, b) { return String(b.date || "").localeCompare(String(a.date || "")); });
        before = own && !T.DEMO ? visit(Date.now()) : 0;
        root = el("div", { class: "news-root" });
        body.appendChild(root);
        paint();
        if (sizer) sizer.disconnect();
        sizer = null;
        if (byTheme()) {                                   // the lines a theme gets depend on the height the card has: its footer, a resize
          var high = root.clientHeight, refit = function () { if (root && root.isConnected && root.clientHeight && root.clientHeight !== high) { high = root.clientHeight; paint(); } };
          sizer = new ResizeObserver(refit);
          sizer.observe(root);
          setTimeout(refit, 0);
        }
        fillMoves();
        if (place) { var s = root.querySelector(".news"); if (s) s.scrollTop = place.scroll || 0; place = null; }
        if (clock) clearInterval(clock);
        clock = setInterval(function () {
          if (!root || !root.isConnected || document.hidden) return;
          Array.prototype.forEach.call(root.querySelectorAll(".news-age[data-at]"), function (n) { n.textContent = ageText(Math.max(0, Date.now() - Number(n.dataset.at))); });
        }, 60000);
      },
      /** Where the reader is, for the terminal's Back button. */
      place: function () {
        var s = root && root.querySelector(".news");
        return { scroll: s ? s.scrollTop : 0, open: Array.from(open), drawn: drawn, fresh: fresh, company: company };
      }
    };
  };
})(window.T = window.T || {});
