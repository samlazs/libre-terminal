/* Settings: one dialog for keys, look, AI, data and help; the shortcut keys, listed from the same table that answers them; and the
   report of a wrong number, which is only ever a text on this page until the reader posts it. */
(function (T) {
  "use strict";
  var el = T.el, REPO = "https://github.com/samlazs/libre-terminal", page = {}, open = null;

  // ---------- shortcut keys ----------
  var MOD = /Mac|iPhone|iPad/.test(navigator.platform || "") ? "⌘" : "Ctrl", keys = [];
  /** group: heading in the list. on: "/", "mod+k", "mod+shift+a"… run: what it does; without it another part of the page answers the key. */
  T.shortcut = function (group, on, does, run) { keys.push({ group: group, on: [].concat(on), does: does, run: run || null }); };
  T.shortcuts = function () { return keys.slice(); };
  function matches(spec, e) {
    var mod = spec.indexOf("mod+") === 0, shift = spec.indexOf("shift+") >= 0, k = spec.replace("mod+", "").replace("shift+", "");
    if (mod) return (e.ctrlKey || e.metaKey) && !e.altKey && e.shiftKey === shift && String(e.key).toLowerCase() === k;
    // [ and ] need AltGr on many keyboards: the browser then reports Ctrl and Alt as held, and the sign itself as the key
    var alt = e.getModifierState && e.getModifierState("AltGraph");
    return (alt || !e.ctrlKey && !e.altKey) && !e.metaKey && (e.key === k || /^[a-z]$/.test(k) && !e.shiftKey && String(e.key).toLowerCase() === k);
  }
  document.addEventListener("keydown", function (e) {
    var at = e.target || {}, typing = /^(INPUT|TEXTAREA|SELECT)$/.test(at.tagName || "") || at.isContentEditable;
    if (e.defaultPrevented || e.isComposing) return;
    var spec = null, hit = keys.find(function (s) { return s.run && (spec = s.on.find(function (o) { return !(typing && o.indexOf("mod+") < 0) && matches(o, e); })); });
    if (!hit) return;
    var behind = !!document.querySelector(".modal-bg");
    if (behind && spec.indexOf("mod+") < 0) return;
    e.preventDefault();                                        // the browser's own Ctrl+K or Ctrl+G does not come up either
    if (!behind) hit.run();
  });
  function caps(on) {
    return on.reduce(function (all, spec, i) {
      if (i) all.push(" or ");
      spec.split("+").forEach(function (k, n) { if (n) all.push("+"); all.push(el("kbd", null, { mod: MOD, shift: "Shift", alt: "Alt", ctrl: "Ctrl" }[k] || (/^[a-z]$/.test(k) ? k.toUpperCase() : k))); });
      return all;
    }, []);
  }

  // ---------- the dialog ----------
  function head(text) { return el("h3", { class: "set-h" }, text); }
  function button(text, fn, kind) { return el("button", { class: "btn" + (kind ? " " + kind : ""), type: "button", onclick: fn }, text); }
  function row(name, note, acts) { return el("div", { class: "set-row" }, [el("div", { class: "set-what" }, [el("b", null, name), note ? el("span", { class: "muted" }, note) : null]), el("div", { class: "key-acts" }, acts)]); }
  function link(href, text) { return el("a", { class: "help-link", href: href, target: "_blank", rel: "noopener noreferrer" }, text + " ↗"); }

  function look(into) {
    into.append(row("Look of the terminal", "Changes at once. Figures, cards and layouts stay as they are.", T.appearance.switcher()));
    T.appearance.paint();
  }

  function data(into) {
    var top = el("div");
    function services() {                                      // a restart begins and ends while one looks at it
      if (!into.isConnected) return document.removeEventListener("keys", services);
      T.keepFocus(top, function () {
        top.textContent = "";
        top.append(head("Services"));
        page.services().forEach(function (s, i) {
          var go = i ? null : button(T.S.restarting ? "Restarting…" : "Restart", page.restart); if (go) go.disabled = !!T.S.restarting;
          top.append(row(s.name, s.said + (i ? "" : ". A restart takes about a minute and helps when charts or figures stop answering."), go ? [go] : []));
        });
        top.append(row("Data status", "Sources that are down, and cards that lack a key.", [button("Open", function () { open.close(); page.status(); })]),
          row("Stop Libre Terminal", "Ends the data service and this page.", [button("Stop…", page.stop)]));
      });
    }
    if (!T.DEMO) { into.append(top); document.addEventListener("keys", services); setTimeout(services, 0); }
    into.append(head("Search"));
    var known = el("div"); into.append(known);
    T.sec.ready().then(function () { if (T.sec.index) known.append(row("Companies and tickers", T.search.about(T.sec.index.companies), [])); });
    var opening = T.opening && T.opening();
    if (opening) {
      var opens = T.dropdown({ value: opening.value, options: opening.options, width: 300, always: true, onChange: T.setOpening });
      opens.setAttribute("aria-label", "The terminal opens with");
      into.append(head("Opening page"), row("The terminal opens with", "Start has a few questions with their answers, and your own work. To always begin on another page, open that page first, then choose it here.", [opens]));
    }
    if (!T.DEMO && T.setAddressHistory) {
      into.append(head("Address of a page"));
      var tick = el("input", { type: "checkbox", id: "set-addr", "aria-label": "Company or country in the address", checked: T.addressHistory(), onchange: function () { T.setAddressHistory(tick.checked); } });
      into.append(row("Company or country in the address", "On, a copied address opens what you see, and the browser's history lists it. Off, it names the page only. Your own dashboards, lists and notes are never in it.", [el("label", { class: "set-tick", for: "set-addr" }, [tick, "Show"])]));
    }
    into.append(head("Saved work"));
    into.append(row("Layouts", "Your dashboards, tabs and cards, without lists and notes: a file you can give away.", [button("Export", page.export), button("Import…", function () { page.import(false); })]));
    into.append(row("Private backup", "Lists, peers, recent searches, notes. Not encrypted: keep it to yourself.", [button("Download…", page.backup), button("Restore…", function () { page.import(true); })]));
    if (page.earlier && page.earlier()) into.append(row("Earlier versions", "Copies the terminal made by itself before something was deleted or replaced.", [button(T.stateWords.snapshots, page.snapshots)]));
  }

  function help(into) {
    var groups = [];
    keys.forEach(function (s) { if (groups.indexOf(s.group) < 0) groups.push(s.group); });
    into.append(el("div", { class: "keys-list" }, groups.map(function (g) {
      return el("section", null, [head(g)].concat(keys.filter(function (s) { return s.group === g; }).map(function (s) {
        return el("div", { class: "help-row" }, [el("span", { class: "help-k" }, caps(s.on)), el("span", null, s.does)]);
      })));
    })));
    function part(title, rows) {
      into.append(head(title));
      rows.forEach(function (r) { into.append(el("div", { class: "help-row" }, [el("span", { class: "help-k" }, r[0]), el("span", null, r[1])])); });
    }
    function tool(name, icon) { return el("span", null, [name + " ", T.icon(icon)]); }
    part("Find", [
      ["Search box", "A company or ticker (apple, 7203.T, TSX:RY), what to see of it (AAPL options), a page or figure (10y yield), a country (uk inflation), a CIK, CUSIP or ISIN, a FRED series (FRED:DGS10). It looks on this computer; a worldwide search is a row of its own, sent only when you pick it."],
      ["Codes", "If you are used to them: NVDA FA, AAPL ERN, MSFT OMON, JPM BND, SAP.DE RV, SPY GP, or WEI, WIRP, YCRV, ECO, MOST, EQS, TRACE, CDS, COT, RRG."],
      ["Symbol", "The boxes in the top bar set the company, country or bank for the cards of the page. A click on a ticker, country or CUSIP in a table does the same."]]);
    part("Cards", [
      ["Source", "The name in a card's head: another provider for the same figures, or the source's own page."],
      [tool("Reload", "reload"), "Asks the source again, past every saved copy. In the top bar it does so for all cards of the tab."],
      [tool("Export", "download"), "Copy a table for a spreadsheet, download CSV, or save the chart as a picture. Source and date go with it."],
      [tool("More", "more"), "Columns, plot a table, flip rows and columns (up to 60 rows), settings, report a wrong number, remove."],
      ["Foot", "What the figures are as of. Amber means older than asked for, partial, or from a substitute; the words say which."]]);
    if (!T.DEMO) part("From outside", [
      ["Python", "The same data in scripts: .venv-v5\\Scripts\\python.exe, then from openbb import obb."],
      ["AI assistants", "An assistant that speaks MCP can read the terminal's own data: copy config/mcp.example.json into its settings and set the folder. Scripts can use launcher.py query."],
      ["Chat", "Libre Chat is for users of the terminal and off at every start. What is written in a room is public and stays."]]);
    into.append(head("Something wrong?"));
    into.append(row("A wrong number or a fault", "You see the whole text first and post it yourself.", [button("Write a report…", function () { T.report(); })]));
    into.append(el("div", { class: "set-links" }, [link(REPO + "/discussions", "Ideas and questions"), link(REPO + "/issues", "What others reported"), T.version ? el("span", { class: "muted" }, "Version " + T.version) : null]));
  }

  function ai(into) {
    into.append(el("div", { class: "muted" }, "Loading…"));
    T.loadAI().then(function (part) { if (into.isConnected && !into.hidden) part.connection(into, function () { open.show("keys"); }); },
      function () { into.textContent = "The AI part could not be loaded. Restart the terminal and try again."; });
  }

  var PANES = { keys: ["Keys", function (into, o) { return T.keys.pane(into, o); }], look: ["Look", look], ai: ["AI", ai], data: ["Data", data], help: ["Help", help] };
  function has(id) { return id === "look" ? !!T.appearance : id === "help" || id === "data" || !T.DEMO; }
  T.settings = {
    /** What the page can do for the Data pane: {services, restart, stop, export, import, backup, snapshots, earlier, status}. */
    page: function (acts) { Object.assign(page, acts); },
    acts: page,
    /** pane: keys, look, ai, data, help. o: {key: a key's name, card: the card it is for (keys.js)}. */
    open: function (pane, o) {
      o = o || {};
      if (!PANES[pane] || !has(pane)) pane = "help";
      if (open) { open.show(pane); if (o.key) open.key(o); return open; }
      var tabs = {}, panes = {}, made = {}, cur = null, body = el("div", { class: "ai-settings-body set-body" }), m;
      var ids = Object.keys(PANES).filter(has);
      function show(id) {
        if (id === cur) return;                                // pressed again: what is half typed stays
        cur = id;
        ids.forEach(function (k) {
          tabs[k].classList.toggle("on", k === id); tabs[k].setAttribute("aria-selected", String(k === id)); tabs[k].tabIndex = k === id ? 0 : -1;
          if (k === "ai" && made.ai) { panes.ai.textContent = ""; made.ai = null; }            // it asks the tools as long as it is there
          panes[k].hidden = k !== id;
        });
        if (!made[id]) made[id] = PANES[id][1](panes[id], { key: o.key, card: o.card, done: done }) || true;
        body.scrollTop = 0;
      }
      /** The card has what it needs: back to it, where the reader left it. */
      function done(card) { if (open === m) m.close(); if (card && card.show) card.show(); }
      ids.forEach(function (id, i) {
        tabs[id] = el("button", { class: "ai-tab", type: "button", role: "tab", id: "set-tab-" + id, "aria-controls": "set-" + id, onclick: function () { show(id); },
          onkeydown: function (e) {
            var to = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: ids.length - 1 }[e.key];
            if (to == null) return;
            e.preventDefault(); to = ids[(to + ids.length) % ids.length]; show(to); tabs[to].focus();
          } }, PANES[id][0]);
        panes[id] = el("div", { class: "set-pane", role: "tabpanel", id: "set-" + id, "aria-labelledby": "set-tab-" + id, hidden: true });
        body.append(panes[id]);
      });
      m = T.modal(el("div", { class: "modal ai-settings" }, [
        T.modalTitle("Settings", function () { m.close(); }, [el("div", { class: "ai-tabs", role: "tablist", "aria-label": "Settings" }, ids.map(function (k) { return tabs[k]; })), el("span", { class: "spacer" })]), body
      ]), function () { if (open === m) open = null; }, "Settings");
      m.show = function (id) { show(id); tabs[id].focus({ preventScroll: true }); };       // from inside a pane: the button pressed is gone from sight
      m.key = function (now) { made.keys.open(now.key, now.card); };
      open = m;
      show(pane);
      if (!o.key) tabs[pane].focus({ preventScroll: true });
      return m;
    }
  };

  // ---------- a wrong number ----------
  /** f: what a card says of itself (facts() in widgets.js), or nothing. The text in the field is all there is: it is what gets copied, and
   *  nothing is sent from here. */
  T.report = function (f) {
    var symbol = f && f.symbol ? "Symbol: " + f.symbol : "", tick = el("input", { type: "checkbox" }), m;
    var text = el("textarea", { class: "report-text", rows: "14", spellcheck: "false", "aria-label": "The report" }), word = el("div", { class: "key-msg", role: "status" });
    text.value = (f ? ["Card: " + f.name, f.page ? "Page: " + f.page : null, "Card id: " + f.id, "Source: " + (f.source || "not known"), "As of: " + (f.asOf || "not stated"), f.ref ? "Reference on the card: " + f.ref : null]
      : ["Card or page: "]).filter(Boolean).concat(["Libre Terminal " + (T.version || "(version not known)"), "", "What it shows:", "", "What it should be, and where that can be seen:", ""]).join("\n");
    tick.addEventListener("change", function () {
      var lines = text.value.split("\n").filter(function (l) { return l !== symbol; });
      if (tick.checked) lines.splice(/^Card/.test(lines[0]) ? 1 : 0, 0, symbol);
      text.value = lines.join("\n");
    });
    async function copy() {
      try { await navigator.clipboard.writeText(text.value); word.textContent = "Copied. Paste it into the form on GitHub."; word.className = "key-msg ok"; }
      catch (e) { word.textContent = "The browser refused to copy. The text is selected: press " + MOD + "+C."; word.className = "key-msg warn"; text.focus(); text.select(); }
    }
    m = T.modal(el("div", { class: "modal report-box" }, [
      T.modalTitle("Report a wrong number or a fault", function () { m.close(); }),
      el("div", { class: "report-body" }, [
        el("div", null, "This is the whole report. Change what you like, copy it, and post it yourself: nothing is sent from here."), text,
        symbol ? el("label", { class: "ai-check" }, [tick, el("span", null, "Add the symbol, " + f.symbol)]) : null,
        el("div", { class: "muted" }, ["Anyone can read what is posted on GitHub. Reported it before? Go on in ", link(REPO + "/issues", "your first report"), "."]), word]),
      el("div", { class: "modal-acts" }, [button("Copy text", copy, "primary"), el("a", { class: "help-link", href: REPO + "/issues/new?labels=bug", target: "_blank", rel: "noopener noreferrer" }, "Open GitHub ↗")])
    ]), null, "Report a wrong number");
    var at = f ? text.value.indexOf("What it shows:\n") + 15 : 14;
    text.focus(); text.setSelectionRange(at, at);
    return m;
  };
})(window.T);
