/*
 * Search: what the box at the top and the Add widget dialog look things up with. No page code and no network here, except
 * T.search.load(), which reads this program's own company list once. A worldwide lookup is never started: the answer only
 * carries the offer (`ask`), and the page runs it when the reader picks that row.
 *
 *   var places = T.search.places({ dashboards, sections, def });      // again when the dashboards or the card definitions change
 *   var companies = T.search.companies(await T.search.load());        // once
 *   var ix = T.search.index(places, companies);
 *   T.search.find(ix, "jpm price", { value, recent, lists, now })     // { rows, first, hint, ask }
 *   T.search.choice({ find })                                         // what Enter may open, see below
 *
 * Every row has a stable `key` (sym:JPM, tab:d:energy/oil, cty:germany, cmd:NVDA FA, act:restart), the text to draw and
 * `open`, what it does. `first` is the key Enter would take at once; it is null when the reader has to choose.
 *
 * What Enter takes at once is only a good match: a ticker, a declared name, word or topic, or whole words of a title. A row
 * that matches less than that is `weak`: it is listed below the good ones and never taken by itself.
 */
(function (T) {
  "use strict";
  var W = T.searchWords, S = T.search = {};
  var KIND = { q: ["Company", "equity"], e: ["ETF", "etf"], m: ["Fund", "mutualfund"], i: ["Index", "index"], x: ["Currency", "currency"], f: ["Future", "future"], c: ["Crypto", "cryptocurrency"] };
  var MAX_ROWS = 12, MAX_KIND = 5, MAX_LIST = 80, BIG = 1500, LARGE = 1000, OLD = 365;       // BIG: a first word may stand for the company; LARGE: its ticker is known as a word; OLD: days after which the list says its age

  // ---------- words ----------
  var ODD = { "ø": "o", "œ": "oe", "æ": "ae", "ß": "ss", "ł": "l", "đ": "d", "ð": "d", "þ": "th", "ı": "i" };
  /** Lower-case words: Latin accents dropped (other scripts keep their marks), "&" read as "and", "U.S." as "us". */
  function plain(s) {
    s = String(s == null ? "" : s).toLowerCase();
    if (/[^\x00-\x7f]/.test(s)) s = s.normalize("NFD").replace(/([a-z])[\u0300-\u036f]+/g, "$1").normalize("NFC").replace(/[øœæßłđðþı]/g, function (c) { return ODD[c]; });
    if (s.indexOf(".") >= 0) s = s.replace(/\b[a-z](?:\.[a-z])+\b\.?/g, function (m) { return m.replace(/\./g, ""); });
    return s.replace(/['’`´]/g, "").replace(/&/g, " and ").replace(/[^\p{L}\p{M}\p{N}]+/gu, " ").trim();
  }
  function stem(w) {
    var n = w.length;
    if (n < 4 || w.charCodeAt(n - 1) !== 115 || w === "news" || w === "always") return w;
    if (n > 4 && w.slice(-3) === "ies") return w.slice(0, -3) + "y";
    if (/(ss|x|ch|sh)es$/.test(w)) return w.slice(0, -2);
    return /[su]s$/.test(w) ? w : w.slice(0, -1);
  }
  function words(s) { s = plain(s); return s ? s.split(" ").map(stem) : []; }
  function norm(s) { return " " + words(s).join(" ") + " "; }
  function set(list) { var o = new Set(); list.forEach(function (x) { o.add(x); }); return o; }
  var PLAIN = set(W.plain.map(stem)), FILLER = set(W.filler.map(stem)), WORD_CODES = set(W.wordCodes), MARKET_WORDS = set(W.market), TERMS = set(W.terms.map(stem)), AHEAD = set(W.ahead.map(stem)), WORDS = set(W.common.map(stem)), VAGUE = set(W.vague.map(stem));
  function split(list) { return list.split("|").map(function (w) { return words(w).join(" "); }); }
  /* Every word that is a topic of its own or names a card here: inside a longer phrase it is never read as a ticker. */
  var SUBJECT = new Set(), TOPIC = new Set();
  W.topics.forEach(function (t) { t[1].split("|").forEach(function (w) { TOPIC.add(w); }); });
  W.topics.map(function (t) { return t[1]; }).concat(Object.keys(W.means).map(function (k) { return W.means[k]; })).forEach(function (l) { split(l).forEach(function (w) { if (w.indexOf(" ") < 0) SUBJECT.add(w); }); });
  /* what can be asked about a company, in one word */
  var ASKED = new Set();
  W.company.forEach(function (a) { split(a[0]).forEach(function (w) { ASKED.add(w); }); });

  // ---------- companies ----------
  var loading = null;
  /** The company list as text, read once from this program's own files. A failed read is tried again at the next call. */
  S.load = function () {
    return loading = loading || T.request("/static/symbols.tsv").then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.text(); })
      .catch(function () { loading = null; return ""; });
  };
  S.companies = function (text) {
    var C = { n: 0, sym: [], name: [], cik: [], kind: [], text: [], at: new Map(), byCik: new Map(), base: new Map(), alias: new Map(), aka: [], said: new Set(), day: "", used: new Map() };
    var listed = String(text || "").split(/\r?\n/), us = 0;
    listed.forEach(function (line) {
      if (!line) return;
      if (line.charAt(0) === "#") { C.day = line.slice(1).trim(); return; }
      var f = line.split("\t"), i = C.n++;
      C.sym.push(f[0]); C.name.push(f[1]); C.cik.push(f[2] || ""); C.kind.push(KIND[f[3]] ? f[3] : "q");
      C.text.push(norm(f[1]).replace(/^ the /, " "));
      C.at.set(f[0], i);
      if (f[2]) { us++; if (!C.byCik.has(f[2])) C.byCik.set(f[2], i); }
      var dot = f[0].lastIndexOf(".");
      if (dot > 0) { var b = f[0].slice(0, dot); if (!C.base.has(b)) C.base.set(b, i); }
      if (f[4]) f[4].split(",").forEach(function (a) {
        C.said.add(plain(a)); a = words(a).join(" ");
        if (!a) return;
        C.aka.push([" " + a + " ", i]);
        if (!C.alias.has(a)) C.alias.set(a, []);
        C.alias.get(a).push(i);
      });
    });
    C.us = us;
    // in how many names a word stands: "steel" is in many and says little, "costco" is in one
    C.text.forEach(function (t) { new Set(t.trim().split(" ")).forEach(function (w) { C.used.set(w, (C.used.get(w) || 0) + 1); }); });
    return C;
  };
  function day(iso) { var m = /^(\d{4})-(\d\d)-(\d\d)$/.exec(iso || ""); return m ? +m[3] + " " + "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(" ")[+m[2] - 1] + " " + m[1] : ""; }
  /** The company list in one sentence, for the place where search is explained. */
  S.about = function (C) { return C.n ? C.n.toLocaleString("en-US") + " companies, funds, indices and currencies on this computer" + (C.day ? ", list of " + day(C.day) : "") + "." : "The company list could not be read."; };
  function age(C, now) { return C.day ? ((now == null ? Date.now() : now) - Date.parse(C.day)) / 864e5 : 0; }
  /** Order between two companies that match equally well: the SEC list is by size; the hand-kept ones rank with the large ones. */
  function rank(C, i) { return C.cik[i] ? i : 300 + (i - C.us) / 10; }
  S.rank = rank; S.BIG = BIG;
  /** One company under two listings (Shell in New York and in London): the same name once the legal form is dropped. */
  function bare(C, i) { return formless(C.text[i]); }
  function formless(name) { return name.split(" ").filter(function (w) { return w && !/^(adr|inc|corp|co|plc|ltd|sa|ag|se|nv|group|holding|class|[a-c]|preferred|common|pn|on)$/.test(w); }).join(" "); }

  var VENUE = { NYSE: "", NASDAQ: "", AMEX: "", NYSEARCA: "", US: "", LSE: ".L", LON: ".L", ETR: ".DE", XETRA: ".DE", EPA: ".PA", AMS: ".AS", BIT: ".MI", BME: ".MC", SWX: ".SW", TYO: ".T", HKG: ".HK", NSE: ".NS", ASX: ".AX", KRX: ".KS", TPE: ".TW", SGX: ".SI", BVMF: ".SA", JSE: ".JO" };
  var COUNTRY_CODE = { US: "", LN: ".L", GR: ".DE", GY: ".DE", FP: ".PA", NA: ".AS", IM: ".MI", SM: ".MC", SW: ".SW", JP: ".T", JT: ".T", HK: ".HK", IN: ".NS", AU: ".AX", KS: ".KS", TT: ".TW", SP: ".SI", BZ: ".SA", CN: ".TO", SS: ".ST", DC: ".CO", FH: ".HE" };
  var LISTED = /^[A-Z0-9][A-Z0-9-]{0,11}\.(TO|V|NE|CN|L|IL|DE|F|PA|AS|BR|LS|MI|MC|SW|VI|IR|ST|CO|HE|IC|OL|WA|PR|BD|AT|IS|T|HK|SS|SZ|TW|TWO|KS|KQ|NS|BO|SI|AX|NZ|JK|BK|KL|SA|MX|BA|SN|JO|TA|SR|QA)$/;
  var MARKET = /^(\^[A-Z0-9.]{1,12}|[A-Z0-9]{1,8}=[XF]|[A-Z0-9]{2,8}-(USD|EUR|USDT|BTC))$/;
  /**
   * The security a text names by its ticker: { sym, i } (i = -1: well formed and explicit, but not in the list), or null.
   * BRK.B is BRK-B, "VOLV B" is VOLV-B.ST, TSX:RY is RY.TO, "7203 JP" and 7203 are 7203.T; $GOLD is only ever the ticker.
   */
  S.symbol = function (C, typed) {
    var q = String(typed || "").trim().toUpperCase(), m, id, i;
    if (!q || q.length > 24) return null;
    function got(s) {
      var tries = [s, s.replace(/\.(?=[A-Z]$)/, "-")];
      if (/^[A-Z]{2,6} [A-D]$/.test(s)) tries.push(s.replace(" ", "-"));
      for (var k = 0; k < tries.length; k++) if (C.at.has(tries[k])) return C.at.get(tries[k]);
      for (k = 0; k < tries.length; k++) if (C.base.has(tries[k])) return C.base.get(tries[k]);
      return -1;
    }
    if (q.charAt(0) === "$") { i = C.at.has(q.slice(1)) ? C.at.get(q.slice(1)) : -1; return i < 0 ? null : { sym: C.sym[i], i: i }; }
    if ((m = /^([A-Z][A-Z-]{1,8}):\s*([A-Z0-9][A-Z0-9 .-]{0,14})$/.exec(q))) {
      if (/^(FRED|YIELD|ISIN|CUSIP|CIK)$/.test(m[1])) return null;
      var ref = T.entities.lookup(q);
      id = ref && ref.ticker || (Object.prototype.hasOwnProperty.call(VENUE, m[1]) ? m[2].replace(/[ .]/g, "-") + VENUE[m[1]] : null);
      return id ? { sym: id, i: C.at.has(id) ? C.at.get(id) : -1 } : null;
    }
    i = got(q);
    if (i >= 0) return { sym: C.sym[i], i: i };
    if ((m = /^([A-Z0-9.-]{1,10}) ([A-Z]{2})$/.exec(q)) && Object.prototype.hasOwnProperty.call(COUNTRY_CODE, m[2]) && typed.trim() === q) {
      id = m[1].replace(".", "-") + COUNTRY_CODE[m[2]];
      if (C.at.has(id)) return { sym: id, i: C.at.get(id) };
    }
    return LISTED.test(q) || MARKET.test(q) ? { sym: q, i: -1 } : null;
  };

  // ---------- dashboards, tabs, cards ----------
  function signature(it) {
    var p = it.params || {};
    return [it.widgetId].concat(["preset", "code", "symbols", "symbol", "group", "fact", "view", "subject"].map(function (k) { return p[k]; }).filter(function (v) { return v != null && v !== ""; })).join("|");
  }
  function optionLabel(def, name, value) {
    var p = (def.params || []).filter(function (x) { return x.paramName === name; })[0];
    var o = p && (p.options || []).filter(function (x) { return String(x.value) === String(value); })[0];
    return o ? o.label : null;
  }
  /** The name on the card, as the page writes it. */
  function cardName(it, def) {
    if (it.title || !def) return it.title || it.name || "";
    var p = it.params || {}, first = def.titleParam && p[def.titleParam] ? optionLabel(def, def.titleParam, p[def.titleParam]) : null;
    if (!first) return def.name || it.name || "";
    var label = (def.titlePrefix || "") + first.replace(/^[^·]+ · /, "");
    var more = def.titleParam2 && p[def.titleParam2] ? optionLabel(def, def.titleParam2, p[def.titleParam2]) : null;
    return more ? label + ": " + more : label;
  }
  /** src: { dashboards (built-in and the reader's own), sections, def(backend, widgetId) -> definition or null }. */
  S.places = function (src) {
    var P = { docs: [], at: new Map(), words: new Map(), titles: new Map(), topics: [] };
    var sections = {};
    (src.sections || []).forEach(function (s) { sections[s.id] = s.name; });
    function add(d) {
      d.n = norm(d.label); d.p = norm(d.path); d.h = norm(d.text); d.k = (d.means || []).map(norm);
      d.i = P.docs.length;
      d.ahead = d.n.trim().split(" ").some(function (w) { return AHEAD.has(w); });
      P.docs.push(d);
      P.at.set(d.key.replace(/^[a-z]+:/, ""), d);
      var seen = new Set((d.n + d.p + d.h + d.k.join("")).trim().split(/\s+/));
      seen.forEach(function (w) { P.words.set(w, (P.words.get(w) || 0) + 1); });
      new Set((d.n + d.k.join("")).trim().split(/\s+/)).forEach(function (w) { P.titles.set(w, (P.titles.get(w) || 0) + 1); });
      delete d.text;
    }
    (src.dashboards || []).forEach(function (d) {
      var own = d.source === "user", home = own ? "My dashboards" : sections[d.section] || "", countries = null;
      (d.groups || []).forEach(function (g) { if (g.paramName === "country" && g.options) countries = new Set(g.options.map(function (o) { return o.value; })); });
      if (d.section === "sources") return;
      add({ key: "dash:" + d.id, kind: "Dashboard", type: 2, label: d.name, where: home, path: home, text: d.description, own: own, dash: d.id });
      (d.tabs || []).forEach(function (t) {
        var route = d.name + " › " + t.name, used = {};
        add({ key: "tab:" + d.id + "/" + t.id, kind: "Page", type: 1, label: t.name, show: route, where: home, path: d.name + " " + home, text: "", own: own, dash: d.id, tab: t.id, countries: countries });
        (t.items || []).forEach(function (it) {
          var def = src.def ? src.def(it.backend, it.widgetId) : null, base = d.id + "/" + t.id + "#";
          var link = null;
          (it.groups || []).some(function (g) {
            var grp = (d.groups || []).filter(function (x) { return x.name === g; })[0];
            if (grp && /^(symbol|company|country)$/.test(grp.paramName)) link = { group: g, param: grp.paramName, value: grp.value };
            if (link && link.param === "country") {
              var p = def && (def.params || []).filter(function (x) { return x.paramName === "country"; })[0];
              if (p && p.options && p.options.length) link.takes = new Set(p.options.map(function (o) { return String(o.value); }));
            }
            return !!link;
          });
          function put(wid, sig, label, text, extra) {
            if (!label) return;
            var n = used[sig] = (used[sig] || 0) + 1;
            var sameEverywhere = W.means[sig] || W.means[wid];
            add(Object.assign({ key: "card:" + base + (own ? it.uid : sig) + (n > 1 ? "~" + n : ""), kind: "Card", type: 0, same: own ? "" : sig, label: label, where: route, path: route + " " + home, text: text, own: own,
              dash: d.id, tab: t.id, uid: it.uid, link: link, countries: countries, means: sameEverywhere ? sameEverywhere.split("|") : [], low: t.id === "data-status" && !own, far: !own && (sig.indexOf("lib|") === 0 || /^d:(eq-nordic|eq-canada|explorers)$/.test(d.id)) }, extra));
          }
          function about(x, more) { return [x && x.subCategory, x && (Array.isArray(x.source) ? x.source.join(" ") : x.source), (it.src || []).join(" "), more, x && x.description].filter(Boolean).join(" "); }
          if (it.choices && it.choices.length) {
            it.choices.forEach(function (c, ci) {
              var cd = src.def ? src.def(c.b, c.w) : null;
              put(c.w, "lib|" + c.w, c.l, about(cd, (c.g || "") + " " + (it.title || "")), { choice: ci, where: route + " › " + (it.title || "Library") });
            });
          } else put(it.widgetId, signature(it), cardName(it, def), about(def));
        });
      });
    });
    P.topics = W.topics.map(function (t) {
      return { title: t[0], words: t[1].split("|").map(function (w) { return words(w).join(" "); }), to: t[2].map(function (x) { return P.at.get(x); }).filter(Boolean) };
    }).filter(function (t) { return t.to.length; });
    return P;
  };

  // ---------- the rest of the index ----------
  var COUNTRIES = [], COUNTRY = new Map(), ACTIONS;
  W.countries.forEach(function (line) {
    var f = line.split("|"), c = { key: f[0], code: f[1], name: f[2] };
    COUNTRIES.push(c);
    f.slice(2).forEach(function (n) { COUNTRY.set(words(n).join(" "), c); });
  });
  ACTIONS = W.actions.map(function (a) { return { id: a[0], label: a[1], where: a[2], words: a[3].split("|").map(function (w) { return words(w).join(" "); }), sure: !!a[4] }; });
  function subjects(list) {
    var map = new Map(), all = [];
    list.forEach(function (s) {
      s[0].split("|").forEach(function (p) { p = words(p).join(" "); if (!map.has(p)) { map.set(p, s); all.push([p, s]); } });
    });
    return { map: map, all: all };
  }
  var COMPANY_ASK = subjects(W.company), COUNTRY_ASK = subjects(W.country);

  S.index = function (places, companies) {
    var ix = { places: places || S.places({}), companies: companies || S.companies(""), vocabulary: null };
    return ix;
  };
  /** Every word the index knows, by first letter, with how much it matters: only built when a query finds nothing. */
  function vocabulary(ix) {
    if (ix.vocabulary) return ix.vocabulary;
    var best = new Map();
    function add(w, weight) { if (w.length > 3 && /^[a-z]/.test(w) && !(best.get(w) <= weight)) best.set(w, weight); }
    COUNTRY.forEach(function (c, n) { n.split(" ").forEach(function (w) { add(w, 0); }); });
    ix.places.topics.forEach(function (t) { t.words.forEach(function (p) { p.split(" ").forEach(function (w) { add(w, 1); }); }); });
    COMPANY_ASK.all.concat(COUNTRY_ASK.all).forEach(function (s) { s[0].split(" ").forEach(function (w) { add(w, 1); }); });
    ACTIONS.forEach(function (a) { a.words.forEach(function (p) { p.split(" ").forEach(function (w) { add(w, 1); }); }); });
    ix.places.docs.forEach(function (d) { (d.n + d.k.join("")).split(" ").forEach(function (w) { add(w, 2); }); });
    var C = ix.companies;
    for (var i = 0; i < C.n; i++) C.text[i].split(" ").slice(0, 4).forEach(function (w) { add(w, 3 + rank(C, i)); });
    C.aka.forEach(function (a) { a[0].split(" ").forEach(function (w) { add(w, 3 + rank(C, a[1])); }); });
    var out = {};
    best.forEach(function (weight, w) { var l = w.charAt(0); (out[l] = out[l] || []).push([w, weight]); });
    return ix.vocabulary = out;
  }
  /**
   * Whether a word is the beginning of a longer one that means something here ("mar" of margin, "flo" of flow). The last word of
   * a text without a space after it may still be on its way, so such a word is not read as somebody's ticker.
   */
  function begins(ix, w) {
    if (!ix.starts) {
      var all = ix.starts = new Set(), put = function (x) { for (var n = 1; n < x.length; n++) all.add(x.slice(0, n)); };
      ix.places.words.forEach(function (_, x) { put(x); });
      [COMPANY_ASK, COUNTRY_ASK].forEach(function (t) { t.all.forEach(function (a) { a[0].split(" ").forEach(put); }); });
      ix.places.topics.forEach(function (t) { t.words.forEach(function (p) { p.split(" ").forEach(put); }); });
      COUNTRY.forEach(function (_, x) { x.split(" ").forEach(put); });
    }
    return ix.starts.has(w);
  }
  /** The same for a whole phrase: "health care sto" is on its way to a declared one, not a request about a health care fund. */
  function heading(ix, phrase) {
    if (!ix.phrases) {
      ix.phrases = COMPANY_ASK.all.map(function (a) { return a[0]; });
      ix.places.topics.forEach(function (t) { ix.phrases = ix.phrases.concat(t.words); });
      ix.places.docs.forEach(function (d) { d.k.forEach(function (a) { ix.phrases.push(a.trim()); }); });
      ix.phrases = Array.from(new Set(ix.phrases)).filter(function (p) { return p.indexOf(" ") > 0; });
    }
    return ix.phrases.some(function (p) { return p.length > phrase.length && p.indexOf(phrase) === 0; });
  }
  /** One wrong, missing, extra or swapped letter. */
  function oneOff(a, b) {
    var d = a.length - b.length, i = 0;
    if (d > 1 || d < -1 || a === b) return false;
    while (i < a.length && a.charAt(i) === b.charAt(i)) i++;
    if (d === 1) return a.slice(i + 1) === b.slice(i);
    if (d === -1) return a.slice(i) === b.slice(i + 1);
    return a.slice(i + 1) === b.slice(i + 1) || (a.charAt(i) === b.charAt(i + 1) && a.charAt(i + 1) === b.charAt(i) && a.slice(i + 2) === b.slice(i + 2));
  }

  // ---------- rows ----------
  function companyRow(ix, i, score, extra) {
    var C = ix.companies, k = KIND[C.kind[i]];
    return Object.assign({ key: "sym:" + C.sym[i], score: score, kind: k[0], label: C.sym[i], name: C.name[i], where: "→ " + T.sec.where(C.sym[i], k[1]), order: rank(C, i),
      open: { symbol: C.sym[i], type: k[1], name: C.name[i] } }, extra);
  }
  function typedRow(C, sym, score, extra) {
    return Object.assign({ key: "sym:" + sym, score: score, kind: "Ticker", label: sym, name: "Not in the company list" + (C.day ? " of " + day(C.day) : "") + ": opens as typed", where: "→ " + T.sec.where(sym), order: 1e6, guess: true, open: { symbol: sym, type: "", name: "" } }, extra);
  }
  function placeRow(ix, d, score, ctx, extra) {
    var value = d.link && (ctx.value && ctx.value(d.dash, d.link.group) || d.link.value), who = value;
    if (d.link && d.link.param === "country") who = COUNTRIES.filter(function (c) { return c.key === value; }).map(function (c) { return c.name; })[0] || value;
    var open = { dash: d.dash, tab: d.tab, uid: d.uid, choice: d.choice };
    if (value) open.pick = [d.link.group, value];
    return Object.assign({ key: d.key, score: score, kind: d.kind, same: d.same, label: d.show || d.label, name: "", where: d.where, about: value ? who : "", order: d.i + (d.low ? 1e5 : d.far ? 1e4 : 0), open: open }, extra);
  }
  /** One row for a company or a country together with a card: what is shown is what opens. */
  function joined(ix, d, who, score, ctx, extra) {
    var r = placeRow(ix, d, score, ctx, null);
    r.key = "ask:" + who.value + "/" + d.key;
    r.kind = who.kind; r.label = who.value === who.shown ? who.value : who.shown; r.name = d.type === 1 ? d.label : d.label;
    r.where = "→ " + (d.type === 1 ? d.show : d.where); r.about = who.name || "";
    r.open.pick = [d.link ? d.link.group : who.group, who.value];
    r.open.name = who.name;
    return Object.assign(r, extra);
  }

  // ---------- looking up ----------
  /**
   * How well each page and card matches: each(doc, score, good). 600 its title, 590 one of its everyday names, 430 to 455 the
   * phrase inside its title, 400 to 420 its words in title and path, 300 its description. Good: whole words, and at least one of
   * them in the title; the start of a word ("muni" in "municipal"), a path or a description alone is only worth a look.
   */
  function scan(ix, toks, open, each, only) {
    var phrase = toks.join(" "), whole = " " + phrase + " ", start = " " + phrase, short = phrase.length < 3, docs = only || ix.places.docs;
    var needles = toks.map(function (t, i) { return t.length < 4 && !(open && i === toks.length - 1) ? " " + t + " " : " " + t; });
    var strict = toks.map(function (t) { return t.length < 4 ? " " + t + " " : " " + t; }), full = toks.map(function (t) { return " " + t + " "; });
    var last = toks[toks.length - 1], late = open && toks.length > 1 && last.length < 3 && begins(ix, last), core = full.filter(function (w, i) { return !FILLER.has(toks[i]); });      // "credit s" is not about schedule RC-S
    var one = toks.length === 1, empty = toks.every(function (t) { return FILLER.has(t) || VAGUE.has(t) || t.length < 2; }), common = toks.every(everyday), ahead = toks.some(function (t) { return AHEAD.has(t); });
    for (var x = 0; x < docs.length; x++) {
      var d = docs[x], s = 0, good = false, k, at;
      if (d.n === whole) { s = 600 + d.type + (d.own ? 3 : 0); good = d.type > 0 || d.own || !(common && one); }
      else {
        for (k = 0; k < d.k.length && s < 590; k++) if (d.k[k] === whole) { s = 590; good = true; }
        if (!s) {
          at = d.n.indexOf(start);
          if (at === 0 || (at > 0 && !short)) {
            good = d.n.charAt(at + start.length) === " ";
            s = (at ? 430 : 450) + (good ? 5 : 0);
            if (one || (at && common && toks.length < 3)) good = false;                                                       // one word of a longer title is not its name ("supply" of "Supply & Demand")
          } else if (!short) {
            var inLabel = 0, inPath = 0, inText = 0;
            for (k = 0; k < needles.length; k++) {
              if (d.n.indexOf(needles[k]) >= 0) inLabel++;
              else if (d.p.indexOf(needles[k]) >= 0) inPath++;
              else if (d.h.indexOf(strict[k]) >= 0 || d.k.some(function (a) { return a.indexOf(strict[k]) >= 0; })) inText++;
              else break;
            }
            if (inLabel === toks.length) s = 410;
            else if (inLabel + inPath === toks.length && inLabel) s = 404;
            else {
              for (k = 0; k < d.k.length && !s; k++) if (phrase.length > 3 && d.k[k].indexOf(start) === 0) s = 420;
              if (!s && inLabel + inPath + inText === toks.length) s = 300 + Math.min(60, inLabel * 15 + inPath * 4);
            }
            if (!s || s < 410 || s === 420) {                                              // its everyday names together with its title: "30 year mortgage rate"
              if (core.length > 1 && !empty && d.k.some(function (a) { var both = d.n + a; return core.every(function (w) { return both.indexOf(w) >= 0; }); })) { s = 415; good = true; }
            }
            if (s === 410 || s === 404) good = full.every(function (w) { return d.n.indexOf(w) >= 0 || d.p.indexOf(w) >= 0; }) && full.some(function (w, i) { return !PLAIN.has(toks[i]) && !FILLER.has(toks[i]) && d.n.indexOf(w) >= 0; });
          }
        }
      }
      if (s && s < 590 && d.ahead && !ahead) { s -= s > 400 ? 30 : 0; good = false; }  // a forecast of a figure, or its distance to another, comes after the figure
      if (s) each(d, s - (d.low ? 8 : 0), good && !empty && !(late && s < 588));
    }
  }

  /** A word of ordinary speech or of finance: alone it names no company and no single page. */
  function everyday(w) { return PLAIN.has(w) || WORDS.has(w) || TERMS.has(w); }
  /** The same, and any word that stands in titles here or in many company names. */
  function ordinary(ix, w) { return everyday(w) || FILLER.has(w) || SUBJECT.has(w) || ix.places.titles.has(w) || ix.companies.used.get(w) > 3; }

  /** Companies by name, best first: [index, score, good]. 560 a name people use for it, 555 its name, 500 the start of its name, 480 inside it. */
  function byName(ix, toks, limit, typed, open) {
    var C = ix.companies, phrase = toks.join(" "), needle = " " + phrase, out = [], hits = C.alias.get(phrase) || [];
    var common = toks.every(function (t) { return PLAIN.has(t) || ix.places.words.get(t) > 3; }), usual = toks.every(function (t) { return ordinary(ix, t); });
    hits.forEach(function (i) {
      if (!C.cik[i]) twins(ix, i).forEach(function (t) { if (C.cik[t[0]] && hits.indexOf(t[0]) < 0) hits = hits.concat(t[0]); });       // Toyota is also the line listed in New York
    });
    var said = toks.length === 1 && typed ? " " + plain(typed) + " " : "";                // "water" is not Waters Corp
    function spelt(i) { return !said || (" " + plain(C.name[i]) + " ").indexOf(said) >= 0; }
    hits.forEach(function (i) { out.push([i, 560, true]); });
    if (phrase.length > 1) {
      for (var i = 0, n = 0, m = 0; i < C.n && (n < 40 || m < 40); i++) {
        var at = C.text[i].indexOf(needle);
        if (at < 0 || hits.indexOf(i) >= 0) continue;
        var word = C.text[i].charAt(at + needle.length) === " ", big = rank(C, i) < BIG;
        if (at === 0) {
          n++;
          if (C.text[i] === needle + " " || bare(C, i) === phrase) out.push([i, 555, ((big && !TERMS.has(phrase)) || !usual) && spelt(i)]);
          else if (toks.length > 1 && word && formless(phrase) === bare(C, i)) out.push([i, 555, true]);       // "match group"
          else out.push([i, common ? 392 : 500 + (word ? 5 : 0), word && big && !common && (!usual || toks.length > 1) && spelt(i)]);
        } else if (phrase.length > 2) { m++; out.push([i, common ? 382 : 480 + (word ? 2 : 0), false]); }
      }
    }
    out.sort(function (a, b) { return b[1] - a[1] || rank(C, a[0]) - rank(C, b[0]); });
    // the start of a name shared by two large companies names neither ("morgan", "first financial")
    var top = out[0], rival = top && top[1] < 555 && top[2] && out.some(function (h) { return h !== top && h[1] === top[1] && rank(C, h[0]) < BIG && bare(C, h[0]) !== bare(C, top[0]); });
    if (rival) out.forEach(function (h) { if (h[1] < 555) h[2] = false; });
    // still being typed, and the start of a larger company's name: "ast" of AstraZeneca, "amer" of American Express, "philip" of Philip Morris
    if (open && !C.at.has(phrase.toUpperCase()) && !C.said.has(plain(typed))) out.forEach(function (h) { if (h[2] && bare(C, h[0]) !== phrase && out.some(function (o) { return o !== h && C.text[o[0]].indexOf(needle) === 0 && rank(C, o[0]) < rank(C, h[0]) && bare(C, o[0]) !== bare(C, h[0]); })) h[2] = false; });
    return out.slice(0, limit || 8);
  }

  /** The start (or the end) of a phrase that names a company, a fund or a country, and what is asked about it. */
  function entities(ix, raw, toks, open) {
    var out = [], n = toks.length, mixed = raw.join(" ") !== raw.join(" ").toUpperCase();
    function test(from, to, restFrom, restTo) {
      var rawPart = raw.slice(from, to).join(" "), part = toks.slice(from, to), rest = toks.slice(restFrom, restTo);
      var c = COUNTRY.get(part.join(" "));
      if (c) out.push({ country: c, rest: rest, rawRest: raw.slice(restFrom, restTo), used: part, sure: true });
      if (!c && SUBJECT.has(part.join(" ")) && !(rest.length === 1 && rawPart === rawPart.toUpperCase() && /^[A-Z0-9]+$/.test(raw[restFrom]) && !WORD_CODES.has(raw[restFrom]) && command(rawPart, raw[restFrom]))) return;       // "PMI FA" is a command, "ism pmi" is not Picard Medical
      var known = to - from <= 2 && !/^\$/.test(rawPart) ? S.symbol(ix.companies, rawPart) : null;
      if (known && known.i >= 0 && part.length === 1 && everyday(part[0]) && rank(ix.companies, known.i) >= LARGE && rawPart !== rawPart.toUpperCase()) known = null;       // "bank run" is not about Sunrun
      if (known && !c) {
        // the last word, still being typed: a ticker only in capitals among small letters, or when no word here begins like that
        var half = open && from > 0 && part.length === 1 && !(mixed && rawPart === rawPart.toUpperCase() && /[A-Z]/.test(rawPart)) && begins(ix, part[0]) && !(part[0].length > 3 && rank(ix.companies, known.i) < 100);
        out.push({ sym: known.sym, i: known.i, rest: rest, rawRest: raw.slice(restFrom, restTo), used: part, exact: true, half: half, sure: !half && !part.every(function (t) { return PLAIN.has(t); }) && !(ix.places.words.get(part[0]) > 3) });
      }
      if (part.join("").length > 2 && !FILLER.has(part[0])) {
        var hits = byName(ix, part, 6, rawPart).filter(function (h) { return h[1] >= 500 && h[1] !== 560 ? / $/.test(ix.companies.text[h[0]].slice(0, part.join(" ").length + 2)) : h[1] === 560; });
        if (hits.length && !known && (hits[0][2] || !part.every(function (t) { return ordinary(ix, t); }))) {
          var C = ix.companies, top = hits[0][0], twin = hits.filter(function (h) { return h[0] !== top && bare(C, h[0]) === bare(C, top) && (!C.cik[top] || C.cik[h[0]] !== C.cik[top]) && rank(C, h[0]) < BIG; });
          if (!twin.length) twin = twins(ix, top);
          out.push({ sym: C.sym[top], i: top, rest: rest, rawRest: raw.slice(restFrom, restTo), used: part, named: true, sure: hits[0][2] && (hits[0][1] >= 555 || rank(C, top) < BIG) && !part.every(function (t) { return PLAIN.has(t) || ix.places.words.get(t) > 0; }), twins: twin.map(function (h) { return h[0]; }) });
        }
      }
    }
    for (var len = Math.min(4, n - 1); len > 0; len--) { test(0, len, len, n); test(n - len, n, 0, n - len); }
    return out;
  }
  function twins(ix, i) {
    var C = ix.companies, me = bare(C, i), first = me.split(" ")[0], out = [];
    if (!me) return out;
    for (var j = 0; j < C.n; j++) if (j !== i && C.text[j].indexOf(" " + first) === 0 && (!C.cik[i] || C.cik[j] !== C.cik[i]) && bare(C, j) === me) out.push([j, 0]);
    return out.slice(0, 3);
  }
  function subject(ix, table, toks, kind, linked) {
    var phrase = toks.join(" ");
    function place(s) {
      var to = kind === "company" ? s[1] : s[2] ? s[2][kind] : null;
      return to ? ix.places.at.get(to) || ix.places.at.get(to.split("#")[0]) : null;
    }
    function look(p) {
      if (table.map.has(p)) return place(table.map.get(p));
      var each = p.split(" ").map(function (w) { return table.map.get(w); });                    // "analyst ratings": two words for one thing
      if (each.length > 1 && each[0] && each.every(function (x) { return x === each[0]; })) return place(each[0]);
      if (p.length > 2) {
        var to = table.all.filter(function (a) { return a[0].indexOf(p) === 0; }).map(function (a) { return place(a[1]); }).filter(Boolean);
        var ends = new Set(table.all.filter(function (a) { return a[0].indexOf(p) === 0; }).map(function (a) { return (a[0] + " ").slice(0, (a[0] + " ").indexOf(" ", p.length)); }));
        if (to.length) return ends.size === 1 || to.every(function (d) { return d === to[0]; }) ? to[0] : { several: to[0] };       // "earn" is earnings, "div" dividends or divisions
      }
      return null;
    }
    var hit = look(phrase);
    if (hit) return hit;
    if (toks.every(function (t) { return t.length < 2; })) return null;
    var left = toks.filter(function (t) { return !FILLER.has(t); });
    if (left.length && left.length < toks.length && (hit = look(left.join(" ")))) return hit;
    if (!left.length || left.join(" ").length < 3 || kind === "market") return null;
    var best = null, score = 403;
    scan(ix, left, left[left.length - 1].length > 2, function (d, s) { if (s > score) { best = d; score = s; } }, ix.places.docs.filter(linked));
    return best;
  }
  function companyCard(d) { return d.link && d.link.param !== "country" && !/^d:(eq-canada|eq-nordic|etfs|banking|markets)$/.test(d.dash) && !d.own; }
  function fundCard(d) { return d.link && d.link.group === "Symbol" && d.dash === "d:etfs"; }
  function countryCard(d) { return d.link && d.link.param === "country" && !d.own; }

  /** "NVDA FA": the page's own command table, asked with a neutral ticker so that words like LOW and ALL get through. */
  function command(sym, code) {
    code = code.toUpperCase();
    var e = /^[A-Z0-9]{1,6}$/.test(code) && T.parseMnemonic("AAPL " + code);
    if (!e || !e.jump || T.sec.yieldOf(sym)) return null;
    var tab = /^(SEG|KPI)$/.test(code) && e.dash === "d:eq-company" ? "segments" : e.tab;            // segments have their own page
    return { key: "cmd:" + sym + " " + code, kind: "Command", label: sym + " " + code, name: tab !== e.tab ? "Segments & KPIs" : e.name, where: tab !== e.tab ? "→ Company › Segments" : e.where,
      open: { dash: e.dash, tab: tab, widgetId: e.widgetId, pick: [e.jump.group, sym], command: true } };
  }

  // identifiers
  function luhn(isin) {
    var digits = isin.replace(/[A-Z]/g, function (c) { return c.charCodeAt(0) - 55; }), sum = 0;
    for (var i = digits.length - 1, twice = false; i >= 0; i--, twice = !twice) { var n = +digits[i] * (twice ? 2 : 1); sum += n > 9 ? n - 9 : n; }
    return sum % 10 === 0;
  }
  function bondRow(cusip, score) {
    return { key: "bond:" + cusip, score: score, kind: "Bond", label: cusip, name: "Bond lookup by CUSIP (FINRA TRACE)", where: "→ Credit › Bond Lookup", order: 0, open: { dash: "d:credit", tab: "bond-lookup-trace", pick: ["Issuer", cusip], more: { Bond: cusip } } };
  }
  function shareRow(id, what, score) {
    return { key: what.toLowerCase() + ":" + id, score: score, kind: what, label: id, name: "Find the listing with this " + what, where: "→ looks it up online (Yahoo Finance)", order: 0, open: { lookup: id } };
  }
  function identifiers(q, out) {
    var u = q.toUpperCase().replace(/\s+/g, " "), m, id;
    if ((m = /^(?:ISIN:? ?)?([A-Z]{2}[A-Z0-9]{9}[0-9])$/.exec(u)) && /[0-9]{3}/.test(m[1])) {
      id = m[1];
      if (!luhn(id)) return "Not a valid ISIN: the last digit does not match the rest.";
      var cusip = /^(US|CA)/.test(id) && T.cusipOk(id.slice(2, 11)) ? id.slice(2, 11) : null, share = !cusip || /^\d\d$/.test(cusip.slice(6, 8));
      out(shareRow(id, "ISIN", share ? 700 : 690));
      if (cusip) out(bondRow(cusip, share ? 690 : 700));
      return "";
    }
    if ((m = /^(?:CUSIP:? ?)?([0-9A-Z]{8}[0-9])$/.exec(u)) && /\d.*\d.*\d/.test(m[1])) {
      id = m[1];
      if (!T.cusipOk(id)) return /^CUSIP/.test(u) ? "Not a valid CUSIP: the last digit does not match the rest." : null;
      var equity = /^\d\d$/.test(id.slice(6, 8));
      if (equity) out(shareRow(id, "CUSIP", 700));
      out(bondRow(id, equity ? 690 : 700));
      return "";
    }
    return null;
  }
  /** The Congress sitting on a day, its first day of work being 3 January of an odd year. */
  S.congress = function (now) {
    var d = new Date(now == null ? Date.now() : now), y = d.getUTCFullYear();
    if (y % 2 && d.getUTCMonth() === 0 && d.getUTCDate() < 3) y--;
    var n = Math.floor((y - 1789) / 2) + 1, opened = Date.UTC(1789 + (n - 1) * 2, 0, 3);
    return { n: n, days: Math.floor((d.getTime() - opened) / 864e5) };
  };
  function nth(n) { return n + (/1[123]$/.test(n) ? "th" : { 1: "st", 2: "nd", 3: "rd" }[n % 10] || "th"); }
  function papers(q, ctx, out) {
    var law = /^p/i.test(q) && T.paperId("law_id", q);
    if (law) { out({ key: "law:" + law, score: 700, kind: "Law", label: "Public Law " + law, name: "", where: "→ U.S. Congress › Laws & Amendments", order: 0, open: { dash: "d:congress", tab: "laws-amendments", pick: ["Law", law] } }); return true; }
    var id = /^(\d{2,3}|h|s[. ])/i.test(q) && T.billId(q);
    if (!id) return false;
    var part = /^(\d+)-(.+)$/.exec(id), said = /^\s*\d/.test(q), now = S.congress(ctx.now), text = T.billLabel(id).replace(/ \(.*$/, "");
    function row(n, score, note) {
      var b = n + "-" + part[2];
      out({ key: "bill:" + b, score: score, kind: "Bill", label: text, name: nth(n) + " Congress" + (note ? " · " + note : ""), where: "→ U.S. Congress › Legislation", order: 0, open: { dash: "d:congress", tab: "legislation", pick: ["Bill", b] } });
    }
    if (said) { row(+part[1], 700); return true; }
    // a new Congress starts its numbers again: until a bill is known to exist there, the last one's comes first
    var there = ctx.bills && ctx.bills(now.n + "-" + part[2]), early = now.days < 120 && !there;
    row(now.n, early ? 690 : 700, early ? "new Congress, not confirmed yet" : "");
    row(now.n - 1, early ? 700 : 690);
    return true;
  }
  var DEBT = { treasury: "US", ust: "US", bund: "DE", gilt: "UK", jgb: "JP", btp: "IT", oat: "FR", bono: "ES" };
  /** "us 10 year", "10y bund", "germany 2 year yield": the code of a government yield, or null. */
  S.yield = function (text) {
    var p = " " + plain(text) + " ", m = / (\d{1,2}) ?(?:y|yr|yrs|year|years) /.exec(p);
    if (!m) return null;
    var rest = (p.slice(0, m.index + 1) + p.slice(m.index + m[0].length)).replace(/ (government|govt|sovereign|benchmark|yields?|bonds?|notes?|rates?|the|of|s) (?=(.*))/g, " ").replace(/ (government|govt|sovereign|benchmark|yields?|bonds?|notes?|rates?) /g, " ").trim();
    var toks = rest ? rest.split(" ").map(stem) : [], code = null;
    toks = toks.filter(function (t) { if (Object.prototype.hasOwnProperty.call(DEBT, t) && (!code || code === DEBT[t])) { code = DEBT[t]; return false; } return true; });
    if (toks.length) { var c = COUNTRY.get(toks.join(" ")); if (!c || !c.code || (code && c.code !== code)) return null; code = c.code; }
    code = code || "US";
    return code + m[1] + "Y";
  };

  /** Every match of a query read one way. toks: the words looked for; raw: the same as typed. */
  function read(ix, q, raw, toks, ctx, out) {
    var C = ix.companies, phrase = toks.join(" "), one = toks.length === 1, open = !/\s$/.test(ctx.typed || q), i;

    // a ticker
    var known = S.symbol(C, q);
    if (known) out(known.i >= 0 ? companyRow(ix, known.i, 800, { ticker: true }) : typedRow(C, known.sym, 800));
    if (one && !known) {
      var up = q.toUpperCase();
      for (i = 0, i = 0; i < C.n && up.length > 1 && /^[A-Z0-9^]+$/.test(up); i++) if (C.sym[i].indexOf(up) === 0) out(companyRow(ix, i, 395, { weak: true }));
    }
    if (q.charAt(0) === "$") return;

    // topics, dashboards, tabs, cards
    ix.places.topics.forEach(function (t) {
      var s = t.words.indexOf(phrase) >= 0 ? (MARKET_WORDS.has(phrase) ? 850 : 609) : 0;
      if (!s && toks.length > 1 && toks.every(function (x) { return t.words.indexOf(x) >= 0; })) s = 605;       // "ism pmi": every word names it
      if (!s && phrase.length > 2) t.words.some(function (w) { return w.indexOf(phrase) === 0 && open && (s = 425); });
      if (!s && toks.length > 1) t.words.some(function (w) { w = " " + w + " "; return toks.every(function (x) { return w.indexOf(" " + x + " ") >= 0; }) && (s = 412); });
      if (s) t.to.forEach(function (d, n) { out(placeRow(ix, d, n ? Math.min(s, 609) - n : s, ctx, { name: t.title, said: s > 600, topic: s > 600, weak: s < 600 })); });
    });
    scan(ix, toks, open, function (d, s, good) { out(placeRow(ix, d, s, ctx, { said: s === 590 || (good && s >= 600), weak: !good })); });

    // a country
    var c = !ctx.only && COUNTRY.get(phrase);
    if (c) countryRows(ix, c, known ? 850 : 700, ctx, out);
    var unseen = c && !["d:macro-country/snapshot", "d:rates/by-country"].some(function (p) { var d = ix.places.at.get(p); return d && covers(d, c); });
    if (unseen) {                                                  // Taiwan: no page can be set to it, and a company that carries its name is not what was asked
      var say = out, why = "No page here can be set to " + c.name + ".";
      ctx.none = why;
      out = function (r) { say(r.open.symbol && r.score < 700 ? Object.assign(r, { score: Math.min(r.score, 392), choose: why + " These mention it." }) : r); };
    }
    else if (phrase.length > 2 && open && !ctx.only) COUNTRY.forEach(function (x, n) { if (n.indexOf(phrase) === 0) countryRows(ix, x, 420, ctx, function (r) { out(Object.assign(r, { weak: true })); }, true); });

    // what a company page shows, asked without a company: the card opens for the company the page is on
    var bareAsk = COMPANY_ASK.map.get(phrase), bd = bareAsk && bareAsk[1] && ix.places.at.get(bareAsk[1]);
    if (bd) out(placeRow(ix, bd, one ? 545 : 588, ctx, { said: !one || !everyday(phrase), weak: one && everyday(phrase) }));
    var up2 = one && q.toUpperCase(), now = up2 && /^[A-Z0-9]{2,5}$/.test(up2) && ctx.value && ctx.value("d:eq-company", "Symbol"), cmd = now && command(now, up2);
    if (cmd) out(Object.assign(cmd, { score: WORD_CODES.has(up2) ? 340 : known ? 790 : 690, about: C.at.has(now) ? C.name[C.at.get(now)] : "", order: 0 }));

    // a company by name
    var hits = byName(ix, toks, 8, raw.join(" "), open);
    hits.forEach(function (h) { out(companyRow(ix, h[0], h[1], { weak: !h[2], alias: h[1] === 560 })); });

    // something about a company or a country, unless the words are a company's whole name ("bank of america")
    if (toks.length > 1 && !ctx.only && !hits.some(function (h) { return h[1] >= 555; })) together(ix, q, raw, toks, open, ctx, out);

    // an action, in plain words
    if (!ctx.only) doable(ctx).forEach(function (a) {
      if (a.words.indexOf(phrase) >= 0) out(Object.assign(actionRow(a, 588), { said: true }));
      else if (phrase.length > 3 && a.words.some(function (w) { return w.indexOf(phrase) === 0; })) out(Object.assign(actionRow(a, 394), { weak: true }));
    });
  }
  function doable(ctx) { return ctx.without ? ACTIONS.filter(function (a) { return ctx.without.indexOf(a.id) < 0; }) : ACTIONS; }
  function actionRow(a, score) {
    return { key: "act:" + a.id, score: score, kind: "Action", label: a.label, name: "", where: a.where, order: ACTIONS.indexOf(a), sure: a.sure, open: { action: a.id } };
  }
  function countryRows(ix, c, score, ctx, out, brief) {
    [["d:macro-country/snapshot", ""], ["d:rates/by-country", "/rates"]].slice(0, brief ? 1 : 2).forEach(function (x, n) {
      var d = ix.places.at.get(x[0]);
      if (!d || !covers(d, c)) return;
      out({ key: "cty:" + c.key + x[1], score: score - n * 5, kind: "Country", label: c.name, name: "", where: "→ " + d.show, order: COUNTRIES.indexOf(c), open: { dash: d.dash, tab: d.tab, pick: ["Country", c.key] } });
    });
    var y = !brief && c.code && T.sec.yieldOf(c.code + "10Y");
    if (y) out(yieldRow(y, score - 10));
  }
  /** Whether a page can be set to a country, and its card has figures for it. */
  function covers(d, c) {
    var takes = d.link && d.link.takes;
    return (!d.countries || d.countries.has(c.key)) && (!takes || [c.key].concat(W.countryNames[c.key] || []).some(function (k) { return takes.has(k); }));
  }
  function yieldRow(y, score) {
    return { key: "yld:" + y.label, score: score, kind: "Yield", label: y.label, name: y.name, where: "→ Markets Summary › Chart", order: 0, open: { yield: y.label } };
  }

  function together(ix, q, raw, toks, open, ctx, out) {
    var C = ix.companies, found = false, noted = null, way = open && heading(ix, toks.join(" "));
    entities(ix, raw, toks, open).forEach(function (e) {
      var ask = e.rest.filter(function (t) { return t; });
      if (!ask.length) return;
      if (way && !e.country) { e.half = true; e.sure = false; }
      if (e.country) {
        var us = e.country.key === "united_states", d = subject(ix, COUNTRY_ASK, ask, "company", countryCard), more = d && d.several;
        if (more) d = more;
        if (us) {
          var p = ask.join(" ");                              // "us inflation" is the U.S. page on it, "us" only says which country
          ix.places.topics.forEach(function (t) { if (t.words.indexOf(p) >= 0) out(placeRow(ix, t.to[0], 866, ctx, { name: t.title })); });
        }
        if (d && !covers(d, e.country)) {                    // no figures there: keep the country, never show another one's
          countryRows(ix, e.country, 345, ctx, function (r) { out(Object.assign(r, { choose: "“" + e.rawRest.join(" ") + "” is not available here for " + e.country.name + "." })); });
          return;
        }
        if (d) out(joined(ix, d, { kind: "Country", value: e.country.key, shown: e.country.name, name: "", group: "Country" }, us ? 408 : 865, ctx, more ? { choose: "“" + e.rawRest.join(" ") + "” can be more than one thing. Type on, or pick a row." } : null));
        return;
      }
      var code = e.rawRest.length === 1 ? e.rawRest[0].toUpperCase() : "";
      var cmd = code && command(e.sym, code), wordy = cmd && (e.half || (WORD_CODES.has(code) && !e.sure));
      if (cmd && open && code.length === 1 && e.named) { cmd = null; found = true; }                       // "procter & g" is on its way to Gamble
      var kind = e.i < 0 ? T.sec.kind(e.sym) === "market" ? "market" : "company" : { e: "fund", m: "fund", q: "company" }[C.kind[e.i]] || "market";
      if (cmd && !(e.named && !e.sure)) { out(Object.assign(cmd, { score: wordy ? 350 : 900, about: e.i >= 0 ? C.name[e.i] : "", order: 0, guess: e.i < 0, weak: !!e.half })); found = true; }
      var card = subject(ix, COMPANY_ASK, ask, kind, kind === "fund" ? fundCard : companyCard), several = card && card.several;
      if (several) card = several;
      if (cmd && cmd.score === 900 && e.exact) {                  // the command first, then the company itself
        out(e.i >= 0 ? companyRow(ix, e.i, 890) : typedRow(C, e.sym, 890));
        return;
      }
      if (!card) { if (e.sure && (!noted || e.used.length > noted.used.length)) noted = e; return; }
      found = true;
      var list = [e.i].concat(e.twins || []), many = list.length > 1;
      if (e.sure && !many && e.i >= 0) out(companyRow(ix, e.i, 860));
      list.forEach(function (i, n) {
        var sym = i < 0 ? e.sym : C.sym[i];
        out(joined(ix, card, { kind: i < 0 ? "Ticker" : KIND[C.kind[i]][0], value: sym, shown: sym, name: i < 0 ? "" : C.name[i], group: "Symbol" }, (e.sure ? e.exact ? 872 : 870 : 398) - n, ctx,
          { choose: many ? "Which listing? Pick one." : several && e.sure ? "“" + e.rawRest.join(" ") + "” can be more than one thing. Type on, or pick a row." : e.sure ? "" : "Is this the company you mean?", used: e.used, order: n }));
      });
    });
    // a company that is certain and a request nothing answers: keep the company, say what was not found
    if (!found && noted) {
      var lone = words(noted.rawRest[noted.rawRest.length - 1] || "").pop();
      if (lone && begins(ix, lone)) out(noted.i >= 0 ? companyRow(ix, noted.i, 340, { choose: "Type on, or pick the company." }) : typedRow(C, noted.sym, 340, { choose: "Type on, or pick the ticker." }));      // a word that is not finished yet
      else out(noted.i >= 0 ? companyRow(ix, noted.i, 340, { missing: noted.rawRest.join(" "), choose: "No card for “" + noted.rawRest.join(" ") + "”. The company is kept: open it, or change the words." }) : typedRow(C, noted.sym, 340, { choose: "No card for “" + noted.rawRest.join(" ") + "”." }));
    }
    // a command with a ticker this list does not know ("ABCD FA")
    if (!found && !way && raw.length === 2 && /^[A-Z0-9.^=-]{1,12}$/.test(raw[0].toUpperCase()) && !COUNTRY.has(toks[0]) && !PLAIN.has(toks[0]) && !S.symbol(C, raw[0]) && !WORD_CODES.has(raw[1].toUpperCase()) && !ix.places.words.has(toks[0])) {
      var c2 = command(raw[0].toUpperCase(), raw[1]);
      if (c2) out(Object.assign(c2, { score: 900, about: "Not in the list on this computer: opens as typed", guess: true, order: 0 }));
    }
  }

  // ---------- lists of tickers ----------
  /**
   * A pasted list: { symbols, names, unknown, repeated, over, columns, column } or null when the text is not a list.
   * Commas, semicolons, tabs and new lines separate; spaces do only when every word is a ticker in capitals. From a table
   * only the column of tickers is taken, and nothing of the others is kept.
   */
  S.list = function (C, text) {
    text = String(text == null ? "" : text).trim();
    if (!text || text.length > 20000) return null;
    var lines = text.split(/\r?\n/).map(function (l) { return l.trim(); }).filter(Boolean), cells, columns = 1, column = 0;
    function of(s) { s = s.replace(/^["']|["']$/g, "").trim(); var k = s && !/^\d{1,3}$/.test(s) ? S.symbol(C, s) : null; return k; }
    if (/\t/.test(text) || (lines.length > 1 && lines.every(function (l) { return l.split(/[;,]/).length > 1 && l.split(/[;,]/).length === lines[0].split(/[;,]/).length; }) && lines[0].split(/[;,]/).length > 1 && lines.some(function (l) { return /[;,]\s*[\d.]+/.test(l); }))) {
      var grid = lines.map(function (l) { return l.split(/\t/.test(text) ? "\t" : /[;]/.test(l) ? ";" : ","); });
      columns = Math.max.apply(null, grid.map(function (r) { return r.length; }));
      var best = -1;
      for (var c = 0; c < columns; c++) {
        var hits = grid.filter(function (r) { var k = of(r[c] || ""); return k && k.i >= 0 && !/^(ticker|symbol|name|qty|quantity|cost|price|shares|currency|usd|eur|gbp|gbx|cad)$/i.test((r[c] || "").trim()); }).length;
        if (hits > best) { best = hits; column = c; }
      }
      if (lines.length === 1) { cells = grid[0]; columns = 1; column = 0; }
      else {
        cells = grid.map(function (r) { return r[column] || ""; });
        if (cells.length > 1 && /^"?(ticker|symbol|instrument|security|name|code|stock)"?s?$/i.test(cells[0].trim())) cells.shift();
        if (best < 1) return null;
      }
    } else if (/[,;]/.test(text) || lines.length > 1) cells = text.split(/[,;\r\n]+/);
    else {
      cells = text.split(/\s+/);
      if (text !== text.toUpperCase() || !cells.every(function (w) { var k = of(w); return k && k.i >= 0; })) return null;
    }
    cells = cells.map(function (w) { return w.replace(/^["'\s]+|["'\s]+$/g, ""); }).filter(Boolean);
    if (cells.length < 2 && columns < 2) return null;
    var out = { symbols: [], names: [], unknown: [], repeated: 0, over: 0, columns: columns, column: column }, seen = new Set(), sure = 0;
    cells.forEach(function (w) {
      var k = of(w);
      if (k) {
        if (k.i >= 0) sure++;
        if (seen.has(k.sym)) { out.repeated++; return; }
        seen.add(k.sym); out.symbols.push(k.sym); out.names.push(k.i >= 0 ? C.name[k.i] : "");
      } else if (out.unknown.indexOf(w) < 0) out.unknown.push(w);
    });
    if (!sure || (out.unknown.length && out.symbols.length < out.unknown.length)) return null;
    out.over = Math.max(0, out.symbols.length - MAX_LIST);
    return out;
  };

  // ---------- a query ----------
  /**
   * One word can be a ticker and something else. The page, topic, action or finance term comes first and the ticker second,
   * unless the company is large, on a list, recently opened, or simply called that. Where both are likely, neither is taken.
   */
  function settle(ix, q, toks, ctx, got) {
    var C = ix.companies, rows = Array.from(got.values()), t = rows.filter(function (r) { return r.ticker; })[0];
    if (t && /^[A-Za-z]{2,}$/.test(q)) {
      var phrase = toks.join(" "), i = C.at.get(t.open.symbol), size = rank(C, i), mine = [].concat(ctx.lists || [], ctx.recent || []).indexOf(t.open.symbol) >= 0;
      var other = rows.filter(function (r) { return r.open.symbol && r !== t && !r.weak && r.score >= 500 && r.order < size && bare(C, C.at.get(r.open.symbol)) !== bare(C, i); }).sort(function (a, b) { return b.score - a.score || a.order - b.order; })[0];
      var said = rows.filter(function (r) { return r.said; }), exact = C.sym[i] === q.toUpperCase(), large = size < LARGE && exact && !(C.kind[i] === "e" && everyday(phrase)), named = size < BIG && bare(C, i) === phrase;
      function best(list) { return list.reduce(function (s, r) { return Math.max(s, r.score); }, 0); }
      if (mine) { /* the reader's own */ }
      else if (other && !(said.length && !large)) {
        other.score = 802; t.score = 801;
        other.choose = t.choose = "“" + q + "” is " + other.name.replace(/\.$/, "") + " (" + other.label + ") and the ticker of " + t.name.replace(/\.$/, "") + ". Pick one.";
      } else if (large) {
        if (TOPIC.has(q.toLowerCase()) && rows.some(function (r) { return r.topic && r.score < 800; })) rows.forEach(function (r) { if (r.topic || r === t) { r.score = r === t ? 608.5 : r.score; r.choose = "“" + q + "” is a topic and the ticker of " + t.name.replace(/\.$/, "") + ". Pick one."; } });
      } else if (said.length) t.score = Math.min(t.score, best(said) - 0.5);
      else if (!named && !ctx.only && ordinary(ix, stem(phrase))) {
        var good = rows.filter(function (r) { return !r.weak && !r.open.symbol; });
        if (good.length) t.score = Math.min(t.score, best(good) - 0.5);
        else if (q !== q.toUpperCase() || PLAIN.has(phrase) || TERMS.has(phrase) || SUBJECT.has(phrase) || ASKED.has(phrase)) { t.score = 399; t.choose = "“" + q + "” is also an ordinary word. Pick the row to open " + t.label + "."; }
      }
    }
    rows.forEach(function (r) { if (r.weak && r.score > 300) r.score = 300 + (r.score - 300) * 0.3; });
    // two titles that hold the words equally well: neither is taken
    var top = rows.filter(function (r) { return !r.weak; }).sort(function (a, b) { return b.score - a.score || (a.order || 0) - (b.order || 0); }), a = top[0], b = top[1];
    if (a && b && !a.said && a.score === b.score && a.score < 500 && a.open.dash && b.open.dash && a.label !== b.label && !a.choose) { a.choose = b.choose = "Several pages match. Pick one."; }
  }
  /** A card that stands on several pages is one row, for the page that fits best, and says how many more have it. */
  function once(rows) {
    var seen = new Map();
    return rows.filter(function (r) {
      var k = r.kind === "Card" && r.same && [r.same, r.label, r.about].join("\n"), first = k && seen.get(k);
      if (first) { first.push(r.where); return false; }
      if (k) seen.set(k, [r]);
      return true;
    }).map(function (r) {
      var all = r.same && seen.get([r.same, r.label, r.about].join("\n"));
      if (all && all[0] === r && all.length > 1) r.where += " · also on " + (all.length > 2 ? all.length - 1 + " other pages" : all[1]);
      return r;
    });
  }
  function finish(rows, ctx, more) {
    var recent = ctx.recent || [], lists = ctx.lists || [], count = {}, out = [];
    function near(r) { var s = r.open && r.open.symbol; return !s ? 0 : lists.indexOf(s) >= 0 ? 2 : recent.indexOf(s) >= 0 ? 1 : 0; }
    rows.sort(function (a, b) {
      return b.score - a.score || near(b) - near(a) || (a.order || 0) - (b.order || 0) || a.label.length - b.label.length || (a.label < b.label ? -1 : a.label > b.label ? 1 : 0);
    });
    if (more && more.all) return Object.assign({ rows: rows, first: rows[0] ? rows[0].key : null, hint: "", ask: null }, more);
    rows = once(rows);
    rows.forEach(function (r) {
      var k = r.kind === "Card" || r.kind === "Page" || r.kind === "Dashboard" ? "place" : /^(ask|cmd):/.test(r.key) ? "ask" : r.open && r.open.symbol ? "symbol" : r.kind;
      count[k] = (count[k] || 0) + 1;
      if (count[k] <= (k === "place" ? MAX_KIND + 2 : MAX_KIND) && out.length < MAX_ROWS) out.push(r);
    });
    var top = out[0], C = ctx.companies, dated = C && age(C, ctx.now) > OLD && out.filter(function (r) { return r.open && r.open.symbol && C.at.has(r.open.symbol); })[0];
    if (dated) dated.name += " (as of the list of " + day(C.day) + ": the ticker may have changed hands since)";
    return Object.assign({ rows: out, first: top && !top.choose && !top.weak ? top.key : null, hint: top && (top.choose || top.note) || "", ask: null }, more);
  }

  /**
   * The same answer for a box that takes a security and nothing else (Symbol, a watchlist). A ticker typed in full is always
   * taken there. ctx: empty; yields (a government yield is taken too); list (several tickers at once are); offer (false: no worldwide search).
   */
  S.securities = function (ix, typed, ctx) {
    var r = S.find(ix, typed, Object.assign({}, ctx, { only: true, none: "Not in the list on this computer." }));
    if (!r.q) return r;
    r.rows = r.rows.filter(function (x) { return x.open.lookup || (ctx.list && x.open.list) || (ctx.yields && x.open.yield) || (x.open.symbol && !x.open.dash); });
    if (!r.rows.some(function (x) { return x.key === r.first; })) r.first = null;
    if (!r.rows.length && /^[A-Za-z0-9.^=-]{1,12}$/.test(r.q)) {
      r.rows = [typedRow(ix.companies, r.q.toUpperCase(), 100)];
      r.hint = "Not in the list on this computer. Pick the row to take it as typed.";
    } else if (!r.rows.length) r.hint = r.hint || "Not in the list on this computer.";
    return r;
  };
  /** ctx: value(dash, group) (what a page is set to now), recent and lists (tickers), empty (rows for an empty box), now, bills(id), offer (false: no worldwide search), without (ids of actions that are not here). */
  S.find = function (ix, typed, ctx) {
    ctx = Object.assign({}, ctx, { typed: String(typed == null ? "" : typed) });
    var q = ctx.typed.replace(/\s+/g, " ").replace(/^[ ,;]+|[ ,;]+$/g, ""), got = new Map(), C = ctx.companies = ix.companies;
    function out(r) {
      var old = got.get(r.key);
      if (!old || old.score < r.score || (old.score === r.score && old.weak && !r.weak)) { if (old && old.ticker) r.ticker = true; got.set(r.key, r); }
    }
    function best(good) { var s = 0; got.forEach(function (r) { if (r.score > s && !(good && r.weak)) s = r.score; }); return s; }
    function end(more) { return Object.assign(finish(Array.from(got.values()), ctx, more), { q: q }); }
    if (!q) return { q: "", rows: ctx.empty || [], first: null, hint: "", ask: null };
    var many = (!ctx.only || ctx.list) && S.list(C, ctx.typed);
    if (many && !(q.split(" ").length === 2 && !/[,;\t\n]/.test(ctx.typed) && command(q.split(" ")[0].toUpperCase(), q.split(" ")[1]))) {
      out({ key: "list:" + many.symbols.join(","), score: 950, kind: "List", label: many.symbols.length + (many.symbols.length === 1 ? " ticker" : " tickers"), name: many.symbols.slice(0, 8).join(", ") + (many.symbols.length > 8 ? "…" : ""),
        where: "→ review before adding to a list", order: 0, open: { list: many } });
      many.symbols.slice(0, MAX_KIND).forEach(function (s, n) { out(C.at.has(s) ? companyRow(ix, C.at.get(s), 900 - n) : typedRow(C, s, 900 - n)); });
      return end({ hint: many.unknown.length ? "Not recognised: " + many.unknown.slice(0, 5).join(", ") : "" });
    }
    if (q.length > 120) return end({ hint: "Too long to look up. Use a ticker, a name or a few words." });
    if (q.charAt(0) === ">" && !ctx.only) {
      var want = words(q.slice(1));
      doable(ctx).forEach(function (a) {
        if (!want.length) return out(actionRow(a, 500));
        var p = want.join(" "), all = a.words.concat(words(a.label).join(" "));
        if (all.indexOf(p) >= 0) out(actionRow(a, 900));
        else if (all.some(function (w) { return w.indexOf(p) === 0; })) out(actionRow(a, 800));
        else if (want.every(function (x) { return all.some(function (w) { return (" " + w).indexOf(" " + x) >= 0; }); })) out(actionRow(a, 700));
      });
      var acts = Array.from(got.values()).sort(function (a, b) { return b.score - a.score || a.order - b.order; });
      return end({ all: true, first: want.length && acts[0] && (acts[0].score === 900 || !acts[1] || acts[1].score < acts[0].score) ? acts[0].key : null, hint: got.size ? "" : "No such action. Type > to see them all." });
    }
    // full-width letters and digits are offered in their plain form, to be confirmed
    var wide = /[\uff01-\uff5e\u3000]/.test(q);
    if (wide) q = q.normalize("NFKC").replace(/\s+/g, " ").trim();

    var note = identifiers(q, out), m;
    if (note == null) {
      if ((m = /^(?:cik ?:? ?)(\d{1,10})$/i.exec(q) || /^(\d{10})$/.exec(q))) {
        var at = C.byCik.get(Number(m[1]).toString(36));
        if (at == null) note = "No listed company with this SEC number on this computer.";
        else out(companyRow(ix, at, 700, { where: "SEC CIK " + m[1].padStart(10, "0") + " → Company" }));
      } else if ((m = /^FRED: ?([A-Z0-9_.]+)$/i.exec(q))) {
        var id = m[1].toUpperCase();
        out({ key: "ser:FRED:" + id, score: 700, kind: "FRED", label: "FRED:" + id, name: "FRED series " + id, where: "→ Markets Summary › Chart", order: 0, open: { symbol: "FRED:" + id, type: "", name: "" } });
        var ex = ix.places.at.get("d:explorers/fred-bls");
        if (ex) out(placeRow(ix, ex, 690, ctx));
      } else {
        var one = T.parseMnemonic(q), y = one && one.yield ? T.sec.yieldOf(one.yield) : null;
        if (one && !one.yield && !one.jump) out({ key: "cmd:" + one.label, score: 900, kind: "Command", label: one.label, name: one.name, where: one.where, order: 0, open: { dash: one.dash, tab: one.tab, widgetId: one.widgetId, command: true } });
        if (!y) { var said = S.yield(q); y = said && T.sec.yieldOf(said); if (said && !y) note = "No feed for a yield of that maturity."; }
        if (y) {
          out(yieldRow(y, 900));
          var cc = COUNTRIES.filter(function (c) { return c.code === y.label.slice(0, 2); })[0], br = ix.places.at.get("d:rates/by-country");
          if (cc && br) out({ key: "cty:" + cc.key + "/rates", score: 890, kind: "Country", label: cc.name, name: "", where: "→ " + br.show, order: 0, open: { dash: br.dash, tab: br.tab, pick: ["Country", cc.key] } });
        }
        if (/^(?:YIELD:)?[A-Z]{2}\d{1,2}Y$/i.test(q) && !y) note = "No yield feed under " + q.toUpperCase() + ".";
        else if (ctx.only || !papers(q, ctx, out)) look();
      }
    }
    function look() {
      var raw = q.split(" "), toks, kept, i;
      raw = raw.filter(function (w) { return plain(w); });
      if (!raw.length) return;
      // the words as typed and as compared stay side by side ("p/e" is two)
      toks = []; kept = [];
      raw.forEach(function (w) { words(w).forEach(function (t, n, all) { toks.push(t); kept.push(all.length > 1 ? t : w); }); });
      read(ix, q, kept, toks, ctx, out);
      if (best(true) < 400) {
        var left = [];
        for (i = 0; i < toks.length; i++) if (!FILLER.has(toks[i])) left.push(i);
        if (left.length && left.length < toks.length) {
          var pick = function (a) { return left.map(function (n) { return a[n]; }); };
          var short = pick(kept).join(" "), y2 = S.yield(short);
          if (y2 && (y2 = T.sec.yieldOf(y2))) out(yieldRow(y2, 700));
          // a lone word left over is not a ticker someone typed ("the all" is not Allstate)
          read(ix, left.length > 1 ? short : " ", pick(kept), pick(toks), ctx, function (r) { if (!(left.length === 1 && r.open.symbol && r.score < 500)) out(r); });
          toks = pick(toks); kept = pick(kept);
        }
      }
      if (best() < 400) respell(toks, kept);
      if (best() < 300) closest(toks);
      settle(ix, q, toks, ctx, got);
    }
    function respell(toks, kept) {
      var voc = vocabulary(ix), options = [];
      toks.forEach(function (t, i) {
        if (t.length < 4 || S.symbol(C, kept[i]) || everyday(t) || ix.places.words.has(t) || C.used.get(t) > 1) return;      // a word that is spelt right is no slip
        var list = voc[t.charAt(0)] || [];
        if (list.some(function (w) { return w[0].indexOf(t) === 0; })) return;
        var near = list.filter(function (w) { return oneOff(t, w[0]); }).sort(function (a, b) { return a[1] - b[1]; }).slice(0, 3);
        if (near.length) options.push([i, near]);
      });
      if (options.length !== 1) return;                             // one slip, in one word
      var at = options[0][0], t = toks[at], old = new Set(got.keys());
      options[0][1].forEach(function (w, n) {
        var toks2 = toks.slice(), raw2 = kept.slice();
        toks2[at] = raw2[at] = w[0];
        read(ix, toks2.length > 1 ? raw2.join(" ") : " ", raw2, toks2, ctx, function (r) {
          if (old.has(r.key) || r.score < 400 || r.guess) return;
          // a company is only taken for another when the slip is in a longer word, the company is a large one and nothing else is asked
          var company = !!r.open.symbol || (r.used && r.used.indexOf(w[0]) >= 0);
          var safe = company ? (r.open.symbol && toks.length === 1 && t.length > (t.length === w[0].length ? 5 : 3) && w[0].length > 4 && r.order < BIG) : w[0].length > 5;
          out(Object.assign(r, { score: 200 + r.score / 8 - n * 10, fixed: w[0], weak: false, said: false, topic: false, choose: safe && !r.weak ? r.choose || "" : "Did you mean this? Nothing was found for “" + q + "”.", note: "Nothing for “" + q + "”. Showing “" + toks2.join(" ") + "”." }));
        });
      });
    }
    function closest(toks) {
      var docs = ix.places.docs, N = docs.length, seen = ix.places.words, weight = toks.map(function (t) { return Math.log(1 + N / (1 + (seen.get(t) || 0))); });
      var total = weight.reduce(function (a, b) { return a + b; }, 0), found = [];
      if (toks.length < 2) return;
      docs.forEach(function (d) {
        var sum = 0, inName = 0, aka = d.k.join("");
        toks.forEach(function (t, k) {
          var w = t.length < 4 ? " " + t + " " : " " + t;
          if (d.n.indexOf(w) >= 0 || aka.indexOf(w) >= 0) { sum += weight[k]; inName += weight[k]; }
          else if (d.p.indexOf(w) >= 0) sum += weight[k] * 0.8;
          else if (d.h.indexOf(w) >= 0) sum += weight[k] * 0.6;
        });
        if (inName && sum / total >= 0.4) found.push([d, sum + inName * 0.3]);
      });
      found.sort(function (a, b) { return b[1] - a[1] || a[0].i - b[0].i; });
      found.slice(0, 6).forEach(function (f, n) { out(placeRow(ix, f[0], 250 - n, ctx, { choose: "No exact match. These come closest." })); });
    }

    // a ticker nobody knows here: offered last, never taken by itself
    if (note == null && !best() && /^[A-Z]{1,5}$/.test(q)) out(typedRow(C, q, 100, { choose: "Not in the list on this computer." }));
    var res = end();
    if (wide) { res.rows.forEach(function (r) { r.choose = r.choose || "Read as “" + q + "”. Pick a row to confirm."; }); res.first = null; res.hint = res.rows.length ? "Read as “" + q + "”. Pick a row to confirm." : ""; }
    if (note) res.hint = note;
    if (!res.rows.length && !res.hint) res.hint = ctx.none || "Nothing here matches.";
    if (ctx.offer !== false && q.length > 1 && q.length <= 60 && !/[<>{}]/.test(q) && !note) res.ask = { key: "ask:wide", kind: "Worldwide", label: "Search worldwide for “" + q + "”", name: "", where: "sends these words to Yahoo Finance", open: { wide: q } };
    return res;
  };

  // ---------- what a row does ----------
  /** The row as the entry the page's goTo() takes, or { action | list | lookup | wide } for the page to handle itself. */
  S.entry = function (r) {
    var o = r.open, base = { kind: r.kind, label: r.label, name: r.name, where: r.where };
    if (o.action || o.list || o.lookup || o.wide) return Object.assign(base, o);
    if (o.yield) return T.parseMnemonic(o.yield);
    if (o.symbol) return Object.assign(base, { sec: { symbol: o.symbol, name: o.name, type: o.type }, entity: T.entities.resolve("symbol", o.symbol, { name: o.name || o.symbol }) });
    Object.assign(base, { dash: o.dash, tab: o.tab, uid: o.uid, choice: o.choice, widgetId: o.widgetId });
    if (o.command) base.cmd = true;
    if (o.pick) {
      var stock = /^(Symbol|Issuer|Bank)$/.test(o.pick[0]) && !(o.more && o.more.Bond);
      base.jump = { label: r.name || r.label, dash: o.dash, tab: o.tab, group: o.pick[0], value: o.pick[1], groups: o.more,
        entity: stock ? T.entities.resolve("symbol", o.pick[1], { name: o.name || o.pick[1] }) : undefined };
      if (stock && /^(ask|cmd):/.test(r.key)) base.remember = o.pick[1];
    }
    return base;
  };

  // ---------- what Enter may open ----------
  /**
   * The state behind a search box or a picker, without the page. The choice is a key, never a position, so rows that
   * arrive late cannot change it; it exists only while its row is on show and the text is the text it was found for.
   *
   *   type(text)                      each input event        compose(true) / compose(false, text)   an input method starts / commits
   *   move(1 | -1), point(key)        arrows, a real pointer move        leave()   the pointer left the list
   *   press(key), tap(key) -> row or null    pointerdown and click. A row that moved under the finger a moment ago is marked, not opened
   *   enter(event) -> row or null     null: nothing to open. A row marked `sure` is returned at the second Enter; until then `asking` is its key
   *   ask() -> token, answer(token, rows | null)              a worldwide lookup the reader started, and its one reply
   *   refresh()                       same text, newer index: the rows down to the chosen one and the one under the pointer stay where they are
   *   replace(rows)                   a filter changed what is on show
   *   hide()                          the list lost its place on screen: nothing can be opened until show(), which gives back the row chosen by hand
   *   again()                         the text is looked up as if it had just been typed (byHand(): was the row chosen by hand?)
   *   clear()                         Escape, blur, a pick
   */
  S.choice = function (opts) {
    var M = { text: "", rows: [], key: null, hint: "", open: false, composing: false, asking: null, wide: null, more: [] }, turn = 0;
    var clock = opts.clock || function () { return Date.now(); }, mine = false, under = null, away = null, moved = new Map(), SETTLE = 350;
    function changed() { if (opts.change) opts.change(M); }
    function all() { return M.rows.concat(M.more); }
    function at(key) { return key == null ? -1 : all().findIndex(function (r) { return r.key === key; }); }
    function has(key) { return at(key) >= 0; }
    /** Puts new rows on show and remembers which of them changed place, and when. */
    function put(rows, more) {
      var was = all().map(function (r) { return r.key; }), t = clock();
      M.rows = rows; if (more) M.more = more;
      var now = new Map();
      if (was.length) all().forEach(function (r, i) { if (was[i] !== r.key) now.set(r.key, t); else if (moved.has(r.key)) now.set(r.key, moved.get(r.key)); });
      moved = now;
    }
    function fill(late) {
      var res = opts.find(M.text), rows = res.rows.concat(res.ask ? [res.ask] : []);
      var fixed = late ? Math.max(mine ? at(M.key) : -1, at(under)) : -1;
      if (fixed >= 0) {
        var fresh = new Map(), kept = all().slice(0, fixed + 1), keys;
        rows.forEach(function (r) { fresh.set(r.key, r); });
        kept = kept.map(function (r) { return fresh.get(r.key) || r; }); keys = kept.map(function (r) { return r.key; });
        rows = kept.concat(rows.filter(function (r) { return keys.indexOf(r.key) < 0; }));
      }
      put(rows, late ? M.more.filter(function (r) { return !rows.some(function (x) { return x.key === r.key; }); }) : null);
      M.open = true;
      if (!late || !(M.wide && M.wide.state !== "asking")) M.hint = res.hint;
      if (!late) { mine = false; under = null; moved.clear(); }
      if (!mine) M.key = !late || M.key == null ? res.first : has(M.key) ? M.key : null;        // chosen by the text: kept, or found now that the list is there
      else if (!has(M.key)) { M.key = null; mine = false; }
      if (M.asking !== M.key) M.asking = null;
    }
    function drop() { M.wide = null; M.more = []; turn++; }
    M.all = all;
    M.type = function (text) {
      text = String(text == null ? "" : text);
      if (M.composing) { M.text = text; M.key = null; M.asking = null; return changed(); }
      if (M.open && text === M.text) return;                       // the same text again (a refocus, a stray event) changes nothing
      M.text = text; away = null; drop(); fill(false); changed();
    };
    M.compose = function (on, text) {
      M.composing = !!on;
      drop(); away = null;
      if (on) { M.key = null; M.asking = null; return changed(); }
      M.text = String(text == null ? M.text : text); fill(false); changed();
    };
    M.move = function (by) {
      if (!M.open || M.composing) return;
      var list = all(), i = at(M.key);
      if (!list.length) return;
      M.key = list[i < 0 ? (by > 0 ? 0 : list.length - 1) : Math.max(0, Math.min(list.length - 1, i + by))].key;
      mine = true; M.asking = null; changed();
    };
    M.point = function (key) {
      if (!M.open || M.composing || !has(key)) return;
      under = key; mine = true;
      if (key !== M.key) { M.key = key; M.asking = null; changed(); }
    };
    M.press = function (key) { if (M.open && !M.composing && has(key)) under = key; };
    M.leave = function () { under = null; };
    M.tap = function (key, e) {
      if (!M.open || M.composing || !has(key)) return null;
      var slid = clock() - (moved.has(key) ? moved.get(key) : -Infinity) < SETTLE;
      moved.delete(key);
      M.point(key);
      return slid ? null : M.enter(e);
    };
    M.enter = function (e) {
      if (M.composing || (e && (e.isComposing || e.keyCode === 229)) || !M.open) return null;
      var row = all()[at(M.key)];
      if (!row) { if (M.text.trim() && all().length && !(e && e.repeat) && !M.hint) { M.hint = "No row is chosen: pick one with the arrow keys."; changed(); } return null; }
      if (row.idle) return null;
      if (row.sure && M.asking !== row.key) { if (!(e && e.repeat)) { M.asking = row.key; changed(); } return null; }
      if (e && e.repeat) return null;
      if (row.open && (row.open.wide || row.open.lookup)) return M.wide && M.wide.state !== "failed" ? null : row;      // the list stays: its answer goes under it, and one search is enough
      M.clear();
      return row;
    };
    M.ask = function () {
      var q = M.text.replace(/\s+/g, " ").trim();
      if (!M.open || M.composing || !q || (M.wide && M.wide.state === "asking")) return null;
      M.wide = { q: q, turn: ++turn, state: "asking" }; M.more = []; changed();
      return { q: q, turn: turn };
    };
    M.answer = function (token, rows) {
      if (!token || !M.wide || M.wide.state !== "asking" || token.turn !== turn || !M.open || M.composing) return false;
      M.wide.state = rows ? "done" : "failed";
      M.hint = rows ? (rows.length ? "" : "Nothing found worldwide either.") : "Worldwide search is not available right now. The matches above still work.";
      var more = [], id = M.rows.findIndex(function (r) { return r.open && r.open.lookup; });
      if (id >= 0 && rows && rows.length === 1) {              // an ISIN names one security: its row says which, in the same place
        M.rows[id] = Object.assign({}, M.rows[id], { kind: rows[0].kind, label: rows[0].label, name: rows[0].name, where: rows[0].where, open: rows[0].open });
        rows = [];
      }
      (rows || []).forEach(function (r) {
        var i = M.rows.findIndex(function (x) { return x.key === r.key; }), old = M.rows[i];
        if (old) { if (old.guess && r.name) M.rows[i] = Object.assign({}, old, { name: r.name, kind: r.kind, open: r.open, where: r.where, guess: false }); }      // same row, same place, now with its name
        else if (more.length < 7 && !more.some(function (x) { return x.key === r.key; })) more.push(r);
      });
      M.more = more;
      changed();
      return true;
    };
    M.byHand = function () { return mine; };
    M.again = function () { if (M.composing) return; away = null; drop(); fill(false); changed(); };
    M.refresh = function () { if (M.open && !M.composing) { fill(true); changed(); } };
    M.replace = function (rows) { put(rows); M.open = true; if (!has(M.key)) { M.key = null; mine = false; } M.asking = null; changed(); };
    M.hide = function () {
      if (!M.open) return;
      if (M.wide && M.wide.state === "asking") drop();
      away = { key: mine ? M.key : null };
      M.open = false; M.key = null; M.asking = null; under = null; changed();
    };
    M.show = function () {
      if (M.composing || !away) return;
      var key = away.key, more = M.more, wide = M.wide;
      away = null; fill(false); M.more = more; M.wide = wide;
      if (key != null) { M.key = has(key) ? key : null; mine = has(key); }
      changed();
    };
    M.clear = function () { M.text = ""; M.rows = []; M.key = null; M.hint = ""; M.open = false; M.asking = null; mine = false; under = away = null; moved.clear(); drop(); changed(); };
    return M;
  };

  /** Rows for securities a worldwide lookup returned, in the form find() gives. */
  S.found = function (list) {
    return (list || []).filter(function (r) { return r && r.symbol; }).map(function (r) {
      return { key: "sym:" + String(r.symbol).toUpperCase(), kind: r.type_label || "Security", label: r.symbol, name: r.name || "", where: [r.exchange, "→ " + T.sec.where(r.symbol, r.type)].filter(Boolean).join("  "), order: 0, open: { symbol: r.symbol, type: r.type, name: r.name || "" } };
    });
  };

  // ---------- Add widget ----------
  /** The dialog's entries ({ b: {id}, d: definition, area, src }) for a query, best first, as rows keyed by backend and widget id. */
  S.widgets = function (lib, typed) {
    var toks = words(typed), phrase = toks.join(" "), whole = " " + phrase + " ", rows = [];
    lib.forEach(function (e, i) {
      var id = e.b.id + ":" + e.d.widgetId, s = 1;
      if (!e.sn) { e.sn = norm(e.d.name); e.sk = (W.means[e.d.widgetId] || "").split("|").filter(Boolean).map(norm); e.sh = norm([e.d.category, e.d.subCategory, e.src, e.area ? e.area.text : "", e.d.description, String(e.d.widgetId).replace(/_/g, " ")].join(" ")); }
      if (toks.length) {
        s = e.sn === whole ? 600 : e.sk.indexOf(whole) >= 0 ? 590 : e.sn.indexOf(" " + phrase) === 0 ? 450 : e.sn.indexOf(" " + phrase) > 0 ? 430 : 0;
        if (!s) {
          var name = toks.filter(function (t) { return e.sn.indexOf(" " + t) >= 0; }).length;
          if (toks.every(function (t) { return e.sn.indexOf(" " + t) >= 0 || e.sh.indexOf(" " + t) >= 0 || e.sk.some(function (a) { return a.indexOf(" " + t) >= 0; }); })) s = 300 + name * 10;
        }
      }
      if (s) rows.push({ key: id, score: s, label: e.d.name, order: i, entry: e });
    });
    return rows.sort(function (a, b) { return b.score - a.score || (toks.length ? a.label.length - b.label.length || a.entry.at - b.entry.at || 0 : 0) || a.order - b.order; });
  };
  S.words = words;
})(window.T = window.T || {});
