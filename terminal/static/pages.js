/* Which pages a person sees. They say who they are, what they follow and how much they want to see; each page says what it is about (P() in
   scripts/dashboards/dsl.py, sent as `guide`); the choice follows from the two. Nothing here changes a page: a page that is not chosen only
   leaves the list on the left and the row of tabs, and every way to it stays open.
   Kept in the saved state as ui.setup = {v, all, who, follow, where, much, own, before, known}: all = every page is shown whatever the answers say,
   own = what was ticked by hand ({"d:rates": 1, "d:rates/auctions": 0}), before = the ticks that "Show everything" put aside, known = the pages there were. */
(function (T) {
  "use strict";
  var el = T.el;

  // ---------- what can be answered ----------
  var TOPICS = [
    { id: "shares", name: "Shares", first: ["d:eq-company", "overview"] }, { id: "funds", name: "Funds & ETFs", first: ["d:etfs", "etf-search-movers"] },
    { id: "bonds", name: "Bonds & rates", first: ["d:rates", "global"] }, { id: "fx", name: "Currencies", first: ["d:fx", "board"] },
    { id: "commodities", name: "Commodities", first: ["d:commodities", "board"] }, { id: "crypto", name: "Crypto", first: ["d:crypto", "board"] },
    { id: "options", name: "Options", first: ["d:options", "chain"] }, { id: "economy", name: "The economy", first: ["d:macro-us", "overview"] },
    { id: "politics", name: "U.S. politics", first: ["d:congress", "this-week"] }
  ];
  var REGIONS = [{ id: "us", name: "United States" }, { id: "canada", name: "Canada" }, { id: "nordic", name: "Nordics" }, { id: "euro", name: "Euro area" }, { id: "world", name: "Other countries" }];
  var MUCH = [{ id: 1, name: "Essentials" }, { id: 2, name: "More" }, { id: 3, name: "All details" }];
  /** follow: what is ticked with the card. aside: of these, what this person only needs the simpler pages of. ways: how they work (WAYS in dsl.py).
      where: markets besides the United States and one's own. first: the page the terminal opens with. */
  var CARDS = [
    { id: "new", group: "Investing and trading", name: "New to this", hint: "The basics, with a line on what each page is for", follow: ["shares", "funds"], ways: [], much: 1, first: ["d:markets", "overview"] },
    { id: "invest", group: "Investing and trading", name: "Long-term investor or adviser", hint: "Funds, shares, dividends, wealth management", follow: ["shares", "funds", "bonds", "economy"], aside: ["bonds", "economy"], ways: ["research", "income"], much: 2, first: ["d:markets", "overview"] },
    { id: "trade", group: "Investing and trading", name: "Share trader", hint: "Swing and day trading, by price and news", follow: ["shares"], ways: ["trade", "news"], much: 2, first: ["d:eq-screen", "screener-movers"] },
    { id: "options", group: "Investing and trading", name: "Options trader", hint: "Chains, volatility and the shares behind them", follow: ["shares", "options"], ways: ["trade"], much: 2, first: ["d:options", "chain"] },
    { id: "crypto", group: "Investing and trading", name: "Crypto", hint: "Coins, funding rates and options on them", follow: ["crypto"], ways: ["trade"], much: 3, first: ["d:crypto", "board"] },
    { id: "goods", group: "Investing and trading", name: "Commodities or currencies", hint: "Energy, metals, crops, exchange rates", follow: ["fx", "commodities", "economy"], aside: ["economy"], ways: ["trade"], where: ["world"], much: 3, first: ["d:commodities", "board"] },
    { id: "analyse", group: "Research, banking and risk", name: "Company analyst", hint: "Equity research, banking, corporate finance", follow: ["shares"], ways: ["research"], much: 3, first: ["d:eq-company", "overview"] },
    { id: "bonds", group: "Research, banking and risk", name: "Fixed income or credit", hint: "Rates, spreads, auctions, treasury", follow: ["bonds", "economy"], aside: ["economy"], ways: ["research", "picture"], where: ["euro", "world"], much: 3, first: ["d:rates", "global"] },
    { id: "cross", group: "Research, banking and risk", name: "Portfolio, risk or sales", hint: "All markets side by side", follow: ["shares", "funds", "bonds", "fx", "commodities", "crypto", "options", "economy"], aside: ["crypto"], ways: ["picture"], where: ["euro", "world"], much: 2, first: ["d:markets", "overview"] },
    { id: "study", group: "Research, banking and risk", name: "Economist or journalist", hint: "The economy, politics, raw data. Also for study", follow: ["bonds", "economy", "politics"], aside: ["bonds"], ways: ["research", "news", "picture", "data"], where: ["euro", "world"], much: 3, first: ["d:macro-country", "country-monitor"] }
  ];
  var ids = function (list) { return list.map(function (x) { return x.id; }); };
  var card = function (id) { return CARDS.find(function (c) { return c.id === id; }); };
  var both = function (a, b) { return a.concat(b.filter(function (x) { return a.indexOf(x) < 0; })); };

  /** The markets a person starts with besides the United States: that of the region their browser speaks for (en-CA, de-DE), and that of the clock of the
      computer, for the many who read English elsewhere. Asked of nobody, sent nowhere. */
  function home() {
    var market = function (land) { return /^CA$/.test(land) ? "canada" : /^(SE|DK|FI|NO|IS|FO|GL|AX)$/.test(land) ? "nordic" : /^(DE|FR|ES|IT|NL|BE|AT|PT|IE|GR|LU|SK|SI|EE|LV|LT|MT|HR|BG|CY|MC|SM|VA|AD)$/.test(land) ? "euro" : /^(US|PR)?$/.test(land) ? "" : "world"; };
    var land = (navigator.languages || []).concat(navigator.language || "").map(function (l) { return (/^[a-z]{2,3}(?:-[a-z]{4})?-([a-z]{2})\b/i.exec(l) || ["", ""])[1].toUpperCase(); }).filter(Boolean)[0] || "", zone = "";
    try { zone = Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch (e) { zone = ""; }      // lt-allow: no time zone, so the language alone says it
    return both([market(land)], [market(ZONES.find(function (z) { return z[1].test(zone); })[0])]).filter(Boolean);
  }
  var ZONES = [
    ["CA", /^(America\/(Toronto|Montreal|Vancouver|Edmonton|Calgary|Winnipeg|Regina|Halifax|Moncton|St_Johns|Whitehorse|Yellowknife|Iqaluit|Glace_Bay|Goose_Bay|Thunder_Bay|Nipigon|Atikokan|Dawson|Dawson_Creek|Inuvik|Rankin_Inlet|Resolute|Swift_Current|Creston|Fort_Nelson|Rainy_River|Cambridge_Bay|Blanc-Sablon)|Canada\/.+)$/],
    ["SE", /^(Europe\/(Stockholm|Copenhagen|Helsinki|Oslo|Mariehamn)|Atlantic\/(Reykjavik|Faroe))$/],
    ["DE", /^Europe\/(Berlin|Paris|Madrid|Rome|Amsterdam|Brussels|Vienna|Lisbon|Dublin|Athens|Luxembourg|Bratislava|Ljubljana|Tallinn|Riga|Vilnius|Malta|Zagreb|Sofia|Busingen|Monaco|Vatican|San_Marino|Andorra)$|^Asia\/Nicosia$/],
    ["US", /^(America\/(New_York|Chicago|Denver|Los_Angeles|Phoenix|Detroit|Anchorage|Boise|Juneau|Indiana\/.+|Indianapolis|Kentucky\/.+|Louisville|Menominee|Nome|North_Dakota\/.+|Adak|Sitka|Yakutat|Metlakatla|Puerto_Rico)|Pacific\/Honolulu|US\/.+|UTC|Etc\/.+|GMT)?$/],
    ["GB", /./]
  ];
  /** The answers that come with these cards. */
  function filled(who) {
    var all = who.map(card).filter(Boolean), sum = function (k) { return all.reduce(function (a, c) { return both(a, c[k] || []); }, []); };
    return { who: ids(all), follow: ids(TOPICS).filter(function (t) { return sum("follow").indexOf(t) >= 0; }), where: ids(REGIONS).filter(function (r) { return both(both(["us"], home()), sum("where")).indexOf(r) >= 0; }),
      much: who.indexOf("new") >= 0 ? 1 : Math.max.apply(null, all.map(function (c) { return c.much; }).concat(1)) };
  }
  /** What the saved state says, with nothing in it that this program does not know. Null: never answered. */
  function clean(raw) {
    var plain = function (o) { return !!o && typeof o === "object" && !Array.isArray(o); };
    if (!plain(raw)) return null;
    var only = function (list, of) { return Array.isArray(list) ? ids(of).filter(function (x) { return list.indexOf(x) >= 0; }) : []; };
    var ticks = function (o) { var out = {}; if (plain(o)) Object.keys(o).forEach(function (k) { if (o[k] === 0 || o[k] === 1) out[k] = o[k]; }); return out; };
    return { v: 1, all: raw.all === true, who: Array.isArray(raw.who) ? raw.who.filter(function (id, i, all) { return card(id) && all.indexOf(id) === i; }) : [], follow: only(raw.follow, TOPICS), where: only(raw.where, REGIONS),
      much: [1, 2, 3].indexOf(raw.much) >= 0 ? raw.much : 2, own: ticks(raw.own), before: ticks(raw.before), known: Array.isArray(raw.known) ? raw.known.filter(function (x) { return typeof x === "string"; }) : [] };
  }
  /** Do the answers want a page that is about this? */
  function wants(setup, about) {
    if (setup.all || !about) return true;
    if (about.where.length && !about.where.some(function (r) { return setup.where.indexOf(r) >= 0; })) return false;
    var who = setup.who.map(card), ways = who.reduce(function (a, c) { return both(a, c.ways); }, []);
    return about.for.some(function (x) {
      var topic = x[0], aside = topic !== "all" && who.some(function (c) { return (c.aside || []).indexOf(topic) >= 0; }) && who.every(function (c) { return c.follow.indexOf(topic) < 0 || (c.aside || []).indexOf(topic) >= 0; });
      return (topic === "all" || setup.follow.indexOf(topic) >= 0) && x[1] <= Math.max(1, setup.much - (aside ? 1 : 0)) && (!x[2].length || x[2].some(function (w) { return ways.indexOf(w) >= 0; }));
    });
  }
  T.pageRules = { TOPICS: TOPICS, REGIONS: REGIONS, MUCH: MUCH, CARDS: CARDS, filled: filled, clean: clean, wants: wants };

  /**
   * page: what app.js hands over {S, generated(), hand(id, tab) (did a person change this tab?), gone(id) (the tabs they deleted), renamed(id, tab), open(dash, tab), show() (this
   * page), worked() (is anything saved here?), changed() (draw the list on the left and the tabs again), putBack(id, tab), sources() (are there pages by data source?)}.
   */
  T.choosePages = function (page) {
    var S = page.S, host = null, panel = null, ticking = false, first = false, offered = false, controls = [];
    function setup() { return clean((S.state.ui || {}).setup); }
    function guide(id) { return (S.guide || {})[id]; }
    /** What was ticked by hand: also under the name a page had before. */
    function ticked(own, id, tab) {
      var k = id + "/" + tab;
      if (k in own) return own[k];
      var old = Object.keys(own).filter(function (x) { return x.indexOf(id + "/") === 0 && page.renamed(id, x.slice(id.length + 1)) === tab; }).map(function (x) { return own[x]; });
      return old.length ? Math.max.apply(null, old) : id in own ? own[id] : null;
    }
    function shows(id, tab, now) {
      now = now || setup();
      if (!now || id.indexOf("user:") === 0) return true;
      var about = guide(id), own = now.own, by;
      if (id.indexOf("app:") === 0 || id === "sources") return "sources" in own ? own.sources === 1 : now.all || wants(now, { for: [["all", 3, ["data"]]], where: [] });
      if (!about || !about[tab]) return true;                         // a tab of one's own, or a set of pages that says nothing about itself
      by = ticked(own, id, tab);
      return by != null ? by === 1 : now.all || page.hand(id, tab) || wants(now, about[tab]);
    }
    /** The tabs of a dashboard that are among one's pages. */
    function tabsOf(d, now) { now = now || setup(); return left(d).filter(function (t) { return shows(d.id, t.id, now); }); }
    /** Its tabs without those a person deleted, which stay deleted whatever is chosen here. */
    function left(d) { var gone = page.gone(d.id); return gone.length ? d.tabs.filter(function (t) { return gone.indexOf(t.id) < 0; }) : d.tabs; }
    function shipped() { return page.generated().filter(function (d) { return d.id.indexOf("d:") === 0; }); }
    function has(d, now) { return tabsOf(d, now).length > 0; }
    function count(now) {
      var all = shipped(), sum = function (list, of) { return list.reduce(function (n, d) { return n + of(d); }, 0); };
      return { shown: all.filter(function (d) { return has(d, now); }).length, of: all.length, tabs: sum(all, function (d) { return tabsOf(d, now).length; }), ofTabs: sum(all, function (d) { return left(d).length; }) };
    }
    /** The page to begin with: that of the first card, else of the first thing followed, else the first there is. */
    function opens(now) {
      var there = function (at) { var d = shipped().find(function (x) { return x.id === at[0]; }); return !!d && tabsOf(d, now).some(function (t) { return t.id === at[1]; }); };
      var topics = TOPICS.filter(function (t) { return now.follow.indexOf(t.id) >= 0; }), all = now.who.map(function (id) { return card(id).first; }).concat(topics.map(function (t) { return t.first; }), [["d:markets", "overview"]]);
      return all.find(there) || shipped().filter(function (d) { return has(d, now); }).map(function (d) { return [d.id, tabsOf(d, now)[0].id]; })[0] || ["d:markets", "overview"];
    }
    function named(at) { var d = shipped().find(function (x) { return x.id === at[0]; }), t = d && d.tabs.find(function (x) { return x.id === at[1]; }); return d ? d.name + (t ? " › " + t.name : "") : ""; }
    /** The order of the list on the left: where the terminal opens, the overview, the news for those who work by it, what is followed most, the rest. Within a section the same. */
    function rank(d, now) {
      var at = opens(now), who = now.who.map(card);
      if (d.id === at[0]) return 0;
      if (d.section === "overview" || d.id === "d:news" && who.some(function (c) { return c.ways.indexOf("news") >= 0; })) return 1;
      return Math.min.apply(null, tabsOf(d, now).map(function (t) {
        return Math.min.apply(null, ((guide(d.id) || {})[t.id] || { for: [] }).for.map(function (x) { return now.follow.indexOf(x[0]) < 0 ? 4 : who.some(function (c) { return (c.aside || []).indexOf(x[0]) >= 0; }) ? 3 : 2; }).concat(4));
      }).concat(4));
    }
    function ordered(list) {
      var now = setup();
      if (!now || now.all) return list;
      var by = new Map(list.map(function (d) { return [d, rank(d, now)]; })), sec = {};
      by.forEach(function (r, d) { sec[d.section] = Math.min(r, d.section in sec ? sec[d.section] : 9); });
      return list.slice().sort(function (a, b) { return a.section === b.section ? (by.get(a) === 0 ? 0 : 1) - (by.get(b) === 0 ? 0 : 1) : sec[a.section] - sec[b.section]; });
    }
    function everyKey() { return shipped().reduce(function (a, d) { return a.concat(d.tabs.map(function (t) { return d.id + "/" + t.id; })); }, []); }

    /** Keep these answers. what: the changed fields. */
    function keep(what) {
      if (S.stateBroken) return;
      var now = Object.assign(setup() || clean({}), what);
      if (!now.known.length) now.known = everyKey();
      if (!now.all) delete now.all;
      if (!Object.keys(now.before).length) delete now.before;
      (S.state.ui = S.state.ui || {}).setup = now;
      T.saveState();
      page.changed();
      paint();
    }
    function everything() { var now = setup(); keep({ all: true, own: {}, before: now && Object.keys(now.own).length ? now.own : now ? now.before : {} }); }
    /** Ticks set by hand: {key: 1 or 0}. A dashboard ticked as a whole takes its tabs along, also those still to come. */
    function tick(id, tab, on) {
      var own = Object.assign({}, (setup() || clean({ all: true })).own);
      if (tab) own[id + "/" + tab] = on ? 1 : 0;
      else { Object.keys(own).forEach(function (k) { if (k.indexOf(id + "/") === 0) delete own[k]; }); own[id] = on ? 1 : 0; }
      keep(Object.assign({ own: own }, setup() ? {} : { all: true }));
    }

    // ---------- the page ----------
    function pick(id, more) {
      var now = setup(), who = now && !now.all ? now.who : [];
      if (more) {
        var next = filled(who.concat(id));
        return keep({ all: false, who: next.who, follow: ids(TOPICS).filter(function (t) { return both(now.follow, card(id).follow).indexOf(t) >= 0; }), where: both(now.where, next.where), much: id === "new" ? 1 : Math.max(now.much, card(id).much) });
      }
      if (who.indexOf(id) >= 0 && who.length > 1) return keep(filled(who.filter(function (x) { return x !== id; })));
      if (who.length === 1 && who[0] === id) return;                    // chosen already: what was adjusted stays
      keep(Object.assign({ all: false }, filled([id])));
    }
    /** One answer changed. Without a card the others are open: the markets of filled(), and every topic unless it is a topic that was pressed. */
    function swap(k, id) {
      var now = setup(), blank = !now || now.all && !now.who.length && !now.follow.length, base = blank ? { all: false, follow: k === "follow" ? [] : ids(TOPICS), where: filled([]).where, much: 2 } : { all: false, [k]: now[k] };
      if (k === "much") base.much = id;
      else base[k] = base[k].indexOf(id) < 0 ? base[k].concat(id) : blank ? base[k] : base[k].filter(function (x) { return x !== id; });
      keep(base);
    }
    /** A thing to press that says whether it is on. Drawn once: only its state changes, so the keyboard stays where it is. */
    function toggle(attrs, kids, on, act) { var b = el("button", Object.assign({ type: "button", onclick: act }, attrs), kids); controls.push(function (now) { b.setAttribute("aria-pressed", String(!!now && !now.all && on(now))); }); return b; }
    function cards() {
      return ["Investing and trading", "Research, banking and risk"].map(function (g) {
        return el("section", { role: "group", "aria-label": g }, [el("h2", null, g), el("div", { class: "pg-cards" }, CARDS.filter(function (c) { return c.group === g; }).map(function (c) {
          var also = el("button", { class: "icon-btn pg-also", type: "button", icon: "plus", title: "Add “" + c.name + "” to what you chose", "aria-label": "Also " + c.name, onclick: function () { box.querySelector(".pg-card").focus(); pick(c.id, true); } });
          controls.push(function (now) { also.hidden = !now || now.all || !now.who.length || now.who.indexOf(c.id) >= 0 || now.who.length > 1; });
          var box = el("div", { class: "pg-cell" }, [toggle({ class: "pg-card", "data-card": c.id }, [el("b", null, c.name), el("span", null, c.hint)], function (now) { return now.who.indexOf(c.id) >= 0; }, function () { pick(c.id); }), also]);
          return box;
        }))]);
      });
    }
    function chips(k, list, name) {
      return el("div", { class: "pg-chips", role: "group", "aria-label": name }, list.map(function (x) { return toggle({ class: "chip", "data-id": x.id }, x.name, function (now) { return now[k].indexOf(x.id) >= 0; }, function () { swap(k, x.id); }); }));
    }
    function go() { var at = opens(setup() || clean({ all: true })); first = false; page.open(at[0], at[1]); }

    function summary(now) {
      var n = count(now), all = !now || now.all;
      return el("div", { class: "pg-sum", role: "status" }, [el("b", null, all && n.shown === n.of && n.tabs === n.ofTabs ? "All " + n.of + " dashboards" : n.shown + " of " + n.of + " dashboards"),
        el("span", null, (n.tabs === n.ofTabs ? n.ofTabs : n.tabs + " of " + n.ofTabs) + " pages" + (now && n.shown ? ". Opens with " + named(opens(now)) : ""))]);
    }
    function sections(draw) {
      return S.sections.filter(function (s) { return s.id !== "sources"; }).map(function (s) { return [s, shipped().filter(function (d) { return d.section === s.id; })]; }).filter(function (x) { return x[1].length; }).map(draw);
    }
    /** The result in words: what is shown, with its tabs, and the names of the rest. */
    function result(now) {
      var out = shipped().filter(function (d) { return !has(d, now); });
      return [el("ul", { class: "pg-list" }, ordered(shipped().filter(function (d) { return has(d, now); })).map(function (d) {
        return el("li", null, [el("b", null, d.name), el("span", null, tabsOf(d, now).map(function (t) { return t.name; }).join(" · "))]);
      })), out.length ? el("p", { class: "pg-out" }, "Left out: " + out.map(function (d) { return d.name; }).join(", ") + ".") : null];
    }
    function box(name, on, some, act, line, off) {
      var i = el("input", { type: "checkbox", checked: on, disabled: off, "data-key": act.key, onchange: function () { act(i.checked); } });
      i.indeterminate = !on && some;
      return el("label", null, [i, el("span", null, [name, line ? el("small", null, line) : null])]);
    }
    /** Every page with its tick and what it is for. */
    function ticks(now) {
      function set(id, tab) { var f = function (on) { tick(id, tab, on); }; f.key = id + (tab ? "/" + tab : ""); return f; }
      return [el("div", { class: "pg-ticks" }, sections(function (x) {
        return el("section", { role: "group", "aria-label": x[0].name }, [el("h3", null, x[0].name)].concat(x[1].map(function (d) {
          var on = tabsOf(d, now), gone = page.gone(d.id);
          return el("fieldset", null, [el("legend", null, box(d.name, on.length === left(d).length, on.length > 0, set(d.id)))].concat(d.tabs.map(function (t) {
            if (gone.indexOf(t.id) >= 0) return el("div", { class: "pg-gone" }, [el("span", null, t.name + ": you deleted this tab"), el("button", { class: "btn", type: "button", onclick: function () { page.putBack(d.id, t.id); } }, "Put it back")]);
            return box(t.name, on.indexOf(t) >= 0, false, set(d.id, t.id), ((guide(d.id) || {})[t.id] || {}).line);
          })));
        })));
      }).concat(page.sources() ? el("section", { role: "group", "aria-label": "By data source" }, [el("h3", null, "By data source"), el("fieldset", null, el("legend", null, box("All functions of each source, unsorted", shows("sources", "", now), false, set("sources"))))]) : []))];
    }
    function paint() {
      if (!host) return;
      var now = setup(), at = document.activeElement, key = at && at.dataset && at.dataset.key, mine = now ? Object.keys(now.own).length : 0, top = panel.scrollTop;
      controls.forEach(function (f) { f(now); });
      function foot(label, act, title) { return el("button", { class: "btn", type: "button", title: title, onclick: act }, label); }
      T.keepFocus(panel, function () {
        panel.textContent = "";
        panel.append.apply(panel, [el("div", { class: "pg-top" }, [summary(now),
          !now ? null : foot(ticking ? "Only the result" : "Tick page by page", function () { ticking = !ticking; host.classList.toggle("ticking", ticking); paint(); }),
          mine ? foot("Undo my " + (mine === 1 ? "tick" : mine + " ticks"), function () { keep({ own: {} }); }, "Back to what the answers on the left propose") : null])]
          .concat(!now ? el("p", null, "Every page is shown. Choose what describes you and see here what stays.") : ticking ? ticks(now) : result(now)).filter(Boolean));
      }, key && function () { return panel.querySelector('[data-key="' + key + '"]'); });
      panel.scrollTop = top;
    }
    function build() {
      var again, enter = el("button", { class: "btn primary pg-go", type: "button", onclick: go }, "Open my terminal");
      var says = el("p");
      controls = [];
      controls.push(function (now) { says.textContent = now && !now.all && now.who.length === 1 ? "That is enough. Press + if a second one fits too." : "One choice is enough. Change it at any time."; });
      controls.push(function (now) { enter.disabled = !now; again.hidden = !now || !now.all || !now.who.length; });
      again = el("button", { class: "btn", type: "button", onclick: function () { var now = setup(); keep({ all: false, own: now.before, before: {} }); } }, "Use my answers again");
      var n = count(clean({ all: true })), every = toggle({ class: "pg-card pg-all", title: "Every page, whatever you chose" }, [el("b", null, "Show everything"), el("span", null, "All " + n.of + " dashboards with " + n.ofTabs + " pages")], function () { return false; }, function () { var leave = first; everything(); if (leave) go(); });
      controls.push(function (now) { every.setAttribute("aria-pressed", String(!!now && now.all && !Object.keys(now.own).length)); });
      return el("div", { class: "pg-ask" }, [el("div", { class: "pg-head" }, [el("div", null, [el("h1", null, "What describes you best?"), says]), every])].concat(cards(), [
        el("h2", null, "What you follow"), chips("follow", TOPICS, "What you follow"), chips("where", REGIONS, "Markets"),
        el("h2", null, "How much you want to see"), el("div", { class: "seg", role: "group", "aria-label": "How much you want to see" }, MUCH.map(function (m) { return toggle({ "data-much": m.id }, m.name, function (now) { return now.much === m.id; }, function () { swap("much", m.id); }); })),
        el("div", { class: "pg-foot" }, [enter, again])]));
    }
    function arrows(e) {                                              // through the cards and the chips, like through any list
      var d = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key], from = e.target.closest(".pg-cards .pg-card, .chip, .seg button"), all, to;
      if (!d || !from) return;
      all = [].slice.call(host.querySelectorAll(from.matches(".pg-card") ? ".pg-cards .pg-card" : from.matches(".chip") ? ".chip" : ".seg button"));
      if (from.matches(".pg-card") && /Up|Down/.test(e.key)) d *= 2;
      to = all[all.indexOf(from) + d];
      if (to) { e.preventDefault(); to.focus(); }
    }

    return {
      shows: shows, tabsOf: tabsOf, ordered: ordered, tick: tick, everything: everything, active: function () { var now = setup(); return !!now && (!now.all || Object.keys(now.own).length > 0); },
      /** begin: a new installation, nothing was asked yet. */
      show: function (into, begin) {
        if (host) this.hide(true);
        first = !!begin; ticking = !first && !!setup() && (setup().who.length > 0 || Object.keys(setup().own).length > 0);
        panel = el("div", { class: "pg-seen", role: "region", "aria-label": "Your pages" });
        host = el("div", { id: "pages", class: "pg" + (ticking ? " ticking" : "") }, [build(), panel]);
        host.addEventListener("keydown", arrows);
        into.append(host);
        paint();
      },
      /** again: it is only drawn anew. Leaving it for the first time without an answer means everything. */
      hide: function (again) {
        if (!host) return;
        host.remove(); host = panel = null; controls = [];
        if (!again && first && !setup()) keep({ all: true });
        first = false;
      },
      again: function () { if (host) paint(); },
      /** The first card, for the keyboard. */
      focus: function () { return host && (host.querySelector(".pg-card[aria-pressed=true]") || host.querySelector(".pg-cards .pg-card")); },
      /** What the foot of the list on the left says. */
      row: function () {
        var now = setup(), n = count(now), out = [], fresh, link = function (label, act, title) { return el("button", { class: "link-btn", type: "button", title: title, onclick: act }, label); };
        if (!n.of || S.stateBroken) return out;
        if (!now && (offered || page.worked() && !told())) {             // saved work from before there was a choice: said once, and never in the way
          offered = true;
          out.push(el("div", { class: "side-note" }, [el("span", null, "New: show only the pages you need."), link("Choose", function () { offered = false; page.show(); }), el("button", { class: "icon-btn", type: "button", icon: "close", title: "No, thanks", "aria-label": "No, thanks: keep every page", onclick: function () { offered = false; keep({ all: true }); } })]));
        }
        if (now && !now.all && (fresh = news(now)).length) {
          out.push(el("div", { class: "side-note" }, [el("span", null, "New among your pages: "), el("span", { class: "side-new" }, fresh.slice(0, 4).map(function (at) { return link(named(at), function () { page.open(at[0], at[1]); }); }).concat(fresh.length > 4 ? el("span", null, "and " + (fresh.length - 4) + " more") : [])),
            el("button", { class: "icon-btn", type: "button", icon: "close", title: "Seen", "aria-label": "Seen", onclick: function () { keep({ known: everyKey() }); } })]));
        }
        out.push(el("div", { class: "side-count" }, [el("span", null, n.shown === n.of && n.tabs === n.ofTabs ? "All " + n.of + " dashboards" : n.shown + " of " + n.of + " shown"),
          link(n.tabs === n.ofTabs ? "Choose" : "Change", page.show, "Choose which pages you see"), n.tabs === n.ofTabs ? null : link("Show all", everything, "Every page of the terminal")]));
        return out;
      },
      /** What stands above the cards of this page: that it is not among one's pages, and for those who see the essentials what it is for. */
      line: function (d, tab) {
        var now = setup(), about = d && (guide(d.id) || {})[tab.id];
        if (!now || !about) return null;
        var in_ = shows(d.id, tab.id, now), says = now.all || now.much > 1 ? "" : about.line;
        if (in_ && !says) return null;
        return [says ? el("span", null, says) : null, in_ ? null : el("span", null, "This page is not in your list."), in_ ? null : el("button", { class: "btn", type: "button", onclick: function () { tick(d.id, tab.id, true); T.toast(d.name + " › " + tab.name + " is in your list now."); } }, "Keep it")];
      },
      seen: function (id, tab) { var now = setup(); if (now && !now.all && news(now).some(function (at) { return at[0] === id && at[1] === tab; })) keep({ known: now.known.concat(id + "/" + tab) }); }
    };
    /** Was the choice offered in this browser before? From now on it was. Not in the saved state: reading a page saves nothing. */
    function told() { try { var was = localStorage.getItem("lt.pages.offered"); localStorage.setItem("lt.pages.offered", "1"); return !!was; } catch (e) { return false; } }      // lt-allow: no storage, so it is offered again
    /** Pages that an update brought and the answers want. A page under a new name is not new. */
    function news(now) {
      if (!now.known.length || S.dashboardsShown === "earlier") return [];
      var known = now.known.map(function (k) { var i = k.indexOf("/"), id = k.slice(0, i), t = k.slice(i + 1); return id + "/" + (page.renamed(id, t) || t); });
      return everyKey().filter(function (k) { return known.indexOf(k) < 0; }).map(function (k) { return k.split("/"); }).filter(function (at) { var about = (guide(at[0]) || {})[at[1]]; return about && !about.rest && shows(at[0], at[1], now); });
    }
  };
})(window.T);
