/* Start: six questions, each answered on this page by one request to the terminal itself: the figure, its date and who published it.
   Nothing is asked before a question is chosen. Beside them the way back into one's own work, from what is saved here.
   page: what app.js hands over {open(dash, tab, picks), last() (the name of the last page), back() (to it), own() (dashboards), worked() (is anything
   saved here?), shipped(id), setting(), choose(setting), newDashboard()}. */
(function (T) {
  "use strict";
  var el = T.el;
  function num(v, d) { return v == null || !isFinite(v) ? "–" : Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d }); }
  function signed(v, d, unit) { return v == null || !isFinite(v) ? "–" : (Number(num(v, d).replace(/,/g, "")) > 0 ? "+" : "") + num(v, d) + unit; }
  function pct(share, d) { return share == null ? "–" : num(share * 100, d == null ? 1 : d) + "%"; }
  /** 361807000000 -> "361.8B", as the statements write it. */
  function big(v) {
    if (v == null || !isFinite(v)) return "–";
    var a = Math.abs(v), s = [[1e12, "T"], [1e9, "B"], [1e6, "M"]].find(function (x) { return a >= x[0]; });
    return s ? num(v / s[0], a >= 1e13 ? 0 : 1) + s[1] : num(v, 0);
  }
  function rowsOf(j) { return Array.isArray(j.results) ? j.results : []; }
  function namesOf(j) { return (j.sources || []).map(function (s) { return s.name; }).filter(function (n, i, all) { return n && all.indexOf(n) === i; }); }
  /** The rows of a board by these symbols, in this order, those with a price. names: [symbol, name when the board's own is not plain enough]. */
  function board(j, names) {
    return names.map(function (n) { return rowsOf(j).find(function (r) { return r.symbol === n[0]; }); }).map(function (r, i) {
      return r && r.price != null ? { name: names[i][1] || r.name, r: r, d: ((r._fmt || {}).price || {}).decimalPlaces, unit: ((r._fmt || {}).price || {}).suffix || "" } : null;
    }).filter(Boolean);
  }
  function moves(list) {
    return { head: ["", "Last", "1 day", "As of"], rows: list.map(function (x) { return [x.name, num(x.r.price, x.d == null ? 2 : x.d) + x.unit, [signed(x.r.chg_pct * 100, 2, "%"), x.r.chg_pct], x.r.as_of || ""]; }) };
  }
  /** The clock of New York, in which the calendar is written: "2026-12-30 14:05". */
  function newYork() {
    return new Intl.DateTimeFormat("sv-SE", { timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }).format(new Date());
  }
  function companyName(sym) {
    var c = (T.sec.index || {}).companies, i = c ? c.sym.indexOf(sym) : -1;
    return T.sec.nameOf(sym) || i >= 0 && c.name[i] || sym;
  }
  var TENOR = { "2Y": "2 years", "5Y": "5 years", "10Y": "10 years", "30Y": "30 years" };
  var EURO = ["euro_area", "germany", "france", "italy", "spain"];

  /**
   * ask: the question. hint: what it is about. pick: what can be changed: {company} or {country: options of which page}. url(v): the one request.
   * read(answer, v) -> {lead, figure, meta, move, table: {head, rows}, source}: null when the answer has no figure. A cell [text, sign] is coloured by its sign.
   * open(v), next(v): [words, dashboard, tab, choices], to be checked against the shipped pages (test_start_page.py).
   */
  var JOBS = [
    { id: "markets", ask: "How did markets move?", hint: "World share indices", url: function () { return "/x/board?preset=global_indices"; },
      read: function (j) {
        var list = board(j, [["^GSPC"], ["^STOXX50E"], ["^FTSE"], ["^GDAXI"], ["^N225"], ["^HSI"]]), us = list[0];
        return !us || us.r.chg_pct == null ? null : { lead: "The " + us.name + ", against the close before", figure: signed(us.r.chg_pct * 100, 2, "%"), move: us.r.chg_pct, meta: [num(us.r.price, 2) + " points", us.r.as_of], table: moves(list) };
      },
      open: function () { return ["Markets Summary", "d:markets", "overview"]; }, next: function () { return ["Sectors and countries", "d:markets", "equities"]; } },
    { id: "company", ask: "What does a company sell and earn?", hint: "NVIDIA, or any company", pick: { company: true, value: "NVDA" }, url: function (v) { return "/x/financials?symbol=" + encodeURIComponent(v); },
      read: function (j, v) {
        var sales = function (r) { return r.total_revenue != null ? r.total_revenue : r.operating_revenue; };
        var list = rowsOf(j).filter(function (r) { return sales(r) != null || r.net_income != null; }).slice(0, 5), now = list[0], cur = j.currency || "", who = companyName(v);
        if (!now) return null;
        var sold = sales(now);
        return { lead: who + (sold != null ? " sold" : " earned") + (now.is_ltm ? ", in the twelve months to " : ", in the fiscal year to ") + now.period_ending, figure: big(sold != null ? sold : now.net_income) + (cur ? " " + cur : ""),
          meta: [now.net_income != null && sold ? now.net_income < 0 ? "and lost " + big(-now.net_income) + (cur ? " " + cur : "") : "and kept " + pct(now.net_income / sold) + " of it as net income" : ""],
          table: { head: ["Period to", "Sales", "Net income", "Net margin"], rows: list.map(function (r) { return [r.period_ending + (r.is_ltm ? " · 12 months" : ""), big(sales(r)), big(r.net_income), sales(r) ? pct(r.net_income / sales(r)) : "–"]; }) } };
      },
      open: function (v) { return ["All statements", "d:eq-company", "financials", { Symbol: v }]; }, next: function (v) { return ["Its last earnings call", "d:eq-company", "estimates", { Symbol: v }]; } },
    { id: "yield", ask: "What does a country pay to borrow?", hint: "Germany, or another country", pick: { country: "d:rates", value: "germany" }, url: function (v) { return "/x/yield_curve_table?country=" + encodeURIComponent(v); },
      read: function (j, v, name) {
        var all = rowsOf(j).filter(function (r) { return r.yield != null; }), usual = all.filter(function (r) { return TENOR[r.maturity]; }), list = usual.length ? usual : all.slice(-5);
        var far = function (r) { return Math.abs(r.maturity_years - 10); }, ten = list.slice().sort(function (a, b) { return far(a) - far(b); })[0], years = function (r) { return TENOR[r.maturity] || num(r.maturity_years, 1) + " years"; };
        return !ten ? null : { lead: name + " pays, for " + years(ten), figure: num(ten.yield, 2) + "%", meta: ["a year", ten.chg_1m == null ? "" : ten.chg_1m === 0 ? "the same as a month before" : num(Math.abs(ten.chg_1m), 0) + " bp " + (ten.chg_1m > 0 ? "more" : "less") + " than a month before", ten.as_of], source: ten.source,
          table: { head: ["For", "Yield", "1 month", "As of"], rows: list.map(function (r) { return [years(r), num(r.yield, 2) + "%", signed(r.chg_1m, 0, " bp"), r.as_of || ""]; }) } };
      },
      open: function (v) { return ["The whole curve", "d:rates", "by-country", { Country: v }]; }, next: function () { return ["Apple's bonds", "d:credit", "bond-lookup-trace", { Issuer: "AAPL" }]; } },
    { id: "commodities", ask: "What do oil, gas and gold cost?", hint: "Futures, nearest month", url: function () { return "/x/board?preset=commodities"; },
      read: function (j) {
        var list = board(j, [["CL=F", "Oil (WTI)"], ["BZ=F", "Oil (Brent)"], ["NG=F", "Natural gas (U.S.)"], ["TTF=F", "Natural gas (Europe)"], ["GC=F", "Gold"], ["HG=F", "Copper"]]), oil = list[0];
        return !oil ? null : { lead: oil.name + ", nearest month", figure: num(oil.r.price, oil.d) + oil.unit, meta: [oil.r.low52 != null && oil.r.high52 != null ? "between " + num(oil.r.low52, oil.d) + " and " + num(oil.r.high52, oil.d) + " in the past year" : "", oil.r.as_of],
          table: { head: ["", "Last", "Year's low", "Year's high", "As of"], rows: list.map(function (x) { return [x.name, num(x.r.price, x.d) + x.unit, num(x.r.low52, x.d), num(x.r.high52, x.d), x.r.as_of || ""]; }) } };       // no move of a day: when one month ends and the next takes its place, that is a jump nobody traded
      },
      open: function () { return ["Prices for later delivery", "d:commodities", "prices-curves"]; }, next: function () { return ["Currencies", "d:fx", "board"]; } },
    { id: "economy", ask: "How is an economy doing?", hint: "Japan, or another country", pick: { country: "d:macro-country", value: "japan", only: ["united_states", "euro_area", "germany", "france", "italy", "spain", "united_kingdom", "japan", "china", "canada", "india", "brazil", "south_korea", "australia", "mexico", "switzerland", "sweden"] },
      url: function (v) { return "/x/country_monitor?country=" + encodeURIComponent(v); },
      read: function (j, v, name) {
        var r = rowsOf(j).find(function (x) { return x.key === v; }), from = function (rx) { var s = (j.sources || []).find(function (x) { return rx.test(x.detail || ""); }); return s ? s.name : ""; }, first = function (t) { return (/^(Eurostat|OECD|IMF)\b/.exec(t || "") || [String(t || "").split(" (")[0]])[0]; };
        if (!r) return null;
        var late = (j.notes || []).some(function (n) { return /^Partial/.test(n); }) ? "no answer just now" : "none here";
        var list = [["Inflation, year on year", r.cpi_yoy != null ? r.cpi_yoy : r.hicp_yoy, r.cpi_yoy != null ? r.cpi_m : r.hicp_m, r.cpi_yoy != null ? from(/^Consumer prices/) : first(r.hicp_series)], ["Growth, year on year", r.gdp_yoy, r.gdp_q, first(r.gdp_series)], ["Unemployment", r.unemp, r.unemp_m, first(r.unemp_series)],
          ["Central bank rate", r.policy == null ? null : r.policy / 100, r.policy_d, v === "united_states" ? from(/^Federal funds/) : EURO.indexOf(v) >= 0 ? from(/^Deposit facility/) : from(/policy rate/i), 2],
          ["Government, 10 years", r.y10 == null ? null : r.y10 / 100, r.rates_as_of, first(r.rates_basis), 2]];
        var top = list.find(function (x) { return x[1] != null; });
        return !top ? null : { lead: name + ": " + top[0].toLowerCase(), figure: pct(top[1], top[4]), meta: [top[2], top[3]], source: "",
          table: { head: ["", "Latest", "For", "Source"], rows: list.map(function (x) { return x[1] == null ? [x[0], "–", "", late] : [x[0], pct(x[1], x[4]), x[2] || "", x[3] || ""]; }) } };
      },
      open: function (v) { return ["More about this country", "d:macro-country", "snapshot", { Country: v }]; }, next: function () { return ["All countries side by side", "d:macro-country", "country-monitor"]; } },
    { id: "calendar", ask: "Which figures come out next?", hint: "The important ones, with what is expected", url: function () { return "/x/econ_calendar"; },
      read: function (j) {
        var now = newYork(), list = rowsOf(j).filter(function (r) { return r.importance === "High" && /\d\d:\d\d$/.test(r.date) && r.date > now && !r.actual; }).slice(0, 6), one = list[0];
        return !one ? null : { lead: one.event + ", " + one.country, figure: one.date.slice(11) === "00:00" ? one.date.slice(0, 10) : one.date, meta: ["New York time", one.consensus ? "expected " + one.consensus : "", one.previous ? "last time " + one.previous : ""],
          table: { head: ["New York time", "Figure", "Expected", "Last time"], rows: list.map(function (r) { return [r.date, r.event + " · " + r.country, r.consensus || "–", r.previous || "–"]; }), words: 2 } };
      },
      open: function () { return ["The whole calendar", "d:eq-calendar", "economic"]; }, next: function () { return ["Companies that report", "d:eq-calendar", "corporate"]; } }
  ];

  T.startPage = function (page) {
    var host = null, panel = null, list = null, job = null, values = {}, ctl = null, state = null, slow = null;
    JOBS.forEach(function (j) { if (j.pick) values[j.id] = j.pick.value; });

    function optionsOf(j) {
      var d = page.shipped(j.pick.country), g = d && d.groups.find(function (x) { return x.paramName === "country"; });
      return ((g && g.options) || [{ label: T.sayWord(values[j.id]), value: values[j.id] }]).filter(function (o) { return !j.pick.only || j.pick.only.indexOf(o.value) >= 0; });
    }
    function nameOf(j) {
      var v = values[j.id];
      return !j.pick ? "" : j.pick.company ? companyName(v) : (optionsOf(j).find(function (o) { return o.value === v; }) || { label: v }).label;
    }
    function stop() { if (ctl) ctl.abort(); clearTimeout(slow); ctl = null; }
    /** The one request of a question. Another choice ends it. */
    async function ask() {
      stop();
      var mine = ctl = new AbortController(), j = job, v = values[j.id];
      state = { kind: "asking" };
      slow = setTimeout(function () { if (ctl === mine) { state = { kind: "asking", slow: true }; paint(); } }, 6000);
      paint();
      var got = null, bad = "", names = j.pick && j.pick.company ? T.sec.ready() : null;
      try {
        var r = await T.request(j.url(v), { timeout: 60000, signal: mine.signal }), body = await r.json().catch(function () { return null; });
        if (r.ok && body) got = body;
        else bad = body && (body.error && body.error.message || typeof body.detail === "string" && body.detail) || "The terminal answered with error " + r.status + ".";
      } catch (e) { bad = "No answer came."; }
      try { await names; } catch (e) { /* the ticker stands for the name */ }   // lt-allow: no company list, so no name
      if (ctl !== mine) return;
      stop();
      if (got) {
        var seen = j.read(got, v, nameOf(j));
        state = seen ? { kind: "answer", seen: seen, from: got } : { kind: "none", text: got.as_of_na || got.empty || "The source has no figure for this just now." };
      } else state = T.starting() ? { kind: "waits", text: "The data service is still starting. The answer comes by itself." } : { kind: "none", text: bad };
      paint();
    }
    function go(where) { page.open(where[1], where[2], where[3]); }
    function way(where, quiet) { return el("button", { class: "btn", type: "button", onclick: function () { go(where); } }, quiet ? where[0] : "Open: " + where[0]); }

    function chooser() {
      var v = values[job.id];
      function take(next) { if (next && next !== v) { values[job.id] = next; ask(); } }
      if (job.pick.country) {
        var dd = T.dropdown({ value: v, options: optionsOf(job), width: 260, always: true, onChange: take });
        dd.setAttribute("aria-label", "Country: " + nameOf(job));
        return el("div", { class: "group" }, [el("label", null, "Country"), dd]);
      }
      var box = el("input", { type: "text", value: v, spellcheck: "false", autocomplete: "off", placeholder: "ticker or name", "aria-label": "Company" });
      function back() { box.value = v; T.closePop(); box.blur(); }
      T.sec.suggest(box, { onPick: function (r) { box.blur(); T.sec.remember(r.symbol, r.name, r.type); take(r.symbol); }, onCancel: back });
      box.addEventListener("focus", function () { box.select(); });
      box.addEventListener("change", function () {
        var said = box.value.trim(), hit = T.sec.named(said);
        if (hit) take(hit); else if (said !== v) { back(); T.toast("“" + said + "” was not taken. Pick a company from the list."); }
      });
      return el("div", { class: "group" }, [el("label", null, "Company"), box]);
    }
    function tableOf(t) {
      return el("table", { class: "st-table" }, [el("thead", null, el("tr", null, t.head.map(function (h, i) { return el("th", { class: i && i !== t.words - 1 ? "n" : "" }, h); }))),
        el("tbody", null, t.rows.map(function (r) {
          return el("tr", null, r.map(function (c, i) {
            var move = Array.isArray(c) ? c[1] : null;
            return el("td", { class: (i && i !== t.words - 1 ? "n" : "") + (move > 0 ? " pos" : move < 0 ? " neg" : "") }, Array.isArray(c) ? c[0] : c);
          }));
        }))]);
    }
    function answer() {
      var out = [el("div", { class: "st-ask" }, [el("h2", null, job.ask), job.pick ? chooser() : null])], s = state.seen;
      if (state.kind === "asking") out.push(el("div", { class: "st-wait", role: "status" }, [el("span", { class: "spin sm" }), el("span", null, state.slow ? "Still asking. The first time takes longer." : "Asking…")]));
      else if (state.kind === "answer") {
        var from = state.from, partial = (from.notes || []).find(function (n) { return /^Partial/.test(n); }), src = (from.sources || []).find(function (x) { return T.safeUrl(x.url); });
        var who = s.source != null ? s.source : namesOf(from).slice(0, 3).join(", ");
        out.push(el("div", { class: "st-seen", role: "status" }, [el("div", { class: "st-lead" }, s.lead), el("div", { class: "st-figure" + (s.move > 0 ? " pos" : s.move < 0 ? " neg" : "") }, s.figure),
          el("div", { class: "st-meta" }, s.meta.filter(Boolean).join(" · "))]),
          tableOf(s.table),
          who && el("div", { class: "st-source" }, ["Source: ", src && !s.source ? el("a", { href: src.url, target: "_blank", rel: "noopener noreferrer" }, who + " ↗") : who, from.delayed ? " · delayed prices" : ""]));
        if (partial) out.push(el("div", { class: "st-warn" }, partial));
        out.push(el("div", { class: "st-ways" }, [way(job.open(values[job.id])), way(job.next(values[job.id]), true)]));
      } else {
        out.push(el("div", { class: "st-none", role: "status" }, state.text));
        out.push(el("div", { class: "st-ways" }, [state.kind === "none" ? el("button", { class: "btn", type: "button", onclick: ask }, "Ask again") : null, way(job.open(values[job.id]))]));
      }
      return out;
    }

    /** What is saved here: the last page, companies looked at, one's dashboards and list. Read from this computer, nothing is asked. */
    function mine() {
      var last = page.last(), recent = T.sec.recent().map(function (r) { return r.s; }).slice(0, 8), own = page.own().slice(0, 8), active = T.research.active(), out = [];
      function part(name, buttons) { if (buttons.length) out.push(el("section", null, [el("h3", null, name), el("div", { class: "st-go" }, buttons)])); }
      function company(s) { return el("button", { class: "btn", type: "button", title: T.sec.nameOf(s) || s, onclick: function () { T.openSecurity(s); } }, s); }
      if (last) part("Where you were", [el("button", { class: "btn st-last", type: "button", onclick: function () { page.back(); } }, [T.icon("back"), el("span", null, last)])]);
      part("Companies you looked at", recent.map(company));
      part("Your dashboards", own.map(function (d) { return el("button", { class: "btn", type: "button", onclick: function () { page.open(d.id); } }, d.name); }));
      if ((T.privateState().watchlists || []).length) part("Your list · " + active.name + (active.symbols.length > 10 ? ", the first 10 of " + active.symbols.length : ""), active.symbols.slice(0, 10).map(company));
      return out;
    }
    function welcome() {
      var own = mine();
      return own.length && page.worked() ? own : [el("h2", null, "Ask one of these to begin"),
        el("p", null, "The answer stands here: the figure, the day it is from and who published it. No key or account is needed."),
        el("p", null, "Looking for something else? Type a company, a country or a figure into the search box at the top. The list on the left has every page."),
        el("div", { class: "st-ways" }, [el("button", { class: "btn", type: "button", onclick: function () { document.getElementById("goto").focus(); } }, "Go to the search box"), el("button", { class: "btn", type: "button", onclick: page.newDashboard }, "Build a page of your own")])];
    }
    function paint() {
      if (!host) return;
      T.keepFocus(panel, function () { panel.textContent = ""; panel.append.apply(panel, (job ? answer() : welcome()).filter(Boolean)); panel.classList.toggle("st-mine", !job && panel.querySelector("section") !== null); });
      [].forEach.call(list.children, function (b) { b.setAttribute("aria-pressed", String(!!job && b.dataset.job === job.id)); });
    }
    function choose(id) {
      var next = JOBS.find(function (j) { return j.id === id; });
      if (job === next) { stop(); job = state = null; return paint(); }          // pressed again: back to one's own things
      job = next; ask();
    }
    return {
      jobs: JOBS,
      /** f: a step to come back to: the question that was open, with its answer. */
      show: function (into, f) {
        if (host) this.hide();
        var always = el("input", { type: "checkbox", checked: page.setting() === "start", onchange: function () { page.choose(always.checked ? "start" : "last"); } });
        list = el("div", { class: "st-list", role: "group", "aria-label": "Questions" }, JOBS.map(function (j) {
          return el("button", { type: "button", class: "st-job", "data-job": j.id, "aria-pressed": "false", onclick: function () { choose(j.id); } }, [el("b", null, j.ask), el("span", null, j.hint)]);
        }));
        list.addEventListener("keydown", function (e) {
          var to = { ArrowDown: "nextElementSibling", ArrowUp: "previousElementSibling" }[e.key], n = to && e.target.closest(".st-job");
          if (n && n[to]) { e.preventDefault(); n[to].focus(); }
        });
        panel = el("div", { class: "st-panel", role: "region", "aria-label": "Answer" });
        host = el("div", { id: "start", class: "start" }, [el("div", { class: "st-side" }, [el("h1", null, "What would you like to know?"), list, el("label", { class: "set-tick st-always" }, [always, "Always open the terminal here"])]), panel]);
        into.append(host);
        var was = f && JOBS.find(function (j) { return j.id === f.job; });
        job = was || null; state = null;
        if (was) { if (was.pick && typeof f.value === "string") values[was.id] = f.value; ask(); } else paint();
      },
      hide: function () { if (!host) return; stop(); host.remove(); host = panel = list = job = state = null; },
      frame: function () { return host ? { job: job && job.id, value: job && values[job.id] || null } : null; },
      /** The data service is there, or lists and saved work were read again. */
      again: function () { if (host) { if (job && state && state.kind === "waits") ask(); else if (!job) paint(); } }
    };
  };
})(window.T);
