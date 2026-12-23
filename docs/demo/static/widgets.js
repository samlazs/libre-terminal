/* Widget cards: parameters, data loading and per-type rendering. */
(function (T) {
  "use strict";
  var el = T.el;
  var receivedAt = new WeakMap();   // keep the original fetch time when another card reuses this answer
  var dataCache = new Map();   // url -> {t, json}
  var optCache = new Map();    // url -> Promise<options>
  var TTL = 120000, MAX_INLINE_PARAMS = 5;

  function pick(obj, path) {
    if (!path) return obj;
    return path.split(".").reduce(function (o, k) { return o == null ? o : o[k]; }, obj);
  }
  function empty(v) { return v == null || v === "" || (Array.isArray(v) && !v.length); }
  function qs(params) {
    var u = new URLSearchParams();
    Object.keys(params).forEach(function (k) { var v = params[k]; if (!empty(v)) u.set(k, Array.isArray(v) ? v.join(",") : String(v)); });
    var s = u.toString();
    return s ? "?" + s : "";
  }
  function pretty(s) { return String(s).replace(/_/g, " ").replace(/\b\w/g, function (c) { return c.toUpperCase(); }); }

  // News feeds the terminal does not match itself (x_news has /api/list-view/news). Conservative: a missed story is better
  // than one about another company. A provider's tag, a $cashtag, "NASDAQ: ON", a ticker of four letters or more, a share
  // class or the company's name as it is written count; ON, IT and AI in prose do not, nor a U.S. ticker for a foreign listing.
  var NAME_TAIL = /[,.]?\s+(inc|corp|corporation|co|company|ltd|limited|plc|holdings?|group|sa|ag|nv|se|class [a-c])\.?$/i;
  var NAME_WORDS = new Set(("apple shell target visa gap block snap match oracle alphabet meta square coach progressive southern general american united " +
    "first national energy international global sun amazon next via best home dollar public carnival corning ball booking chevron intuitive insight " +
    "unity zoom dow plug core royal capital standard digital northern eastern western central great new financial advanced applied federal natural " +
    "enterprise future universal modern liberty green blue black white gold silver red world bank trust industrial china union strategic real star " +
    "premier principal prime pacific atlantic community technology waste management quantum computing solar buy storage electric motors foods steel " +
    "health care water data software systems services media power resources materials toast celsius consolidated allied british canadian ally root open carrier fortune discovery dominion").split(" "));
  var US_EXCHANGE = "NYSE(?: American| Arca)?|NASDAQ(?:GS|GM|CM)?|Nasdaq|AMEX|CBOE";
  var EXCHANGE = { TO: "TSX", V: "TSXV|TSX-V", L: "LSE|LON", DE: "XETRA|ETR|FRA", PA: "EPA|Euronext Paris" };
  function rxEsc(s) { return s.replace(/[.*+?^{}$()|[\]\\]/g, "\\$&"); }
  /** Map of story -> { symbols, exact }: which listed symbols it is about, and whether the provider tagged one. */
  function newsMatches(rows, symbols) {
    var matches = new Map();
    if (!rows || !rows.length || !symbols || !symbols.length) return matches;
    function canonical(s) { return String(s || "").trim().toUpperCase(); }
    var tests = Array.from(new Set(symbols.map(canonical).filter(Boolean))).map(function (s) {
      var share = /^([A-Z]{1,5})[.-]([A-C])$/.exec(s), abroad = share ? null : /^(.+)\.([A-Z]{1,4})$/.exec(s), t = { symbol: s, any: [], calm: null };
      var ticker = share ? share[1] + "[.-]" + share[2] : rxEsc(s);
      function whole(rx, flags) { return new RegExp("(^|[^\\w$.-])" + rx + "(?![\\w-]|\\.\\w)", flags || ""); }
      if (abroad) {
        t.any.push(whole(ticker));
        if (EXCHANGE[abroad[2]]) t.any.push(whole("(?:" + EXCHANGE[abroad[2]] + "):\\s?" + rxEsc(abroad[1]).replace(/-/g, "[.-]")));
      } else if (/^[A-Z][A-Z.-]*$/.test(s)) {
        t.any.push(whole("\\$" + ticker), whole("(?:" + US_EXCHANGE + "):\\s?" + ticker));
        if (share) t.any.push(whole(ticker)); else if (s.length >= 4) t.calm = whole(ticker);
      }
      var name = T.sec && T.sec.nameOf ? String(T.sec.nameOf(s) || "").trim() : "";
      while (NAME_TAIL.test(name)) name = name.replace(NAME_TAIL, "").replace(/\s+(?:&|and)$/, "").trim();
      name = name.replace(/^The (?=\S)/, "");             // The Home Depot is Home Depot in a headline
      // one word is a name only when it is no ordinary word; several words may be written in any case
      // or as a headline writes it: Yahoo's NVIDIA is Nvidia in the press. Plain words (First Solar) need their capitals too.
      var words = name.split(/\s+/), plain = words.every(function (w) { return NAME_WORDS.has(w.toLowerCase()); });
      var proper = words.map(function (w) { return w.charAt(0).toUpperCase() + w.slice(1).toLowerCase(); }).join(" ");
      // BILL Holdings is BILL, not Bill: a name that is also the ticker counts as it is written only.
      var written = "(?:" + (name.toUpperCase() === s ? [name] : [name, proper, name.toUpperCase()]).map(rxEsc).join("|") + ")";
      if (words.length > 1) t.any.push(plain ? whole(written + "(?! (?:[Ss]tocks|[Cc]ompanies|[Ff]irms|[Ii]ndustry|[Ss]ector|[Ss]tartups?|[Mm]akers|[Cc]osts|[Pp]rices)\\b)") : whole(rxEsc(name), "i"));
      else if (name.length >= 3 && !plain) t.any.push(whole(written));
      return t;
    });
    rows.forEach(function (r) {
      if (!r) return;
      var own = [].concat(r.symbol || [], r.symbols || [], r.tickers || []).map(canonical);
      var title = T.plain(r.title || r.headline || ""), text = title + "\n" + T.plain(r.excerpt || r.summary || "");
      var shouted = title === title.toUpperCase();            // in a headline all in capitals any word looks like a ticker
      var tagged = tests.filter(function (t) { return own.indexOf(t.symbol) >= 0; });
      var hits = tagged.length ? tagged : tests.filter(function (t) {
        return t.any.some(function (rx) { return rx.test(text); }) || (t.calm && !(shouted && /\s/.test(title)) && t.calm.test(text));
      });
      if (hits.length) matches.set(r, { symbols: hits.map(function (t) { return t.symbol; }), exact: !!tagged.length });
    });
    return matches;
  }
  T.newsForList = function (rows, symbols) {
    var matches = newsMatches(rows, symbols);
    return (rows || []).filter(function (r) { return matches.has(r); });
  };

  /**
   * Relative dates in dashboard defaults, resolved when the card loads (the layout is built once per start, the page
   * may stay open for days): "@days:-90" = 90 days ago, "@bday:-1" = the last business day before today. "Today" is
   * New York's date, not the PC's: every source behind these defaults (Treasury, CFTC, Nasdaq calendars) is U.S.
   */
  function iso(d) { return d.getFullYear() + "-" + ("0" + (d.getMonth() + 1)).slice(-2) + "-" + ("0" + d.getDate()).slice(-2); }
  var NY_DAY = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit" });
  /** A country as a title names it: "United States" for united_states, codes and groups of countries in capitals (US, G20, OECD). */
  T.placeName = function (c) {
    if (c !== "all" && /^([a-z]{2,3}|oecd|g\d+)$/.test(c)) return c.toUpperCase();
    return /^[a-z_]+$/.test(c) ? c.replace(/_/g, " ").replace(/\b(?!and\b|of\b|the\b)[a-z]/g, function (l) { return l.toUpperCase(); }) : c;
  };

  T.marketDate = function (now) {
    var p = {};
    NY_DAY.formatToParts(now ? new Date(now) : new Date()).forEach(function (x) { p[x.type] = x.value; });
    return p.year + "-" + p.month + "-" + p.day;
  };
  T.resolveParam = function (v, now) {
    if (typeof v !== "string" || v.charAt(0) !== "@") return v;
    var m = /^@(days|bday):(-?\d+)$/.exec(v);
    if (!m) return v;
    var d = new Date(T.marketDate(now) + "T00:00:00Z"), n = Number(m[2]);      // calendar arithmetic in UTC: no DST hour can shift the day
    if (m[1] === "days") d.setUTCDate(d.getUTCDate() + n);
    else {
      var step = n < 0 ? -1 : 1, left = Math.abs(n);
      while (left > 0) { d.setUTCDate(d.getUTCDate() + step); if (d.getUTCDay() !== 0 && d.getUTCDay() !== 6) left--; }
    }
    return d.toISOString().slice(0, 10);
  };
  T.isoDate = iso;

  /** Key-looking values out of any text (the backends redact too; this is the last line of defence). */
  var SECRET_RX = /((?:^|[^a-z0-9])["']?(?:[a-z0-9]+[_-])*(?:api[_-]?key|apikey|api[_-]?token|access[_-]?token|auth[_-]?token|app[_-]?token|token|key|secret|client[_-]?secret|password|passwd|pwd)["']?\s*[=:]\s*["']?)(?!REDACTED)[^\s&"',;}\]<>)]{3,}/gi;
  T.redact = function (s) { return String(s == null ? "" : s).replace(SECRET_RX, "$1REDACTED"); };

  function errText(status, body) {
    var d = body;
    try { var j = JSON.parse(body); d = j.error && typeof j.error.message === "string" ? j.error.message : j.detail != null ? j.detail : j; } catch (e) { /* plain text */ }
    if (Array.isArray(d)) d = d.map(function (x) { return (x.loc ? x.loc.slice(1).join(".") + ": " : "") + (x.msg || JSON.stringify(x)); }).join("; ");
    else if (typeof d === "object" && d) d = d.loc && d.msg ? d.loc.slice(1).join(".") + ": " + d.msg : JSON.stringify(d);
    d = T.redact(String(d || "HTTP " + status)).replace(/Unexpected Error -> /g, "").replace(/\s*For further information visit \S+/g, "");
    return d.length > 700 ? d.slice(0, 700) + "…" : d;
  }

  /**
   * One classifier for every card error (also used by later views): what went wrong, in plain words, without URLs,
   * Python or JavaScript text. Returns {kind: "info" (expected / intentional) | "err" (needs attention), text, hint, cls}.
   *   cls: key | paid | input | covered | ratelimit | slow | upstream | backend | bug
   * ctx: {source: "FMP", provider: "fmp", symbol: "SAP.DE", param: name -> label}
   */
  var PAID_ONLY = { intrinio: "Intrinio", benzinga: "Benzinga", polygon: "Polygon", tiingo: "Tiingo", nasdaq: "Nasdaq Data Link", tradingeconomics: "Trading Economics", tradier: "Tradier" };
  var KEY_NAMES = { fred: "FRED", bls: "BLS", eia: "EIA", congress_gov: "Congress.gov", fmp: "FMP", polygon: "Polygon", tiingo: "Tiingo", intrinio: "Intrinio", benzinga: "Benzinga",
    alpha_vantage: "Alpha Vantage", tradier: "Tradier", biztoc: "BizToc", tradingeconomics: "Trading Economics", nasdaq: "Nasdaq Data Link" };
  T.errorRef = function (s) {           // short stable id for "our bug" messages (same text, same id)
    var h = 5381; s = String(s); for (var i = 0; i < s.length; i++) h = ((h << 5) + h + s.charCodeAt(i)) >>> 0;
    return h.toString(36).slice(-6);
  };
  T.classifyError = function (msg, status, ctx) {
    ctx = ctx || {};
    var m = String(msg || ""), src = ctx.source || "The source";
    var keyHit = /Missing credential '([\w]+)'/.exec(m) || (/^(\w+) rejected the request: Missing or invalid credentials/.exec(m) ? [0, RegExp.$1.toLowerCase() + "_api_key"] : null)
      || (/(?:api[_ ]?key|token) (?:is )?(?:required|missing|not set)|No API key/i.test(m) && ctx.provider && (KEY_NAMES[ctx.provider] || PAID_ONLY[ctx.provider]) ? [0, ctx.provider + "_api_key"] : null);
    if (keyHit) {
      var prov = keyHit[1].replace(/_(api_key|token|app_token|api_token)$/, "");
      var nm = KEY_NAMES[prov] || prov.replace(/_/g, " ").toUpperCase();
      var tabNote = ctx.hasFreeOnTab ? " Other cards on this tab work without one." : "";
      if (PAID_ONLY[prov]) return { cls: "key", kind: "info", text: "Needs a paid " + PAID_ONLY[prov] + " subscription.", hint: "This card stays empty unless you have a " + PAID_ONLY[prov] + " key (add it with Setup-Keys.cmd or setup-keys.sh, then restart)." + tabNote };
      // only mention other cards on the tab when another keyless card actually exists on it (review E1)
      return { cls: "key", kind: "info", text: "Needs the free " + nm + " API key.", hint: "Add " + keyHit[1] + " with Setup-Keys.cmd (or setup-keys.sh), then stop and start the terminal." + tabNote };
    }
    if (/\b402\b|Payment Required|Premium Query Parameter|Restricted Endpoint|Special Endpoint|Legacy Endpoint|current subscription|upgrade your plan|not available under your (current )?(plan|subscription)/i.test(m))
      return { cls: "paid", kind: "info", text: "Needs a paid " + src + " plan.", hint: "The free " + src + " plan does not include this data." + (ctx.hasFreeOnTab ? " Other cards on this tab work without a paid plan." : "") };
    if (/\b429\b|Too Many Requests|rate.?limit|exceeded your rate|temporarily blocked/i.test(m)) {
      var secs = /~(\d+)\s*s\b/.exec(m), wait;
      if (secs) { secs = +secs[1]; wait = secs < 90 ? secs + " seconds" : Math.ceil(secs / 60) + " minutes"; }
      else wait = (/OECD/i.test(m + src) ? 10 : 2) + " minutes";
      return { cls: "ratelimit", kind: "info", text: src + " is limiting how often it can be asked right now.", hint: "Try again in about " + wait + " (press ↻)." };
    }
    if (/\b40[13]\b|Unauthorized|Forbidden|Invalid API key|invalid credentials|Access denied/i.test(m))
      return { cls: "denied", kind: "info", text: src + " refused the request (access denied).", hint: ctx.provider && KEY_NAMES[ctx.provider] ? "Check the " + KEY_NAMES[ctx.provider] + " API key in local/api_keys.env (Setup-Keys.cmd), then restart." : "The source blocks this kind of request at the moment. Try again later." };
    var req = /^(?:Error: )?(\w[\w ]*?) is a required field/i.exec(m);
    if (req) return { cls: "input", kind: "info", text: "Enter " + req[1] + " to load this card.", hint: null, param: null };
    if (/Invalid URL\..*HTM or HTML/i.test(m))
      return { cls: "input", kind: "info", text: "Open HTML only reads .htm/.html filings.", hint: "This filing is XML or another format — view it in Filing Viewer or pick a .htm document in Filing Headers.", param: "url" };
    if (/\b[45]\d\d (Client|Server) Error|HTTP Error [45]\d\d|status code [45]\d\d/i.test(m) && !/\b40[13]\b|Unauthorized|Forbidden/i.test(m))
      return { cls: "upstream", kind: "info", text: src + " is not answering properly right now (its server returned an error).", hint: "The problem is at the source, not in your settings. Try again later (press ↻)." };
    var need = /^(\w+): Field required/.exec(m) || /validation errors? for \w+\s+(\w+)\s+Field required/.exec(m) || /"loc":\s*\[[^\]]*"(\w+)"\][^}]*"type":\s*"missing"/.exec(m);
    if (need || /^Please (enter|select|provide)|^Provide |is required\.?$|must be provided|^Set \w/i.test(m)) {
      var label = need ? ((ctx.param && ctx.param(need[1])) || String(need[1]).replace(/_/g, " ")) : null;
      return { cls: "input", kind: "info", text: label ? "Enter " + label + " to load this card." : m.replace(/\s*\(.*$/, "").slice(0, 160), hint: null, param: need ? need[1] : null };
    }
    if (/slow to answer the first request|keeps loading in the background/i.test(m))
      return { cls: "slow", kind: "info", text: src + " is slow to answer the first request for this dataset.", hint: "It keeps loading in the background; press ↻ in a minute." };
    if (/No (options|data|results) (found|returned|available)|Could not find CIK|CIK not found|No .* found for|covers U\.S\.|is not (supported|covered)|Symbol .* was not found|no price history/i.test(m) && !/route|Not Found$/i.test(m))
      return { cls: "covered", kind: "info", text: "Not covered" + (ctx.symbol ? " for " + ctx.symbol : "") + " by " + src + ".", hint: "Try another symbol." };
    // The Yahoo substitute refuses to combine a newer after-hours spot with regular-session options.
    // The time is the stock's quote, not an options close: some equity options trade extended hours. "Options closed" is the older label.
    // The payoff route answers these with 404, the others with 400.
    var session = /^(?:Options closed|Regular spot) (\d\d:\d\d ET) · Spot AH\. Live (strategy prices|payoff marks|Greeks) unavailable\.$/.exec(m);
    if (session && (status === 400 || (status === 404 && session[2] === "payoff marks")))
      return { cls: "message", kind: "info", text: "Live " + session[2] + " are unavailable after hours.",
        hint: "The last regular-session quote was at " + session[1] + ". Refresh during regular trading hours." };
    var noQuote = /Yahoo Finance (has no bid\/ask quotes|returned no option prices recent enough)[^"]*/.exec(m);
    if (noQuote) return { cls: "message", kind: "info", text: noQuote[0], hint: null };
    if (/failed after \d+ attempts|request failed|timed? ?out|Timeout|No answer after \d+ seconds|incomplete response|not answering|not responding|not reachable|did not answer|Connection (aborted|reset|refused)|ConnectionReset|RemoteDisconnected|Server disconnected|\b(502|503|504)\b|Bad Gateway|Service Unavailable|Internal Server Error|HTTPError|HTTP Error \d|Client Error|Error fetching data|Expecting value|framing layer|curl:|SSL|certificate|returned no|returned nothing|could not be read|moved the source|Worksheet named|no item named|not reachable/i.test(m))
      return { cls: "upstream", kind: "info", text: src + " is not answering properly right now.", hint: "The problem is at the source, not in your settings. Try again later (press ↻)." };
    if (ctx.userMessage)            // the terminal's own views explain themselves; only URLs are taken out
      return { cls: "message", kind: "info", text: m.replace(/\s*\(?https?:\/\/[^\s)]+\)?/g, "").slice(0, 300), hint: null };
    var ref = T.errorRef(m);
    return { cls: "bug", kind: "err", text: "This card failed inside the terminal (ref " + ref + ").", hint: "Press ↻ to retry. The details are written to local/logs/ui.log under that reference.", ref: ref, detail: m };
  };

  /**
   * The terminal's own views (/x/*) say what kind of error they hit: {error: {kind, message, retryable, retry_after}}.
   * Cards render from that kind; T.classifyError above stays only for raw /api/v1 backend answers.
   * Text shown never carries a URL, a traceback, "Error:" or a Python exception name (T.cleanMessage).
   */
  var TECH_TEXT = /Traceback|\bError:|https?:\/\/|\b[A-Z][A-Za-z]*(?:Error|Exception|Warning)\b|\bErrno\b|WinError|<urlopen|\bKeyError\b/;
  T.cleanMessage = function (m) {
    var t = String(m || "")
      .replace(/\s*\((?:[^()]*?(?:https?:\/\/|Error|Exception|Errno|urlopen|Traceback)[^()]*)\)/g, "")   // technical tails in parentheses
      .replace(/\s*\(?https?:\/\/[^\s)]+\)?/g, "").replace(/\s+/g, " ").trim();
    return !t || TECH_TEXT.test(t) || t.length > 300 ? null : t;
  };
  T.bankReport = function (id) { return /^ffiec_(ubpr|executive_summary)_/.test(id); };
  function waitText(secs, fallbackMin) {
    if (!(secs > 0)) return fallbackMin + " minutes";
    return secs < 90 ? Math.round(secs) + " seconds" : Math.ceil(secs / 60) + " minutes";
  }
  T.classifyKind = function (kind, msg, ctx, info) {
    ctx = ctx || {}; info = info || {};
    var src = ctx.source || "The source", clean = T.cleanMessage(msg), atSource = "The problem is at the source, not in your settings. Try again later (press ↻).";
    if (kind === "input") return { cls: "input", kind: "info", text: clean || "Choose the missing setting to load this card.", hint: null, param: null };
    if (kind === "not_covered") return { cls: "covered", kind: "info", text: clean || ("Not covered" + (ctx.symbol ? " for " + ctx.symbol : "") + " by " + src + "."), hint: "Try another symbol." };
    if (kind === "demo_unavailable") return { cls: "demo", kind: "info", text: clean || "Not included in this frozen preview.", hint: "Download Libre Terminal locally for live data across all 28 dashboards and any global ticker." };
    if (kind === "rate_limited") return { cls: "ratelimit", kind: "info", text: src + " is limiting how often it can be asked right now.", hint: "Try again in about " + waitText(info.retryAfter, /OECD/i.test(String(msg) + src) ? 10 : 2) + " (press ↻)." };
    if (kind === "timeout") {
      if (/keeps loading in the background/i.test(String(msg))) return { cls: "slow", kind: "info", text: src + " is slow to answer the first request for this dataset.", hint: "It keeps loading in the background; press ↻ in a minute." };
      return { cls: "upstream", kind: "info", text: src + " did not answer in time.", hint: atSource };
    }
    if (kind === "unavailable") {   // the server's own words (data services starting or restarting) when it marks them for the user
      var said = info && info.userMessage === true && clean;
      return { cls: "upstream", kind: "info", text: said || "The terminal is busy or restarting.", hint: said ? null : "Press ↻ in a moment." };
    }
    if (kind === "upstream") {
      var own = ctx.userMessage && clean && !/not reachable|did not answer|answered with|^HTTP \d{3}\b|not answering/i.test(clean);
      return { cls: own ? "message" : "upstream", kind: "info", text: own ? clean : src + " is not answering properly right now.", hint: own ? null : atSource };
    }
    var ref = (/\(ref (\w+)/.exec(String(msg)) || [])[1] || T.errorRef(msg);
    return { cls: "bug", kind: "err", text: "This card failed inside the terminal (ref " + ref + ").", hint: "Press ↻ to retry. The details are written to local/logs/ui.log under that reference.", ref: ref, detail: String(msg) };
  };

  /** What really answered, when the backend had to substitute the source asked (X-Terminal-Source: "Yahoo Finance"). */
  T.substituteSources = function (names, note) {
    return String(names || "").split(",").map(function (n) { return n.trim(); }).filter(Boolean).map(function (n) {
      var key = Object.keys(PROV).filter(function (k) { return PROV[k] === n; })[0];
      return { name: n, detail: note || "", url: PROV_URL[key] || "" };
    });
  };

  /** Footer trust signals: warning styling for failed-fetch fallbacks (`stale`, `fallback`, `truncated`), calm muted styling for background SWR (`cached`). */
  /** The footer's notes, gathered: warnings (stale, substitute, truncated, partial) and plain notes. A single item is
   *  shown as it is; more than one become a single "⚠ 3 notes" / "ⓘ 2 notes" chip whose list opens on click (and shows
   *  on hover), so a card never carries a row of clipped sentences. */
  T.trustItems = function (lj) {
    lj = lj && typeof lj === "object" ? lj : {};
    var items = [];
    function str(x) { return typeof x === "string" && x ? x : ""; }
    if (str(lj.stale)) items.push({ mark: "⚠", text: lj.stale, warn: true });
    if (str(lj.fallback)) items.push({ mark: "↻", text: lj.fallback, warn: true });
    if (str(lj.truncated)) items.push({ mark: "✂", text: lj.truncated, warn: true });
    // the envelope's notes and status (core/contract.py), drawn generically: a view that adds a note needs no change here
    var said = [lj.stale, lj.cached, lj.fallback, lj.truncated, lj.delayed].filter(str);
    var extra = (Array.isArray(lj.notes) ? lj.notes : []).filter(function (n) { return str(n) && said.indexOf(n) < 0; });
    // a partial or substituted answer explains itself in its notes: those are warnings, not calm notes
    var degraded = lj.status === "partial" || lj.status === "fallback";
    extra.forEach(function (n) { items.push({ mark: degraded ? "⚠" : "ⓘ", text: n, warn: degraded }); });
    if ((lj.status === "partial" || lj.status === "fallback") && !extra.length && !str(lj.fallback))
      items.push({ mark: lj.status === "partial" ? "⚠" : "↻", text: lj.status === "partial" ? "partial answer" : "substitute source", warn: true,
                   tip: "Part of this answer is missing or came from a substitute source." });
    return items;
  };
  /**
   * Every card's footer, one rule for all: a single muted line that never carries more than one sentence.
   *   left:  one warning or note shown as it is, or one "⚠ N notes" / "ⓘ N notes" chip; the units / convention (short,
   *          clipped, full on hover); a row count only when the table shows part of its rows; cached / delayed badges
   *   right: the data's as-of date (or the fetch time)
   * Everything else (sources with their series ids, row and column counts, the full convention, every note) is in the
   * details panel: click anywhere on the footer. The card header already names the source, so the footer does not.
   * info: { text, warn, conv, count, details: [lines], latest } from the renderer; env: the answer's envelope.
   */
  T.renderFooter = function (foot, env, info, ctx) {
    env = env && typeof env === "object" ? env : {};
    info = info || {};
    ctx = ctx || {};
    foot.onclick = null; foot.onkeydown = null;
    foot.classList.remove("has-details");
    foot.removeAttribute("tabindex"); foot.removeAttribute("role");
    var items = T.trustItems(env);
    // the renderer's own warnings (a board mostly empty, no upcoming date, the EIA 5,000-row cap), first
    [].concat(info.warn || []).filter(str0).reverse().forEach(function (w) { items.unshift({ mark: "⚠", text: w, warn: true }); });
    var warns = items.filter(function (i) { return i.warn; });
    var conv = str0(info.conv), text = str0(info.text);
    var tipAll = items.map(function (i) { return i.mark + " " + i.text; }).join("\n");
    if (items.length === 1) {
      foot.appendChild(el("span", { class: (warns.length ? "stale-note foot-warn" : "info-note foot-grow"), title: items[0].tip || items[0].text }, items[0].mark + " " + items[0].text));
    } else if (warns.length) {
      // a warning stays readable (stale, partial, capped): the first one in words, the rest counted
      foot.appendChild(el("span", { class: "stale-note foot-warn", title: tipAll }, "⚠ " + warns[0].text));
      foot.appendChild(el("button", { type: "button", tabindex: "-1", class: "notes-chip warn", title: tipAll }, "+" + (items.length - 1)));
    } else if (items.length) {
      foot.appendChild(el("button", { type: "button", tabindex: "-1", class: "notes-chip", title: tipAll }, "ⓘ " + items.length + " notes"));
    }
    if (text) foot.appendChild(el("span", { class: "foot-note foot-grow", title: text }, text));
    if (conv) foot.appendChild(el("span", { class: "conv-note foot-grow", title: conv }, conv));
    if (str0(info.count)) foot.appendChild(el("span", { class: "count-note" }, info.count));
    if (!str0(env.stale) && str0(env.cached)) foot.appendChild(el("span", { class: "cache-note", title: env.cached }, /refreshing/.test(env.cached) ? "cached · refreshing" : "cached"));
    if (str0(env.delayed)) foot.appendChild(el("span", { class: "delay-note", title: env.delayed }, "delayed"));
    var asOf = ctx.asOf;
    if (asOf) {
      var latest = str0(info.latest), fetched = /^updated /.test(asOf.text);
      var tip = ctx.provenance ? T.provenanceLine(ctx.provenance) : (latest && fetched ? asOf.text + " · " : "") + (asOf.title || "");
      foot.appendChild(el("span", { class: "as-of", title: tip }, latest && fetched ? "latest " + latest : asOf.text));
    }
    if (!foot.childNodes.length) return;
    // the whole footer opens (and closes) the details: by mouse, or Tab then Enter / Space
    foot.classList.add("has-details");
    foot.setAttribute("tabindex", "0"); foot.setAttribute("role", "button");
    foot.setAttribute("aria-label", "Details: notes, units, counts and sources");
    var open = false;
    function toggle(anchor) {
      if (open) { T.closePop(); return; }
      open = true;
      T.popover(anchor, T.footerDetails(items, env, info, ctx), { width: 440, onClose: function () { open = false; } });
    }
    foot.onclick = function (ev) {
      if (ev && ev.target && ev.target.closest && ev.target.closest("a")) return;
      if (ev) ev.stopPropagation();
      var hit = ev && ev.target && ev.target !== foot && ev.target.closest ? ev.target.closest(".w-foot > *") : null;
      toggle(hit || foot.firstChild || foot);
    };
    foot.onkeydown = function (ev) { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); toggle(foot.firstChild || foot); } };
  };
  /** The footer's details panel: notes, units, the table's counts, sources (linked) and dates. */
  T.footerDetails = function (items, env, info, ctx) {
    var box = el("div", { class: "notes-pop" });
    function section(name, kids) {
      if (!kids.length) return;
      box.appendChild(el("div", { class: "notes-head" }, name));
      kids.forEach(function (k) { box.appendChild(k); });
    }
    function line(mark, text, cls) { return el("div", { class: "notes-item" + (cls ? " " + cls : "") }, [el("span", { class: "notes-mark" }, mark), el("span", null, text)]); }
    section("Notes", items.map(function (i) { return line(i.mark, i.tip ? i.text + " (" + i.tip + ")" : i.text, i.warn ? "warn" : ""); }));
    section("Units and conventions", str0(info.conv) ? [line("·", info.conv)] : []);
    var data = (info.details || []).filter(str0).map(function (d) { return line("·", d); });
    if (str0(info.text)) data.unshift(line("·", info.text));
    if (str0(env.cached)) data.push(line("·", env.cached));
    if (str0(env.delayed)) data.push(line("·", env.delayed));
    if (ctx.provenance) data.push(line("·", T.provenanceLine(ctx.provenance)));
    else if (ctx.asOf) data.push(line("·", ctx.asOf.text + (ctx.asOf.title ? " · " + ctx.asOf.title : "")));
    section("Data", data);
    var src = (ctx.sources || []).filter(function (s) { return s && s.name; }).map(function (s) {
      var u = s.url && T.safeUrl(s.url);
      var name = u ? el("a", { href: u, target: "_blank", rel: "noopener noreferrer" }, s.name) : el("span", null, s.name);
      return el("div", { class: "notes-item" }, [el("span", { class: "notes-mark" }, "·"), el("span", null, [name, s.detail ? " · " + s.detail : ""])]);
    });
    section("Sources", src);
    return box;
  };
  /** Kept for callers that only draw the envelope's notes (no counts, units or dates). */
  T.renderTrust = function (foot, lj) { T.renderFooter(foot, lj, {}, {}); };
  function str0(x) { return typeof x === "string" && x ? x : ""; }
  /** What a chart's footer says: its warning, and its convention unless the chart already prints it. */
  T.chartFooterInfo = function (d) {
    var hasAnnot = !!(d && d.layout && Array.isArray(d.layout.annotations) && d.layout.annotations.length);
    return { warn: (d && typeof d.warning === "string") ? d.warning : "", conv: (!hasAnnot && d && typeof d.convention === "string") ? d.convention : "" };
  };
  T.chartFooterNote = function (d) {
    var x = T.chartFooterInfo(d);
    return (x.warn ? "⚠ " + x.warn + (x.conv ? " · " : "") : "") + x.conv;
  };


  // At most a few requests at a time per backend: bursts make upstream sources (Yahoo especially) return nothing.
  var slots = {}, MAX_PARALLEL = 5;
  function acquire(host, signal) {
    if (signal && signal.aborted) { var ab = new Error("aborted"); ab.name = "AbortError"; return Promise.reject(ab); }
    var s = slots[host] = slots[host] || { n: 0, q: [] };
    if (s.n < MAX_PARALLEL) { s.n++; return Promise.resolve(); }
    return new Promise(function (res, rej) {
      var entry = { run: function () { if (signal) signal.removeEventListener("abort", onAbort); res(); } };
      function onAbort() {
        var i = s.q.indexOf(entry);
        if (i >= 0) s.q.splice(i, 1);
        var ab2 = new Error("aborted"); ab2.name = "AbortError"; rej(ab2);
      }
      if (signal) signal.addEventListener("abort", onAbort, { once: true });
      s.q.push(entry);
    });
  }
  function release(host) {
    var s = slots[host];
    var next = s.q.shift();
    if (next) next.run(); else s.n--;
  }
  function wait(ms, signal) {
    return new Promise(function (res, rej) {
      if (signal && signal.aborted) { var ab = new Error("aborted"); ab.name = "AbortError"; return rej(ab); }
      var tid = setTimeout(function () {
        if (signal) signal.removeEventListener("abort", onAbort);
        res();
      }, ms);
      function onAbort() {
        clearTimeout(tid);
        var ab2 = new Error("aborted"); ab2.name = "AbortError"; rej(ab2);
      }
      if (signal) signal.addEventListener("abort", onAbort, { once: true });
    });
  }

  // OECD limits requests per hour and its data is monthly or slower: keep its answers in the browser for 12 hours.
  // Per-route timeouts come from the server (/api/config "budgets", core/contract.py ROUTE_BUDGETS): the server's budget for
  // the route plus a margin, so a view always answers (data, partial, or a typed timeout) before the card gives up.
  var REQUEST_TIMEOUT = 45000;                // only until /api/config has answered
  var budgets = null;
  T.setBudgets = function (b) {
    if (!b || typeof b !== "object") return;
    var pats = [];
    (Array.isArray(b.patterns) ? b.patterns : []).forEach(function (p) {
      try { pats.push([new RegExp(p[0]), +p[1]]); } catch (e) { /* a pattern this browser cannot read: skipped */ }
    });
    budgets = { def: +b.default_ms || REQUEST_TIMEOUT, files: +b.files_ms || REQUEST_TIMEOUT, views: b.views || {}, pats: pats };
    T.budgetTable = b;                        // the table as served (read-only use: diagnostics)
  };
  T.requestTimeout = function (url, isFiles) {
    if (!budgets) return REQUEST_TIMEOUT;
    if (isFiles) return budgets.files;
    var u = String(url || ""), m = /\/(?:x|api\/list-view)\/([A-Za-z0-9_]+)/.exec(u);
    if (m && Object.prototype.hasOwnProperty.call(budgets.views, m[1])) return +budgets.views[m[1]];
    for (var i = 0; i < budgets.pats.length; i++) if (budgets.pats[i][0].test(u)) return budgets.pats[i][1];
    return budgets.def;
  };
  var limitedBy = {};                         // cooldowns: OECD per provider; Nasdaq per URL (the backend still serves its cache hits)
  T.clearAllCaches = function () { dataCache.clear(); limitedBy = {}; };
  function rateLimitKey(url) {
    var u = String(url || "");
    if (/[?&]provider=oecd(&|$)|\/oecd\//i.test(u)) return "oecd";
    if (/[?&]provider=nasdaq(&|$)|\/nasdaq\//i.test(u)) return "nasdaq";
    return "";
  }
  function isRateLimited(url) { return !!rateLimitKey(url); }
  function fetchOptions(force, signal, scheduled) {
    // timeout 0: getJSON and postText bound the wait themselves (T.requestTimeout per route)
    return force && !scheduled ? { signal: signal, headers: { "X-Terminal-Refresh": "1" }, timeout: 0 } : { signal: signal, timeout: 0 };
  }
  T._reqSlots = { acquire: acquire, release: release, slots: slots, rateLimitKey: rateLimitKey, isRateLimited: isRateLimited, fetchOptions: fetchOptions, max: MAX_PARALLEL };
  // Server CACHE_POLICY is now the sole authoritative persistent cache; remove any legacy browser Cache API store once on boot.
  try {
    if (typeof caches !== "undefined" && caches && typeof caches.delete === "function") {
      caches.delete("obb-slow-v1").catch(function () {});
    }
  } catch (e) { /* cache storage unavailable */ }

  /** Forget one answer from the short in-memory cache; forced card reloads also send X-Terminal-Refresh: 1 to the backend. */
  function dropCached(url) {
    dataCache.delete(url);
  }
  T.dropCached = dropCached;
  T._dataCache = dataCache;                    // for the offline checks
  /**
   * POST (document viewers ask for files this way) under the same rules as getJSON: a few requests per backend at a
   * time and a 90 s limit. Returns the response text; throws with the readable error otherwise.
   */
  async function postText(url, bodyObj, outerSignal) {
    var host = /^https?:\/\/[^/]+/.exec(url); host = host ? host[0] : "self";
    await acquire(host, outerSignal);
    try {
      var r = await T.request(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(bodyObj),
        signal: outerSignal, timeout: T.requestTimeout(url, true) });
      var txt = await r.text();
      if (!r.ok) throw T.httpError(r.status, txt, errText(r.status, txt));
      return txt;
    } finally {
      release(host);
    }
  }
  T._postText = postText;

  async function getJSON(url, force, outerSignal, scheduled, listBody) {
    var c = !listBody && dataCache.get(url);
    if (!force && c && Date.now() - c.t < TTL) return c.json;
    var rlKey = rateLimitKey(url), slow = !!rlKey;
    var limKey = rlKey === "nasdaq" ? "nasdaq|" + url : rlKey;
    var lim = rlKey && limitedBy[limKey];
    if (lim && Date.now() < lim.until) throw new Error(lim.msg);
    var host = /^https?:\/\/[^/]+/.exec(url); host = host ? host[0] : "self";
    await acquire(host, outerSignal);
    var timeoutMs = T.requestTimeout(url, false);
    var json;
    // Never wait forever: give up after the route's bounded timeout so the card shows a message and a retry instead of a spinner.
    var ctl = new AbortController(), timedOut = false, signal = ctl.signal;
    var timer = setTimeout(function () { timedOut = true; ctl.abort(); }, timeoutMs);
    function relay() { ctl.abort(); }
    if (outerSignal) { if (outerSignal.aborted) ctl.abort(); else outerSignal.addEventListener("abort", relay); }
    var fetchOpts = fetchOptions(force, signal, scheduled);
    if (listBody) {
      fetchOpts.method = "POST";
      fetchOpts.headers = Object.assign({ "Content-Type": "application/json" }, fetchOpts.headers);
      fetchOpts.body = JSON.stringify(listBody);
    }
    function throwHttpErr(resp, bodyTxt) {
      var err = T.httpError(resp.status, bodyTxt, errText(resp.status, bodyTxt));
      var subE = resp.headers && resp.headers.get("X-Terminal-Source");
      if (subE && !err.sources) err.sources = T.substituteSources(subE, resp.headers.get("X-Terminal-Fallback"));
      if (rlKey && (err.errorKind === "rate_limited" || resp.status === 429 || (!err.errorKind && /rate limit|too many requests|temporarily blocked/i.test(err.message)))) {
        var rlSecs = err.retryAfter || +((/~(\d+)\s*s\b/.exec(err.message) || [])[1] || 0);
        limitedBy[limKey] = { until: Date.now() + (rlSecs ? rlSecs * 1000 : (rlKey === "nasdaq" ? 120000 : 600000)), msg: err.message };
      }
      throw err;
    }
    try {
      if (signal && signal.aborted) { var ab = new Error("aborted"); ab.name = "AbortError"; throw ab; }
      var r;
      try { r = await T.request(url, fetchOpts); }
      catch (e) {
        // one automatic retry for a dropped connection, but only while the backend itself still answers (never for OECD)
        if (e && e.name === "AbortError") throw e;
        var base = /^https?:\/\/[^/]+/.exec(url);
        var alive = base ? await T.request(base[0] + "/", { mode: "no-cors", signal: signal, timeout: 5000 }).then(function () { return true; }, function () { return false; }) : true;
        if (!alive) { var down = new Error("BACKEND_DOWN"); down.backendDown = true; throw down; }
        if (slow) throw e;
        await wait(1500, signal);
        r = await T.request(url, fetchOpts);
      }
      if (!r.ok) {
        var etxt = await r.text();
        var isUserMsg = false;
        try { isUserMsg = JSON.parse(etxt).user_message === true; } catch (e0) { /* not JSON */ }
        // Yahoo's client library trips over itself when two requests land at once, or a transient gateway/upstream error occurred: one retry clears it.
        // Rate limits, OECD URLs, and explicit user messages are not retried (that only prolongs them).
        var shouldRetry = !slow && (/database is locked|RemoteDisconnected|Invalid Crumb|ConnectionReset|TimeoutError/i.test(etxt)
          || ((r.status === 502 || r.status === 503 || r.status === 504) && !isUserMsg && !/rate limit|too many requests/i.test(etxt)));
        if (shouldRetry) {
          await wait(1200 + Math.random() * 1200, signal);
          r = await T.request(url, fetchOpts);
          etxt = r.ok ? null : await r.text();
        }
      }
      if (!r.ok) throwHttpErr(r, etxt);
      // Very large answers (some sources return 100+ MB when unfiltered) would stall the browser: ask first.
      var size = Number((r.headers && r.headers.get("content-length")) || 0);
      if (size > 40e6 && !force) { ctl.abort(); var big = new Error("TOO_LARGE"); big.size = size; throw big; }
      var txt = await r.text();
      if (!txt && !slow && /[?&]provider=yfinance(&|$)|\/api\/v1\/yfinance\/|\/x\/chart\b/.test(url)) {     // "no content" from Yahoo: usually throttling, so try once more
        await wait(1200, signal);
        r = await T.request(url, fetchOpts);
        if (!r.ok) throwHttpErr(r, await r.text());
        txt = await r.text();
      }
      if (txt) {
        try {
          json = JSON.parse(txt);
        } catch (parseErr) {
          if (slow) throw new Error("The source returned an incomplete response. Try reloading this card.");
          await wait(800, signal);
          r = await T.request(url, fetchOpts);
          if (!r.ok) throwHttpErr(r, await r.text());
          txt = await r.text();
          if (!txt) {
            if (r.status === 204) json = null;
            else throw new Error("The source returned an incomplete response. Try reloading this card.");
          } else {
            try {
              json = JSON.parse(txt);
            } catch (parseErr2) {
              throw new Error("The source returned an incomplete response. Try reloading this card.");
            }
          }
        }
      } else {
        json = null;
      }
      // a backend answer served from a saved copy because the source failed (HANDOFF P2): kept with the answer in memory
      var staleH = r.headers && r.headers.get("X-Terminal-Stale");
      if (staleH && json && typeof json === "object" && !Array.isArray(json) && json.stale == null) json.stale = staleH;
      var subH = r.headers && r.headers.get("X-Terminal-Source");
      if (subH && json && typeof json === "object") {       // a list answer carries it too
        var subNote = (r.headers && r.headers.get("X-Terminal-Fallback")) || "";
        json.sources = T.substituteSources(subH, subNote);
        json.fallback = subNote.replace(" ET - Spot AH.", " ET · Spot AH.");
      }
      var lateH = r.headers && r.headers.get("X-Terminal-Delayed");
      if (lateH && json && typeof json === "object" && !Array.isArray(json) && json.delayed == null) json.delayed = lateH;
    } catch (e2) {
      if (e2 && (e2.message === "TOO_LARGE" || e2.backendDown)) throw e2;
      if (timedOut) throw new Error("No answer after " + Math.round(timeoutMs / 1000) + " seconds. The source is slow or not responding.");
      throw e2;
    } finally {
      clearTimeout(timer);
      if (outerSignal) outerSignal.removeEventListener("abort", relay);
      release(host);
    }
    if (json && typeof json === "object") receivedAt.set(json, new Date());
    if (!listBody && json != null) dataCache.set(url, { t: Date.now(), json: json });
    if (dataCache.size > 150) dataCache.delete(dataCache.keys().next().value);
    return json;
  }
  T.getJSON = getJSON;

  // ---------- sources: one plain name per provider, and where a card's data comes from ----------
  var PROV = { yfinance: "Yahoo Finance", cboe: "Cboe", tmx: "TMX", nasdaq: "Nasdaq", fred: "FRED", bls: "BLS", eia: "U.S. EIA", sec: "SEC", federal_reserve: "Federal Reserve",
    ecb: "ECB", oecd: "OECD", imf: "IMF", us_treasury: "U.S. Treasury", government_us: "U.S. Government", cftc: "CFTC", finra: "FINRA", deribit: "Deribit", usda: "USDA",
    jodi: "JODI", famafrench: "Fama-French", congress_gov: "Congress.gov", econdb: "EconDB", finviz: "Finviz", multpl: "multpl", wsj: "WSJ", fmp: "FMP", polygon: "Polygon",
    tiingo: "Tiingo", intrinio: "Intrinio", alpha_vantage: "Alpha Vantage", tradier: "Tradier", benzinga: "Benzinga", biztoc: "BizToc", tradingeconomics: "Trading Economics",
    stockgrid: "Stockgrid", seeking_alpha: "Seeking Alpha", ustreasury: "U.S. Treasury", uscongress: "Congress.gov", news: "News feeds" };
  var PROV_URL = { yfinance: "https://finance.yahoo.com/", cboe: "https://www.cboe.com/", tmx: "https://money.tmx.com/", nasdaq: "https://www.nasdaq.com/", fred: "https://fred.stlouisfed.org/",
    bls: "https://www.bls.gov/", eia: "https://www.eia.gov/", sec: "https://www.sec.gov/edgar/search/", federal_reserve: "https://www.federalreserve.gov/", ecb: "https://data.ecb.europa.eu/",
    oecd: "https://data-explorer.oecd.org/", imf: "https://data.imf.org/", us_treasury: "https://fiscaldata.treasury.gov/", ustreasury: "https://fiscaldata.treasury.gov/", cftc: "https://www.cftc.gov/",
    finra: "https://www.finra.org/finra-data", deribit: "https://www.deribit.com/", usda: "https://www.ers.usda.gov/", jodi: "https://www.jodidata.org/", congress_gov: "https://www.congress.gov/",
    uscongress: "https://www.congress.gov/", famafrench: "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html", fmp: "https://site.financialmodelingprep.com/",
    wsj: "https://www.wsj.com/market-data", finviz: "https://finviz.com/", multpl: "https://www.multpl.com/", econdb: "https://www.econdb.com/", government_us: "https://www.usda.gov/" };
  var RAW_NAMES = { yfinance: "Yahoo Finance", "congress gov": "Congress.gov", jodi: "JODI", famafrench: "Fama-French", "us treasury": "U.S. Treasury", "government us": "U.S. Government",
    biztoc: "BizToc", multpl: "multpl", rss: "RSS news feeds", eia: "U.S. EIA" };
  function cleanName(s) {
    s = String(s || "").replace(/\[([^\]]+)\]\([^)]*\)/g, "$1").trim();
    if (/;/.test(s)) s = s.split(";").pop().trim();                 // "UN Global Platform; IMF PortWatch"
    return RAW_NAMES[s.toLowerCase()] || s;
  }
  /** The plain source name of a backend widget: its provider, else its declared source, else its route's namespace. */
  T.providerName = function (def) {
    var p = (def.params || []).filter(function (x) { return x.paramName === "provider"; })[0];
    if (p && p.value && PROV[p.value]) return PROV[p.value];
    var src = (Array.isArray(def.source) ? def.source : def.source ? [def.source] : []).map(cleanName).filter(function (x) { return x && !/^(custom|default|terminal views)$/i.test(x); });
    if (src.length) return src.join(" / ");
    var ns = String(def.endpoint || "").replace(/^\/api\/v1\//, "").replace(/^\/x\//, "").split("/")[0];
    return PROV[ns] || (ns ? ns.charAt(0).toUpperCase() + ns.slice(1) : "");
  };
  T.providerKey = function (def) {
    var p = (def.params || []).filter(function (x) { return x.paramName === "provider"; })[0];
    return p && p.value ? String(p.value) : String(def.endpoint || "").replace(/^\/api\/v1\//, "").split("/")[0];
  };
  /** Source entries of a backend card, from its definition (the terminal's own views send theirs with each answer). */
  T.defSources = function (def, backend) {
    var key = T.providerKey(def), route = String(def.endpoint || "").replace(/^\/api\/v1\//, "");
    // a readable name for "Data used" (the plain card title, else the function's name, else the route in words); the route itself only as a tooltip
    var name = (T.titleOf && T.titleOf(def.widgetId)) || def.name || route.split("/").filter(Boolean).map(function (s) { return s.replace(/_/g, " "); }).join(" › ");
    return [{ name: T.providerName(def), detail: name + (backend && backend.id === "v4" ? " (legacy data service)" : ""), route: route, url: PROV_URL[key] || "" }];
  };
  /** The header label on a narrow card: "Yahoo" for "Yahoo Finance" and the like (the full name is in the tooltip). */
  var SHORT_SRC = { "Yahoo Finance": "Yahoo", "U.S. Treasury": "Treasury", "Federal Reserve": "Fed", "Congress.gov": "Congress", "U.S. EIA": "EIA",
    "Trading Economics": "TE", "U.S. Government": "U.S. Gov", "Fama-French": "Fama-French", "Alpha Vantage": "AlphaV", "Seeking Alpha": "SA" };
  T.shortSource = function (label) {
    return String(label || "").split(" · ").map(function (n) { return SHORT_SRC[n] || n; }).join(" · ");
  };
  /** "FRED · EIA" for a header; more than three names: the first two and "+N". */
  T.sourceLabel = function (list) {
    var names = [];
    (list || []).forEach(function (s) { var n = s && (s.name || s); if (n && names.indexOf(n) < 0) names.push(n); });
    return names.length > 3 ? names.slice(0, 2).join(" · ") + " +" + (names.length - 2) : names.join(" · ");
  };
  /** One line for charts and exports: "Source: FRED (UNRATE, U6RATE) · U.S. EIA (PET.WCESTUS1.W)". */
  T.sourceLine = function (list) {
    var by = {}, order = [];
    (list || []).forEach(function (s) {
      if (!s || !s.name) return;
      if (!by[s.name]) { by[s.name] = []; order.push(s.name); }
      var id = String(s.detail || "").split(/[:,( ]/)[0];
      // a series id, not the provider's own name at the start of a title ("TMX Equity Quote" must not read "TMX (TMX)")
      var own = id.toUpperCase() === String(s.name).toUpperCase() || String(s.name).toUpperCase().split(/[\s.]+/).indexOf(id.toUpperCase()) >= 0;
      if (!own && /^[A-Z0-9][A-Z0-9_.@\-]{2,}$/.test(id) && /\d|[A-Z]{3,}/.test(id) && by[s.name].indexOf(id) < 0) by[s.name].push(id);
      else if (/^calculated/.test(s.detail || "") && by[s.name].indexOf("calculated") < 0) by[s.name].push("calculated");
    });
    if (!order.length) return "";
    return "Source: " + order.map(function (n) { var ids = by[n]; return n + (ids.length && ids.length <= 6 ? " (" + ids.join(", ") + ")" : ids.length ? " (" + ids.length + " series)" : ""); }).join(" · ");
  };
  /** Shared by the date pill, its details and text exports. Only copy declared fields. */
  T.provenance = function (env, fetchedAt, sources, info) {
    env = env || {}; info = info || {};
    var date = T.asOfText(env, ""), list = sources || env.sources || [];
    var notes = T.trustItems(env).map(function (i) { return i.text; });
    var warnings = notes.concat(info.warn || [], env.warning, env.cached, env.delayed).filter(str0);
    var axis = env.layout && env.layout.yaxis;
    var unit = str0(env.unit) || str0(env.units) || (axis && !env.layout.yaxis2 && !env.layout.yaxis3 && str0(axis.ticksuffix)) || "";
    return {
      asOf: /^data as of /.test(date.text) ? date.text.slice(11) : null, fetchedAt: fetchedAt,
      source: T.sourceLine(list) || (list.length ? "Source: " + T.sourceLabel(list) : ""),
      unit: unit.trim(), status: str0(env.status) || (env.stale ? "stale" : env.fallback ? "fallback" : "ok"),
      warnings: Array.from(new Set(warnings)),
      meta: { undated: str0(env.as_of_na), currency: str0(env.currency), convention: str0(env.convention) || str0(info.conv) }
    };
  };
  T.provenanceLine = function (p) {
    return [p.source, p.asOf ? "Data as of " + p.asOf : p.meta.undated, "Fetched " + p.fetchedAt,
      p.unit && "Unit " + p.unit, p.meta.currency, p.meta.convention, "Status " + p.status]
      .concat(p.warnings).filter(Boolean).join(" · ").replace(/[\t\r\n]+/g, " ");
  };
  /** Which market a ticker trades in, for choosing a source that covers it. */
  T.marketOf = function (sym) {
    var s = String(sym || "").toUpperCase().split(",")[0].trim();
    if (!s) return "";
    if (/^(BTC|ETH|SOL|XRP|PAXG|MATIC|BNB|ADA|DOGE)(-?USDT?)?$/.test(s)) return "crypto";
    if (/^[A-Z0-9]{2,10}-(USD|USDT|USDC|EUR|GBP|JPY|CAD|AUD|CHF|BTC|ETH)$/.test(s)) return "crypto";   // Yahoo's coin pairs (LTC-USD, ETH-EUR)
    if (/\.(TO|V|NE|CN)$/.test(s)) return "ca";
    if (/\.(ST|HE|CO|IC)$/.test(s) || /^[A-Z0-9]+ [A-Z]$/.test(s)) return "nordic";
    if (/^\^?[A-Z][A-Z0-9\-]{0,6}(\.[A-C])?$/.test(s)) return "us";
    return "other";
  };
  /** The ticker as a source expects it: TMX wants RY for RY.TO, Nasdaq Nordic VOLV B for VOLV-B.ST, Deribit the coin (BTC for BTC-USD). */
  T.symbolFor = function (sym, kind) {
    var s = String(sym || "").toUpperCase();
    if (kind === "tmx") return s.replace(/\.(TO|V|NE|CN)$/, "");
    if (kind === "nordic") return s.replace(/\.(ST|HE|CO|IC)$/, "").replace(/-/g, " ");
    if (kind === "crypto_base") return s.replace(/-?USDT?$/, "");
    return s;
  };
  T.MARKET_NAMES = { us: "U.S. listings", ca: "Canadian listings (.TO, .V)", crypto: "crypto (BTC, ETH)", nordic: "Nordic listings", other: "other markets" };

  /** U.S.-only sources (SEC filings, FINRA, Cboe, Nasdaq) asked about a ticker listed elsewhere (SAP.DE, 7203.T, SHEL.L). */
  var US_ONLY = /^(SEC|FINRA|Cboe|Nasdaq|Stockgrid|Government US)$/i;
  T.nonUSNote = function (def, sym, text, hasYahooSibling) {
    sym = String(sym || "").toUpperCase().split(",")[0];
    if (!/^[A-Z0-9\-&]+\.[A-Z]{1,4}$/.test(sym) || /^[A-Z]{1,5}\.[A-C]$/.test(sym)) return null;     // BRK.B, BF.B: U.S. share classes
    var rawSrc = (Array.isArray(def.source) ? def.source : [def.source || ""]).filter(function (s) {
      return s && !/^(custom|default|terminal views)$/i.test(s);
    });
    var pn = T.providerName(def);
    var src = rawSrc.length ? rawSrc : (pn ? [pn] : []);
    var ep = String((def && def.endpoint) || ""), isFundEp = /\/(etf\/|etf_|sec\/nport|yfinance\/funds\/)/.test(ep);
    var tail = hasYahooSibling ? "Switch this card to Yahoo Finance with the source selector, or use the company's U.S. listing (ADR) if it has one."
      : isFundEp ? "Yahoo Finance cards on ETF Profile and Mutual Funds cover " + sym + "."
      : "Use the company's U.S. listing (ADR) if it has one; Overview, Financials, Estimates, Price & Peers and Ownership use Yahoo Finance and cover " + sym + ".";
    if (/Premium Query Parameter|Special Endpoint/i.test(text || "")) return "FMP's free plan covers U.S. listings only for this data. " + tail;
    if (/Could not find CIK|CIK not found/i.test(text || "") || (src.length && src.every(function (s) { return US_ONLY.test(s); })))
      return (src.join(", ") || "This source") + " covers U.S.-listed " + (isFundEp ? "funds" : "companies") + " only, and " + sym + " trades outside the U.S. " + tail;
    return null;
  };

  // Query for a picker's options endpoint: "$name" takes the card's current value. A fixed provider follows the
  // card's own provider, so a card whose provider the build corrected (USDA Weather & Crop Bulletin: widget says
  // government_us, the backend accepts only usda) does not list its files from the provider it no longer uses.
  T.optionsQuery = function (optionsParams, cur) {
    var q = {};
    Object.keys(optionsParams || {}).forEach(function (k) {
      var v = optionsParams[k];
      q[k] = typeof v === "string" && v.charAt(0) === "$" ? cur[v.slice(1)] : (k === "provider" && cur.provider ? cur.provider : v);
    });
    return q;
  };

  T.frameUnsupported = function (def, params) {
    var ep = String((def && def.endpoint) || ""), sym = String((params && params.symbol) || "").trim();
    if (/tv_widget/.test(ep) && /^(FRED|YIELD):/i.test(sym)) {
      return { text: "TradingView charts market tickers only (not " + (/^F/i.test(sym) ? "FRED series" : "government yields") + ").", hint: "Use the Compare chart card on this dashboard to plot " + sym.toUpperCase() + "." };
    }
    return null;
  };

  var YIELD_CHART = { compare: "", view: "price", studies: "candles,ma50,ma200" };
  /** "US10Y, ^GSPC" -> "YIELD:US10Y,^GSPC": a yield typed without its prefix in a chart box. */
  function withYields(v) {
    if (Array.isArray(v)) return v.map(withYields);
    if (typeof v !== "string") return v;
    return v.split(",").map(function (s) { var y = T.sec.yieldOf(s); return y ? y.symbol : s; }).join(",");
  }

  T.SLOW_RETRY_DELAYS = [15, 20, 25, 30];
  T.slowRetryMessage = function (delayS) {
    return "Building in the background — checking again automatically in " + delayS + " s (or press ↻ now).";
  };

  // A chart template describes the analysis only. Never copy request parameters or a response into it.
  var FUNDAMENTAL = "x_fundamental_chart", SCATTER = "x_market_scatter";
  var CHART_METRICS = ["revenue", "operating_income", "net_income", "op_margin", "net_margin", "revenue_yoy", "revenue_qoq"];
  var CHART_FIELDS = {
    x_fundamental_chart: { period: ["annual", "quarter"], metrics: CHART_METRICS, limit: null,
      include_ltm: ["yes", "no"], source: ["auto", "sec", "yfinance"] },
    x_market_scatter: { universe: ["megacaps", "semis", "software", "healthcare"], x: ["m1", "m3", "ytd", "y1"],
      y: ["pe", "fwd_pe", "ev_ebitda", "rev_growth", "op_margin", "net_margin", "roe"] }
  };
  var MAX_TEMPLATES = 8;
  function chartSettings(wid, src) {
    var out = {};
    if (!src || typeof src !== "object" || Array.isArray(src)) return out;
    Object.keys(CHART_FIELDS[wid] || {}).forEach(function (key) {
      var v = src[key];
      if (key === "metrics") {
        if (typeof v === "string") v = v.split(",").map(function (s) { return s.trim(); });
        if (Array.isArray(v) && v.length >= 2 && v.length <= 4 && new Set(v).size === v.length &&
            v.every(function (m) { return CHART_METRICS.indexOf(m) >= 0; })) out.metrics = v.slice();
      } else if (key === "limit") {
        if (typeof v === "string" && /^\d+$/.test(v)) v = Number(v);
        if (Number.isInteger(v) && v >= 2 && v <= 20) out.limit = v;
      } else if (CHART_FIELDS[wid][key].indexOf(v) >= 0) out[key] = v;
    });
    return out;
  }
  function templateName(name, templates) {
    name = typeof name === "string" ? name.trim() : "";
    if (!name || name.length > 40 || templates.some(function (t) { return t.name.toLowerCase() === name.toLowerCase(); })) return "";
    return name;
  }
  T.futureChartPref = function (v) { return v && typeof v.v === "number" && v.v > 1; };
  T.researchChartPref = function (wid, raw) {
    var out = { v: 1, active: {}, templates: [] };
    if ((wid !== FUNDAMENTAL && wid !== SCATTER) || !raw || typeof raw !== "object" || Array.isArray(raw) ||
        (raw.v !== undefined && raw.v !== 0 && raw.v !== 1)) return out;
    out.active = chartSettings(wid, raw.v === 1 || raw.active !== undefined ? raw.active : raw);
    if (Array.isArray(raw.templates)) raw.templates.some(function (t) {
      var name = templateName(t && t.name, out.templates), settings = chartSettings(wid, t && t.settings);
      if (name && Object.keys(settings).length) out.templates.push({ name: name, settings: settings });
      return out.templates.length === MAX_TEMPLATES;
    });
    return out;
  };

  T.widget = function (ctx) {
    var item = ctx.item, def = ctx.def, base = ctx.backend.url;
    item.params = item.params || {};
    var node = el("div", { class: "w" });
    if (item.uid) node.dataset.uid = String(item.uid);
    var title = el("span", { class: "w-title", title: def.description || def.name }, def.name);
    function paintTitle() {
      var t = item.title || (ctx.conceptTitle && ctx.conceptTitle(item)) || (T.titleOf && T.titleOf(def.widgetId)) || def.name;
      if (def.symbolList === "watchlist" && !item.title) t = "Watchlist: " + T.lists.current(item).name;
      if (!item.title && def.titleParam) {
        var tp = def.params.filter(function (p) { return p.paramName === def.titleParam; })[0];
        var cur = eff()[def.titleParam];
        var custom = item.params && item.params.symbols;
        var opt = tp && (tp.options || []).filter(function (o) { return String(o.value) === String(cur); })[0];
        t = (def.titlePrefix || "") + (custom && !def.titleParam2 ? String(custom) : opt ? opt.label.replace(/^[^·]+ · /, "") : def.name);
        if (def.titleParam2) {                       // e.g. "Capital expenditure: AI hyperscalers"
          var p2 = def.params.filter(function (p) { return p.paramName === def.titleParam2; })[0];
          var v2 = eff()[def.titleParam2];
          var o2 = p2 && (p2.options || []).filter(function (o) { return String(o.value) === String(v2); })[0];
          t += ": " + (custom ? String(custom) : o2 ? o2.label : v2 || "");
        }
      }
      if (def.titlePeriod) {                         // rankings and returns always say over what period
        var per = eff()[def.titlePeriod], pp = def.params.filter(function (p) { return p.paramName === def.titlePeriod; })[0];
        var po = pp && (pp.options || []).filter(function (o) { return String(o.value) === String(per); })[0];
        if (per) t += " · " + (po ? po.label : per);
      }
      if (item.title && item.titleParam) {           // built title + what the card shows now ("Futures price history (CL)")
        var tpv = eff()[item.titleParam.param];
        if (tpv != null && tpv !== "") t += " (" + ((item.titleParam.labels || {})[String(tpv).toUpperCase()] || String(tpv)) + ")";
      }
      var identity = def.params.find(function (p) {
        var n = p.paramName;
        return T.selection.entity(n) && (own(live, n) || ctx.groupOf(item, n)) &&
          n !== def.titleParam && !(item.titleParam && item.titleParam.param === n);
      });
      if (identity && !newsListOn()) {                 // a list's news is not about the dashboard's symbol
        var value = eff()[identity.paramName];
        if (!empty(value) && identity.paramName === "country") {                 // "United States", not the code the sources take
          value = String(value).split(",").map(function (c) {
            var o = (identity.options || []).filter(function (x) { return String(x.value) === c; })[0];
            return o && o.label && o.label !== c ? o.label : T.placeName(c);
          }).join(", ");
        }
        if (!empty(value) && t.indexOf(String(value)) < 0) t += " · " + value;
      }
      if (live.symbol && /^economy_(fred_series_fred|survey_bls_series_bls)_obb$/.test(def.widgetId))
        t = (/bls/.test(def.widgetId) ? "BLS" : "FRED") + " · " + live.symbol;
      if (T.bankReport(def.widgetId) && live.rssd_id) t += " · FDIC-insured bank RSSD " + live.rssd_id;
      title.textContent = t;
    }
    // Where the data comes from: the answer's own "sources" (terminal views), else the widget definition. Before the first
    // answer a terminal view shows the hint the dashboard stored for it (item.src), never a list of every possible source.
    var answerSources = null;
    function sources() {
      if (answerSources && answerSources.length) return answerSources;
      if (ctx.backend.id !== "x") return T.defSources(def, ctx.backend);
      if (item.src && item.src.length) return item.src.map(function (n) { return { name: n, detail: "", url: "" }; });
      return def.dynamicSource ? [] : (Array.isArray(def.source) ? def.source : [def.source]).filter(Boolean).map(function (n) { return { name: n, detail: "", url: "" }; });
    }
    var sub = el("button", { class: "w-sub w-src", type: "button" });
    function paintSource() {
      var alts = ctx.alternatives ? ctx.alternatives(item, def, eff()) : [];
      var lab = T.sourceLabel(sources());
      sub.textContent = "";
      sub.appendChild(el("span", { class: "k" }, "Source: "));
      sub.appendChild(document.createTextNode((narrowNow ? T.shortSource(lab) : lab) || "…"));
      if (alts.length > 1) sub.appendChild(el("span", { class: "dd" }, " ▾"));
      sub.classList.toggle("has-alt", alts.length > 1);
      sub.title = alts.length > 1 ? "Data source: " + (lab || "loading") + ". Click to switch source (" + alts.length + " available) or see the series used." : "Data source: " + (lab || "loading") + ". Click for details and links.";
    }
    function openSources() {
      var alts = ctx.alternatives ? ctx.alternatives(item, def, eff()) : [];
      var box = el("div", { class: "src-pop" });
      if (alts.length > 1) {
        box.appendChild(el("div", { class: "src-h" }, "Source for this card"));
        alts.forEach(function (a) {
          var row = el("div", { class: "opt" + (a.current ? " sel" : "") + (a.dim ? " dim" : ""), title: a.note || a.label }, [el("span", { class: "ck" }, a.current ? "✓" : ""), el("span", { class: "nm" }, a.label), a.note ? el("span", { class: "nt" }, a.note) : null]);
          row.addEventListener("mousedown", function (e) {
            e.preventDefault(); T.closePop();
            if (a.current) return;
            if (research && a.value.indexOf("param:") === 0) changeChart("source", a.value.slice(6));
            else ctx.pickSource(item, a);
          });
          box.appendChild(row);
        });
      }
      var list = sources();
      box.appendChild(el("div", { class: "src-h" }, list.length ? "Data used" : "Data used: shown once the card has loaded"));
      list.forEach(function (s) {
        var u = s.url && T.safeUrl(s.url);
        box.appendChild(el("div", { class: "src-e", title: s.route ? "Data function: " + s.route : "" }, [el("b", null, s.name), s.detail ? el("span", null, " " + s.detail) : null, u ? el("a", { href: u, target: "_blank", rel: "noopener noreferrer" }, " open ↗") : null]));
      });
      T.popover(sub, box, { width: 420 });
    }
    sub.addEventListener("mousedown", function (e) { e.stopPropagation(); });      // not a drag of the card
    sub.addEventListener("click", function (e) { e.stopPropagation(); openSources(); });
    var tools = el("div", { class: "w-tools" });
    var head = el("div", { class: "w-head" }, [title, sub, tools]);
    function toggleMax() { node.classList.toggle("max"); ctx.relayout(); }
    head.addEventListener("dblclick", function (e) {
      if (e.target && e.target.closest && e.target.closest("button,input,select,a,.dd,.w-sub")) return;
      toggleMax();
    });
    var strip = el("div", { class: "w-strip" });
    var pbar = el("div", { class: "w-params" });
    var body = el("div", { class: "w-body" });
    var foot = el("div", { class: "w-foot" });
    var rz = el("div", { class: "w-resize", title: "Resize" });
    var newsBar = def.type === "newsfeed" ? el("div", { class: "news-wl" }) : null;      // beside the body, so an empty or failed answer keeps it
    node.appendChild(head); node.appendChild(strip); node.appendChild(pbar); if (newsBar) node.appendChild(newsBar); node.appendChild(body); node.appendChild(foot); node.appendChild(rz);

    var abort = null, visible = false, pending = true, alive = true, failed = false, lastJson = null, lastEnvelope = null, tv = null, reader = null, reading = {}, gridMemo = {}, plotNode = null, blobUrls = [], timer = null, frameTimer = null, frameHardTimer = null, chartMsgHandler = null, loadTimer = null, slowTimer = null, slowRetries = 0, showAllParams = false, seq = 0, filterVal = "", wlFilter = false;
    var fileParam = def.params.filter(function (p) { return (p.roles || []).indexOf("fileSelector") >= 0; })[0] || null;
    var lastFileSig = null;          // the other parameters the current document pick was made for
    var isFrame = def.type === "iframe" || def.type === "html";
    var isFiles = def.type === "multi_file_viewer" || def.type === "pdf";

    // ---------- params ----------
    /**
     * Data sources spell countries differently (OECD: korea, turkiye, euro_area_20_countries; others: south_korea, turkey,
     * euro_area). A dashboard country picker uses one spelling: translate it to the one this widget's options list uses.
     */
    var COUNTRY_ALIASES = { south_korea: ["korea"], korea: ["south_korea"], turkey: ["turkiye"], turkiye: ["turkey"], czech_republic: ["czechia"], czechia: ["czech_republic"],
      slovakia: ["slovak_republic"], euro_area: ["euro_area_20_countries", "euro_area_19_countries", "euro_area20", "ea20"], united_states: ["united_states_of_america"] };
    function countryFor(p, value) {
      var opts = (p.options || []).map(function (o) { return String(o.value); });
      if (!opts.length) return value;
      function one(c) {
        c = String(c);
        if (opts.indexOf(c) >= 0) return c;
        var alt = (COUNTRY_ALIASES[c] || []).filter(function (a) { return opts.indexOf(a) >= 0; })[0];
        return alt || c;
      }
      var list = Array.isArray(value) ? value : String(value).split(",");
      var mapped = list.map(one);
      return Array.isArray(value) ? mapped : mapped.join(",");
    }
    // Values set by clicking a row elsewhere on the tab (a filing, a bond): they drive this card for now, but are not
    // saved into the layout (viewing must not pin an NVIDIA filing on the Filings tab forever). Cleared when the
    // dashboard's ticker changes.
    var live = Object.assign({}, ctx.initialLive);
    var research = def.widgetId === FUNDAMENTAL || def.widgetId === SCATTER, scatterList = false;
    var chartPref = research && T.researchChartPref(def.widgetId, item.researchChart);
    var stagedMetrics = null;
    function own(o, k) { return Object.prototype.hasOwnProperty.call(o, k); }
    function pdef(name) { return def.params.filter(function (x) { return x.paramName === name; })[0]; }
    function cur(name, depth) {                    // the value a parameter has now: a row click, the saved pick, a group
      var p = pdef(name), g = ctx.groupOf(item, name);
      if (g && (g.resetWith || g.syncFrom || anchors(name).length || !empty(g.value))) return p && name === "country" && !empty(g.value) ? countryFor(p, g.value) : g.value;
      if (own(live, name)) return live[name];
      if (own(item.params, name) && !masked(name, depth)) return item.params[name];
      if (masked(name, depth)) return p && p.value != null ? p.value : null;
      return p ? p.value : undefined;
    }
    function same(a, b) {
      a = T.resolveParam(a); b = T.resolveParam(b);
      return (a == null ? "" : String(a).trim().toUpperCase()) === (b == null ? "" : String(b).trim().toUpperCase());
    }
    // A saved pick that belongs to another parameter's value (a strike or a target price to its symbol, an expiration to
    // the symbol it was listed for) applies only while that parameter still shows its saved value. Another dashboard
    // ticker or a row click hides it for this view; the layout keeps it, so viewing never edits a tab (P3-06).
    var loaded = {};                               // anchor values when the card was built: what an unanchored saved pick belongs to
    function moved(name, depth) {
      var now = cur(name, depth);
      if (own(item.params, name)) return !same(now, item.params[name]);
      // A legacy scenario with no saved CUSIP cannot be attributed to a bond.
      if (name === "cusip" && ctx.groupOf(item, name)) return true;
      if (!own(loaded, name)) loaded[name] = now;
      return !same(now, loaded[name]);
    }
    function anchors(name) {
      var p = pdef(name);
      return T.selection.anchors(name, p && p.optionsParams, function (n) {
        return pdef(n) || own(item.params, n) || ctx.groupOf(item, n);
      });
    }
    function masked(name, depth) {
      depth = (depth || 0) + 1;
      if (depth > 4) return false;
      return anchors(name).some(function (a) { return moved(a, depth); });
    }
    function eff() {
      var out = {};
      def.params.forEach(function (p) { out[p.paramName] = T.resolveParam(cur(p.paramName)); });
      // Some widget definitions omit a parameter the endpoint still needs (e.g. the ticker):
      // pass through values the dashboard pinned on the item, and the values of groups it follows.
      Object.keys(item.params).forEach(function (k) { if (!(k in out) && !empty(item.params[k]) && !masked(k)) out[k] = T.resolveParam(item.params[k]); });
      Object.keys(live).forEach(function (k) { if (!(k in out) && !empty(live[k])) out[k] = live[k]; });
      (ctx.groupsOf ? ctx.groupsOf(item) : []).forEach(function (g) { if (!(g.paramName in out) && !empty(g.value)) out[g.paramName] = g.value; });
      var ov = ctx.overrides ? ctx.overrides(item) : {};                 // chart strip and source picks (remembered per card)
      Object.keys(ov).forEach(function (k) {
        if (empty(ov[k]) || k.charAt(0) === "_" || masked(k)) return;   // "_name": a view choice drawn in the page, never sent
        // a remembered pick from another source of this card ("quarter" vs "quarterly"): use this source's spelling
        var pd = def.params.filter(function (x) { return x.paramName === k; })[0], opts = pd && Array.isArray(pd.options) && pd.options.length ? pd.options.map(function (o) { return o && typeof o === "object" ? String(o.value) : String(o); }) : null;
        var v = String(ov[k]);
        if (opts && opts.indexOf(v) < 0) {
          var vl = v.toLowerCase();
          var near = opts.filter(function (o) {
            var ol = o && o.toLowerCase();
            return ol && (ol.indexOf(vl) === 0 || vl.indexOf(ol) === 0 || (k === "period" && ((vl === "fy" && ol === "annual") || (vl === "annual" && ol === "fy"))));
          })[0];
          if (near != null) { out[k] = near; return; }
          if (k === "period") return;
        }
        out[k] = ov[k];
      });
      if (onYield(out.symbol)) Object.assign(out, YIELD_CHART, yieldPicks(out.symbol));
      if (research) {
        Object.assign(out, chartSettings(def.widgetId, chartPref.active));
        if (def.widgetId === SCATTER && own(live, "symbols")) out.symbols = live.symbols;
      }
      var m = ctx.member ? ctx.member(item) : null;                      // TMX wants RY for RY.TO, Deribit BTC for BTC-USD
      if (m && m.sym && typeof out.symbol === "string") out.symbol = T.symbolFor(out.symbol, m.sym);
      if (def.symbolList === "watchlist") { delete out.list; delete out.symbols; }
      if (T.bankReport(def.widgetId) && live.rssd_id) delete out.symbol;
      if (def.symbolList === "peers") delete out.peers;
      if (def.reader === "transcript") out.report = T.transcriptReport(item.call, out);
      return out;
    }
    // The Compare chart on a yield picked for the dashboard: the overlays, view and studies set up for shares do not
    // apply. What the user picks on that yield is remembered for it alone (view preference "_yield"), never in the layout.
    function onYield(symbol) { return def.widgetId === "x_chart" && /^YIELD:/i.test(String(symbol || "")) && !!ctx.groupOf(item, "symbol"); }
    function yieldPicks(symbol) {
      var saved = (ctx.overrides ? ctx.overrides(item) : {})._yield, out = {};
      if (saved && typeof saved === "object" && saved.symbol === symbol) Object.keys(YIELD_CHART).forEach(function (k) { if (own(saved, k)) out[k] = saved[k]; });
      return out;
    }
    /** Keep a pick made while the card shows a yield; false when it shows anything else. */
    function pickOnYield(name, value) {
      var symbol = cur("symbol");
      if (!own(YIELD_CHART, name) || !onYield(symbol) || !ctx.setView) return false;
      var picks = yieldPicks(symbol);
      picks[name] = Array.isArray(value) ? value.join(",") : value == null ? "" : value;
      invalidate();
      ctx.setView(item, "_yield", Object.assign(picks, { symbol: symbol }));
      return true;
    }
    function stripParams() { return (def.strip || []).map(function (s) { return s.param; }); }
    function clearDepParams(paramName, mode) {
      var cleared = false;
      if (!paramName) return false;
      var pending = [paramName], seen = {};
      while (pending.length) {
        var curParam = pending.shift();
        if (seen[curParam]) continue;
        seen[curParam] = 1;
        def.params.forEach(function (d) {
          if (anchors(d.paramName).indexOf(curParam) >= 0) {
            if (Object.prototype.hasOwnProperty.call(item.params, d.paramName) && item.params[d.paramName] != null) cleared = true;
            if (Object.prototype.hasOwnProperty.call(live, d.paramName)) cleared = true;
            if (mode === "null") item.params[d.paramName] = null;
            else if (mode === "delete") delete item.params[d.paramName];
            delete live[d.paramName];
            pending.push(d.paramName);
          }
        });
      }
      return cleared;
    }
    function commitChart(next, reload, explicit) {
      if (!alive) return;
      chartPref = T.researchChartPref(def.widgetId, next);
      if (T.futureChartPref(item.researchChart) && !explicit) {
        T.toast("Newer chart preferences found. Changes are temporary until you save a template or reset.");
      } else if (ctx.setPref) ctx.setPref(item, "researchChart", next === null ? null : chartPref);
      if (reload) {
        slowRetries = 0;
        drawParams(); paintSource(); refresh(false);
      }
    }
    function changeChart(key, value) {
      var settings = chartSettings(def.widgetId, eff());
      settings[key] = value;
      settings = chartSettings(def.widgetId, settings);
      if (!own(settings, key)) {
        if (key === "limit") T.toast("Enter a whole number from 2 to 20.", true);
        drawParams();
        return;
      }
      if (def.widgetId === SCATTER && key === "universe") { scatterList = false; delete live.symbols; }
      commitChart({ v: 1, active: settings, templates: chartPref.templates }, true);
    }
    function openTemplates(anchor) {
      var list = el("div", { class: "pop-list" });
      function action(label, fn, title) {
        return el("button", { class: "opt", type: "button", title: title || label, onclick: function () {
          T.closePop(); fn();
        } }, label);
      }
      function storeTemplates(templates) {
        commitChart({ v: 1, active: chartSettings(def.widgetId, eff()), templates: templates }, false, true);
      }
      chartPref.templates.forEach(function (tpl, i) {
        var apply = action(tpl.name, function () {
          stagedMetrics = null;
          commitChart({ v: 1, active: tpl.settings, templates: chartPref.templates }, true);
        }, "Apply " + tpl.name);
        var replace = action("Replace", function () {
          T.confirm('Replace "' + tpl.name + '" with the current chart settings?', "Replace").then(function (ok) {
            if (!ok || !alive) return;
            var templates = chartPref.templates.slice();
            templates[i] = { name: tpl.name, settings: chartSettings(def.widgetId, eff()) };
            storeTemplates(templates);
          });
        });
        var remove = action("Delete", function () {
          T.confirm('Delete "' + tpl.name + '"?').then(function (ok) {
            if (ok && alive) storeTemplates(chartPref.templates.filter(function (_, j) { return i !== j; }));
          });
        });
        list.appendChild(el("div", { class: "template-row" }, [apply, replace, remove]));
      });
      list.appendChild(action("Save current…", function () {
        if (chartPref.templates.length >= MAX_TEMPLATES) return T.toast("Up to 8 templates per card. Replace or delete one first.", true);
        var prompt = T.futureChartPref(item.researchChart) ? "Saving will replace newer chart preferences. Name this template (1–40 characters)" :
          "Name this chart template (1–40 characters)";
        T.ask(prompt, "", "Save").then(function (value) {
          if (!alive || value == null) return;
          var name = templateName(value, chartPref.templates);
          if (!name) return T.toast("Choose a unique template name of 1–40 characters.", true);
          storeTemplates(chartPref.templates.concat([{ name: name, settings: chartSettings(def.widgetId, eff()) }]));
        });
      }));
      list.appendChild(action("Reset defaults", function () {
        function reset() { stagedMetrics = null; scatterList = false; if (def.widgetId === SCATTER) delete live.symbols; commitChart(null, true, true); }
        if (!chartPref.templates.length && !T.futureChartPref(item.researchChart)) return reset();
        T.confirm("Reset chart settings and remove all templates on this card?", "Reset").then(function (ok) { if (ok) reset(); });
      }));
      T.popover(anchor, el("div", { class: "menu chart-templates" }, list), { width: 360 });
    }
    function setParam(p, v) {
      if (typeof v === "string") v = v.trim();
      if (research && own(CHART_FIELDS[def.widgetId], p.paramName)) return changeChart(p.paramName, v);
      if (def.widgetId === SCATTER && p.paramName === "symbols") {
        scatterList = false;
        live.symbols = v || "";
        slowRetries = 0;
        refresh(false);
        return;
      }
      if (p.paramName === "symbol" && typeof v === "string" && p.type !== "endpoint") v = v.toUpperCase();
      if (def.widgetId === "x_chart" && /^(symbol|compare)$/.test(p.paramName)) v = withYields(v);
      if (pickOnYield(p.paramName, v)) return;
      var g = ctx.groupOf(item, p.paramName);
      // a group pick is a preference: saved picks that depended on it are hidden for this view (masked), never deleted
      if (g) { ctx.setGroup(g, v); return; }
      // dependants (options driven by this param) are no longer valid: an edit of this card, so they are cleared in it
      if (!same(cur(p.paramName), v)) clearDepParams(p.paramName, "null");
      // a pick that belongs to another value (a strike to its symbol) is saved with the value it belongs to
      var bound = {};
      anchors(p.paramName).forEach(function (a) {
        if (!pdef(a)) return;
        if (ctx.groupOf(item, a) || own(live, a)) bound[a] = cur(a);
      });
      Object.keys(bound).forEach(function (a) { if (moved(a)) clearDepParams(a, "null"); });
      Object.assign(item.params, bound);
      // the settings panel wins over the strip (and over a statement's Annual / Quarterly switch)
      if (ctx.setView && (stripParams().indexOf(p.paramName) >= 0 || (p.paramName === "period" && T.statementKind && T.statementKind(def)))) ctx.setView(item, p.paramName, null);
      delete live[p.paramName];
      item.params[p.paramName] = v;
      if (p.paramName === "currency" && /^x_policy_path(_table)?$/.test(def.widgetId) && T.S.cur && T.S.cur.id === "d:rates") {
        var first = Array.isArray(v) ? v[0] : String(v || "").split(",")[0];
        T.S.cards.forEach(function (c) {
          if (first && c.item !== item && c.def && /^x_policy_path(_table)?$/.test(c.def.widgetId)) c.setParamValue("currency", first);
        });
      }
      invalidate();
      ctx.onChange();
      drawParams();
      paintTitle();
      refresh(false);
    }
    function pickList(id) { T.lists.select(item, id); newsListId = null; listsChanged(); }
    function listsChanged() {
      if (newsBar) newsChanged(false);
      if (tv && wlFilter && tv.hasSymbolCol()) tv.setWatchlistFilter(watchlistSymbols());
      if (def.symbolList || scatterList) { invalidate(); drawParams(); paintTitle(); refresh(false); }
      drawTools();
    }
    function optionsFetcher(p) {
      return function () {
        var q = T.optionsQuery(p.optionsParams, eff());
        var url = (/^https?:/.test(p.optionsEndpoint) ? "" : base) + p.optionsEndpoint + qs(q);
        if (!optCache.has(url)) {
          optCache.set(url, getJSON(url, false).then(function (j) { return Array.isArray(j) ? j : (j && j.results) || []; }).catch(function (e) {
            optCache.delete(url); throw e;
          }));
        }
        return optCache.get(url);
      };
    }
    function control(p, v) {
      var label = p.label || pretty(p.paramName);
      var wrap = el("div", { class: "p" + (p.optional === false ? " req" : ""), "data-param": p.paramName, title: p.description || label });
      var lab = el("label", null, label);
      var c;
      if (p.type === "tabs" && p.options) {
        c = el("div", { class: "ptabs" });
        p.options.forEach(function (o) {
          c.appendChild(el("button", { type: "button", class: String(o.value) === String(v) ? "on" : "", onclick: function () { setParam(p, o.value); } }, o.label));
        });
        wrap.appendChild(c);
        return wrap;
      }
      if (p.type === "boolean") {
        c = el("input", { type: "checkbox", onchange: function () { setParam(p, c.checked); } });
        c.checked = v === true || v === "true";
        wrap.appendChild(c); wrap.appendChild(lab);
        return wrap;
      }
      wrap.appendChild(lab);
      if (def.widgetId === FUNDAMENTAL && p.paramName === "metrics") {
        var apply = el("button", { class: "icon-btn metric-apply", type: "button", onclick: function () {
          if (!stagedMetrics || apply.disabled) return;
          T.closePop();
          var next = stagedMetrics;
          stagedMetrics = null;
          changeChart("metrics", next);
        } }, "Apply");
        var feedback = el("span", { class: "metric-feedback", role: "status" });
        function stage(metrics) {
          stagedMetrics = metrics;
          var invalid = metrics && !chartSettings(FUNDAMENTAL, { metrics: metrics }).metrics;
          apply.disabled = !metrics || !!invalid;
          feedback.textContent = invalid ? "Select 2–4 metrics (" + metrics.length + " selected)" : "";
        }
        c = T.dropdown({ value: stagedMetrics || v, options: p.options, multi: true, onChange: stage });
        stage(stagedMetrics);
        wrap.classList.add("chart-metrics");
        wrap.appendChild(c); wrap.appendChild(apply); wrap.appendChild(feedback);
        return wrap;
      } else if (def.symbolList === "watchlist" && p.paramName === "list") {
        var pin = T.lists.pin(item), follow = "Active · " + T.research.active().name;
        c = T.dropdown({ value: pin ? pin.id : "", placeholder: follow, options: [{ label: follow, value: "" }].concat(T.lists.options()),
          width: 280, onChange: pickList });
      } else if (p.options && p.options.length) {
        c = T.dropdown({ value: v, options: p.options, multi: p.multiSelect === true, placeholder: p.optional === false ? "select…" : "any", width: (p.style && p.style.popupWidth) || 300, onChange: function (nv) { setParam(p, nv); } });
      } else if (p.type === "endpoint" && p.optionsEndpoint) {
        c = T.dropdown({ value: v, options: optionsFetcher(p), multi: p.multiSelect === true, allowFree: true, placeholder: p.optional === false ? "select…" : "any", width: (p.style && p.style.popupWidth) || 340, onChange: function (nv) { setParam(p, nv); } });
      } else if (p.type === "date") {
        c = el("input", { type: "date", value: v ? String(v).slice(0, 10) : "", onchange: function () { setParam(p, c.value || null); } });
      } else if (p.type === "number") {
        c = el("input", { type: "number", value: v == null ? "" : v, step: "any", onchange: function () { setParam(p, c.value === "" ? null : Number(c.value)); } });
      } else {
        // a format hint, not "a,b,c": examples from the parameter's own options or description when it has them
        var ex = (p.options || []).slice(0, 2).map(function (o) { return o.value; }).filter(function (x) { return x != null && x !== ""; });
        var dm = !ex.length && /\b(?:e\.g\.|for example|such as)[:,]?\s*['"`]?([^'"`;)]{1,40})/i.exec(p.description || "");
        var hint = p.multiple ? (ex.length ? "comma-separated, e.g. " + ex.join(",") : dm ? "e.g. " + dm[1].trim() : "one or more, comma-separated") : "";
        c = el("input", { type: "text", value: v == null ? "" : Array.isArray(v) ? v.join(",") : v, placeholder: hint, spellcheck: "false",
          onchange: function () { setParam(p, c.value === "" ? null : c.value); },
          onkeydown: function (e) { if (e.key === "Enter") c.blur(); } });
      }
      wrap.appendChild(c);
      return wrap;
    }
    var TF_LABELS = { level: "Level", yoy: "YoY %", index: "Indexed", seasonal: "Seasonal" };
    function chip(label, on, fn, tip) { return el("button", { type: "button", class: on ? "on" : "", title: tip || label, onclick: fn }, label); }
    function drawStrip() {
      strip.textContent = "";
      if (research) {
        var templates = el("button", { class: "dd-btn template-btn", type: "button", onclick: function () { openTemplates(templates); } }, "Templates");
        strip.appendChild(templates);
      }
      if (!def.strip || !def.strip.length) return;
      var cur = eff(), ctl = (lastJson && lastJson.controls) || {};
      def.strip.forEach(function (s, i) {
        var opts = [];
        if (s.kind === "toggle") {                  // one chip switching a parameter between two values (recession shading)
          if (lastJson && ctl.ranges && !ctl.ranges.length) return;               // seasonal view: no date axis
          var isOn = String(cur[s.param] == null ? "" : cur[s.param]) === String(s.on);
          if (i && strip.children.length) strip.appendChild(el("span", { class: "sep" }));
          strip.appendChild(el("div", { class: "ptabs" }, [chip(s.label, isOn, function () { if (ctx.setView) ctx.setView(item, s.param, isOn ? s.off : s.on); }, s.tip)]));
          return;
        }
        if (s.kind === "date") {                    // one day picked on the card (a view choice, like the chips: never an edit)
          var dv = lastJson && s.controls ? ctl[s.param] : cur[s.param];
          var also = {};
          (s.clears || []).forEach(function (k) { also[k] = null; });
          var din = el("input", { type: "date", class: "strip-date" + (dv ? " on" : ""), value: dv ? String(dv).slice(0, 10) : "", title: s.tip || "Pick a day",
            onchange: function () { if (ctx.setView) ctx.setView(item, s.param, din.value || null, din.value ? also : null); } });
          if (i && strip.children.length) strip.appendChild(el("span", { class: "sep" }));
          strip.appendChild(din);
          return;
        }
        var p = null;
        if (s.kind === "range") {
          opts = (ctl.ranges || ["1Y", "3Y", "5Y", "10Y", "MAX"]).map(function (r) { return { label: r === "MAX" ? "Max" : r, value: r }; });
          if (lastJson && ctl.ranges && !ctl.ranges.length) return;               // seasonal view: always this year against five
        } else if (s.kind === "transform") {
          opts = (ctl.transforms || []).map(function (v) { return { label: TF_LABELS[v] || v, value: v }; });
          if (opts.length < 2) return;
        } else {
          // a strip the answer drives (x_consensus EPS basis): shown only when the answer names the value it used
          if (s.controls && !(lastJson && ctl[s.param])) return;
          p = def.params.filter(function (x) { return x.paramName === s.param; })[0];
          opts = (p && p.options) || [];
        }
        var box = el("div", { class: "ptabs" });
        var val = s.kind === "transform" ? (cur.transform || ctl.transform) : s.kind === "range" ? (cur.range || ctl.range) : cur[s.param];
        // a strip the answer drives shows the value actually rendered (e.g. GAAP fallback on a GAAP-only ticker)
        if (s.controls && !empty(ctl[s.param])) val = ctl[s.param];
        if (s.kind === "range" && empty(val)) {
          var since = cur.since || cur.start;
          if (since) box.appendChild(chip("Since " + String(since).slice(0, 4), true, null, "The card's own start year (set in the settings); pick a range to override it."));
        }
        var clears = null;                          // picking this chip also drops the choices it replaces (a picked day)
        (s.clears || []).forEach(function (k) { clears = clears || {}; clears[k] = null; });
        opts.forEach(function (o) {
          var tip = o.tip || (p && p.label ? p.label + ": " + o.label : o.label);
          box.appendChild(chip(o.label, String(o.value).toUpperCase() === String(val == null ? "" : val).toUpperCase(), function () {
            if (research && own(CHART_FIELDS[def.widgetId], s.param)) changeChart(s.param, o.value);
            else if (!pickOnYield(s.param, o.value) && ctx.setView) ctx.setView(item, s.param, o.value, clears);
          }, tip));
        });
        if (i && strip.children.length) strip.appendChild(el("span", { class: "sep" }));
        strip.appendChild(box);
      });
    }
    function drawParams() {
      drawStrip();
      pbar.textContent = "";
      if (item.choices && item.choices.length > 1 && ctx.swapChoice) {
        var cur = -1;
        item.choices.forEach(function (c, i) { if (c.w === item.widgetId && c.b === item.backend) cur = i; });
        var pick = T.dropdown({
          value: cur, width: 620, placeholder: "choose a dataset",
          options: item.choices.map(function (c, i) { return { label: (c.g ? c.g + " › " : "") + c.l, value: i }; }),
          onChange: function (v) { if (v != null && Number(v) !== cur) ctx.swapChoice(item, Number(v)); }
        });
        pick.classList.add("lib-dd");
        pbar.appendChild(el("div", { class: "p lib", title: item.choices.length + " datasets: pick one" }, [el("label", null, "Dataset (" + item.choices.length + ")"), pick]));
      }
      if (item.compact) return;
      var cur = eff();
      var vis = def.params.filter(function (p) { return (p.show !== false && p.paramName) || p === fileParam; });
      // grouped params are driven from the top bar; keep them out of the card unless required & empty
      vis = vis.filter(function (p) { return !ctx.groupOf(item, p.paramName) && stripParams().indexOf(p.paramName) < 0; });
      // a choice that only works with another one (the monitor's feeds) shows with it
      vis = vis.filter(function (p) { return !p.when || Object.keys(p.when).every(function (k) { return String(cur[k]) === String(p.when[k]); }); });
      var shown = showAllParams ? vis : vis.slice(0, MAX_INLINE_PARAMS);
      shown.forEach(function (p) {
        var c = control(p === fileParam ? Object.assign({ label: "Document" }, p) : p, cur[p.paramName]);
        pbar.appendChild(c);
      });
      if (vis.length > MAX_INLINE_PARAMS) {
        pbar.appendChild(el("span", { class: "w-more", onclick: function () { showAllParams = !showAllParams; drawParams(); } }, showAllParams ? "fewer" : "+" + (vis.length - MAX_INLINE_PARAMS) + " more"));
      }
    }

    // ---------- body states ----------
    // "My list" on a news card. The terminal's own news asks this computer for the list's stories (POST, never an address);
    // any other feed, and the frozen preview, filters the stories it already loaded. The choice is not saved.
    var newsListId = null, visibleNews = null, applyNews = null, newsAsked = null, newsToggle, newsChooser, newsCount;
    function newsList() { return T.lists.all().find(function (l) { return l.id === newsListId; }) || T.lists.current(item); }
    function newsListOn() { return wlFilter && def.widgetId === "x_news" && !T.DEMO; }
    function newsSymbols() { return (newsList().symbols || []).join(","); }
    /** What the list's answer leaves out, in words. */
    function newsCoverage(c) {
      if (!c) return "";
      var none = Array.isArray(c.without_news_source) ? c.without_news_source : [];
      return [c.over_limit ? "Only the first " + (c.symbols - c.over_limit) + " of " + c.symbols + " symbols are followed." : "",
        c.waiting ? c.waiting + (c.waiting === 1 ? " company's own feed is" : " companies' own feeds are") + " read on the next refreshes." : "",
        none.length ? "No company news for " + none.join(", ") + "." : ""].filter(Boolean).join(" ");
    }
    function paintNewsBar() {
      var selected = newsList(), local = def.widgetId !== "x_news" || T.DEMO;
      if (!T.lists.all().some(function (l) { return l.id === newsListId; })) newsListId = null;
      newsChooser.textContent = "";
      T.lists.all().forEach(function (l) { newsChooser.appendChild(el("option", { value: l.id }, l.name)); });
      newsChooser.value = selected.id;
      newsChooser.title = selected.name;
      newsToggle.classList.toggle("on", wlFilter);
      newsToggle.setAttribute("aria-pressed", String(wlFilter));
      newsToggle.title = wlFilter ? (local ? "Show all stories" : "Back to this card's subject")
        : local ? "Show only stories about this watchlist" : "News about this watchlist's companies. The list itself stays on this computer.";
    }
    /** The switch or the list changed: ask again (a late answer about the previous one is dropped) or filter what is here. */
    function newsChanged(switched) {
      paintNewsBar();
      if (def.widgetId === "x_news" && !T.DEMO && (switched ? true : wlFilter && newsAsked !== newsSymbols())) {
        invalidate(); paintTitle(); refresh(false);
      } else if (applyNews) applyNews();
    }
    if (newsBar) {
      newsToggle = el("button", { class: "icon-btn wl-filter-btn", type: "button", onclick: function () { wlFilter = !wlFilter; newsChanged(true); } }, "My list");
      newsChooser = el("select", { class: "news-wl-select", "aria-label": "News watchlist", onchange: function () { newsListId = newsChooser.value; newsChanged(false); } });
      newsCount = el("span", { class: "news-wl-count", "aria-live": "polite" });
      [newsToggle, newsChooser, newsCount].forEach(function (n) { newsBar.appendChild(n); });
      paintNewsBar();
    }
    function clearBody() {
      visibleNews = null; applyNews = null;
      if (newsCount) newsCount.textContent = "";
      if (frameTimer) { clearTimeout(frameTimer); frameTimer = null; }
      if (frameHardTimer) { clearTimeout(frameHardTimer); frameHardTimer = null; }
      if (chartMsgHandler) { window.removeEventListener("message", chartMsgHandler); chartMsgHandler = null; }
      if (loadTimer) { clearTimeout(loadTimer); loadTimer = null; }
      if (slowTimer) { clearTimeout(slowTimer); slowTimer = null; }
      if (plotNode && window.Plotly) { try { window.Plotly.purge(plotNode); } catch (e) { /* ignore */ } }
      plotNode = null; tv = null; reader = null;
      Array.prototype.forEach.call(body.querySelectorAll("iframe"), function (f) { try { f.src = "about:blank"; } catch (e) { /* ignore */ } });
      blobUrls.forEach(function (u) { URL.revokeObjectURL(u); }); blobUrls = [];
      body.textContent = "";
    }
    function nonUSNote(text) {
      var yahoo = (ctx.siblings ? ctx.siblings(item, def) : []).some(function (s) { return /yahoo|yfinance/i.test(s.label) && !s.current; });
      return T.nonUSNote(def, eff().symbol, text, yahoo);
    }
    function message(kind, text, hint, reason) {
      clearBody();
      if (kind !== "load" && !newsListOn() && (!reason || reason === "covered")) {
        var nu = nonUSNote(text);
        if (nu) { kind = "info"; reason = "covered"; text = "Not available for " + String(eff().symbol || "").toUpperCase().split(",")[0] + "."; hint = nu; }
      }
      var m = el("div", { class: "msg " + (kind === "err" ? "err" : "center") });
      T.emptyReason(m, reason);
      if (kind === "load") m.appendChild(el("div", { class: "spin" }));
      if (kind === "err") m.appendChild(el("b", null, "Could not load"));
      m.appendChild(el("span", null, T.redact(text)));
      if (hint) m.appendChild(el("div", { class: "hint" }, hint));
      body.appendChild(m);
    }
    function srcName() {
      return T.sourceLabel(sources()) || "The data source";
    }
    function provName() {
      var p = def.params.filter(function (x) { return x.paramName === "provider"; })[0];
      return p && p.value ? String(p.value) : null;
    }
    /** Report a card error the classifier calls our bug, so local/logs/ui.log has the detail under the shown ref. */
    function reportBug(c) {
      if (def.symbolList || def.widgetId === SCATTER || newsListOn()) return;  // errors and display titles may contain private list details
      try {
        var where = (T.S && T.S.cur ? T.S.cur.name + " › " + T.S.tabId + " › " : "") + (title.textContent || def.name) + " (" + def.widgetId + ")";
        var blob = new Blob([JSON.stringify({ ref: c.ref, where: where, detail: T.redact(c.detail).slice(0, 2000) })], { type: "application/json" });
        if (navigator.sendBeacon) navigator.sendBeacon("/api/clientlog", blob);
      } catch (e) { /* reporting is best effort */ }
    }
    /** Says which source answered empty (P4: a blank copper curve read as a fault here, not "Yahoo has no copper curve"). */
    function noData() {
      if (def.widgetId === "economy_shipping_port_info_imf_obb") return "IMF PortWatch returned no port records. Check country or continent and retry. Empty coverage does not mean zero traffic.";
      if (def.widgetId === "imf_portwatch_disruption_sankey_imf_obb") return "No spillover edges for event " + eff().event_id + ".";
      if (ctx.backend.id === "x" && lastJson && Array.isArray(lastJson.results) && !lastJson.results.length) {     // the view says why it is empty
        if (/^No /.test(lastJson.as_of_na || "")) return lastJson.as_of_na;
        if (Array.isArray(lastJson.notes) && typeof lastJson.notes[0] === "string") return lastJson.notes[0];
      }
      var pn = T.providerName(def);
      return (pn ? pn + " returned no data" : "No data returned") + " for these settings.";
    }
    function sibsHint(freeOnly) {
      var alts = ctx.alternatives ? ctx.alternatives(item, def, eff()) : null;
      var list = alts ? alts.filter(function (a) {
        return !a.current && !a.dim && (!freeOnly || !/\((?:needs a key|paid plan)\)/i.test(a.label || ""));
      }) : (ctx.siblings ? ctx.siblings(item, def).filter(function (s) { return !s.current; }) : []);
      if (!list.length) return null;
      return freeOnly
        ? "Switch to a free source with the selector at the top of this card."
        : "Try another source with the selector at the top of this card (" + (alts ? alts.length : list.length + 1) + " available).";
    }
    /** Every card type's footer: sources, status and notes from the envelope, and the data's own as-of date. */
    // extra: a short visible text (string), or { text, warn, conv, count, details, latest } (T.renderFooter)
    var stampEnv = null, stampAt = null, stampInfo = {}, provenance = null;
    var hourly = "";                    // what the last refresh in the background left to say; every redraw of the footer repeats it
    var STALE = "Auto-refresh failed: showing the previous data";
    function stamp(extra) {
      foot.textContent = "";
      var env = lastEnvelope || lastJson;
      var info = typeof extra === "string" ? { text: extra } : (extra || {});
      // the fetch time is the answer's, not the moment a sort, a filter or a failed refresh redraws the footer
      if (env !== stampEnv || !stampAt) { stampEnv = env; stampAt = receivedAt.get(env) || new Date(); }
      stampInfo = info;
      if (hourly) info = Object.assign({}, info, { warn: [hourly].concat(info.warn || []) });
      provenance = T.provenance(env, stampAt.toISOString(), sources(), info);
      T.renderFooter(foot, env, info, { asOf: T.asOfText(env, T.mtlParts(stampAt).slice(11, 16)), sources: sources(), provenance: provenance });
    }
    /** A footer cleared with the card's body: no details left behind from the previous answer. */
    function clearFoot() {
      foot.textContent = ""; foot.onclick = null; foot.onkeydown = null;
      foot.classList.remove("has-details"); foot.removeAttribute("tabindex"); foot.removeAttribute("role");
    }

    // ---------- export (same ⤓ menu on every card that shows data) ----------
    function chartCSV(sep) {
      // prefer the full data the chart was built from; otherwise the series as plotted
      if (def.type === "chart" && lastJson && Array.isArray(lastJson.results) && lastJson.results.length) return T.table(el("div"), { data: lastJson.results }).toCSV(sep);
      if (item.view === "chart" && tv) return tv.toCSV(sep);
      return T.figureCSV(plotNode, sep);
    }
    function newsCSV(sep) {
      var rows = (visibleNews || []).map(function (r) {
        return { date: r.date, title: T.plain(r.title || r.headline || ""), source: T.plain(r.source || r.author || ""), url: r.url || r.link || "" };
      });
      // Preserve the feed's order even when the provider ranks an older story first.
      return T.table(el("div"), { data: rows, curated: true }).toCSV(sep);
    }
    /** CSV and clipboard: the data, then a blank line and the source with the date (appended at the end, so pasting into Excel keeps the header row). */
    function withSource(text) {
      return provenance && stampEnv === (lastEnvelope || lastJson)
        ? text + "\r\n\r\n" + T.csvCell(T.provenanceLine(provenance), ",") : text;
    }
    function exportItems() {
      var name = def.symbolList === "watchlist" ? "Watchlist" : title.textContent || def.name, out = [], srcLine = T.sourceLine(sources());
      var attrOn = T.pngAttribution ? T.pngAttribution() : true;
      var chartShown = plotNode && ((def.type === "chart" && item.view !== "table") || item.view === "chart");
      if (chartShown) {
        out.push({ label: "Download chart (PNG)", onClick: function () { T.exportPNG(plotNode, name, T.fileName(name, "png"), srcLine, { attribution: attrOn }); } });
        out.push({ label: (attrOn ? "✓ " : "") + "Include Libre Terminal footer", onClick: function () {
          if (T.setPngAttribution) T.setPngAttribution(!attrOn);
          T.toast(!attrOn ? "Chart PNG footer enabled" : "Chart PNG footer hidden");
        } });
        out.push({ label: "Download chart data (CSV)", onClick: function () { T.download(T.fileName(name, "csv"), withSource(chartCSV(",")), "text/csv"); } });
        out.push({ label: "Copy chart data", onClick: function () { T.copyText(withSource(chartCSV("\t")), "Chart data"); } });
      } else if (reader && !reader.empty) {
        // unlike a table's, the line under a text is not a CSV cell
        var told = function () { return reader.toText() + (provenance ? "\r\n\r\n" + T.provenanceLine(provenance) : ""); };
        out.push({ label: "Copy transcript", onClick: function () { T.copyText(told(), "Transcript"); } });
        out.push({ label: "Download transcript (TXT)", onClick: function () { T.download(T.fileName(name, "txt"), told(), "text/plain"); } });
        out.push({ label: "Download CSV", onClick: function () { T.download(T.fileName(name, "csv"), withSource(reader.toCSV(",")), "text/csv"); } });
      } else if (tv) {
        out.push({ label: "Copy table (paste into Excel)", onClick: function () { T.copyText(withSource(tv.toCSV("\t")), "Table"); } });
        out.push({ label: "Download CSV", onClick: function () { T.download(T.fileName(name, "csv"), withSource(tv.toCSV(",")), "text/csv"); } });
        if (tv.canExportICS && tv.canExportICS()) out.push({ label: "Download calendar (.ics)", onClick: function () {
          var ics = tv.toICS(name);
          if (ics) T.download(T.fileName(name, "ics"), ics, "text/calendar");
          else T.toast("No dated events in the rows shown", true);
        } });
      } else if (def.type === "markdown" && lastJson != null && body.querySelector(".md")) {
        out.push({ label: "Copy text", onClick: function () { T.copyText(withSource(body.querySelector(".md").innerText), "Text"); } });
      } else if (def.type === "newsfeed" && lastJson != null && body.querySelector(".news")) {
        out.push({ label: "Copy headlines", onClick: function () { T.copyText(withSource(newsCSV("\t")), "Headlines"); } });
        out.push({ label: "Download headlines (CSV)", onClick: function () { T.download(T.fileName(name, "csv"), withSource(newsCSV(",")), "text/csv"); } });
      }
      return out;
    }

    // ---------- tools ----------
    function tool(text, tip, fn, on) { return el("button", { class: "icon-btn" + (on ? " on" : ""), type: "button", title: tip, onclick: fn }, text); }
    /** Flip, chart/table and the settings bar: a view preference of this card (state.cardview), not a layout edit. */
    function pref(k, v) { if (ctx.setPref) ctx.setPref(item, k, v); else { item[k] = v; ctx.onChange(); } }
    function watchlistSymbols() {
      var l = T.lists && T.lists.current ? T.lists.current(item) : null;
      return l && Array.isArray(l.symbols) ? l.symbols : [];
    }
    function drawTools() {
      tools.textContent = "";
      var isTable = def.type === "table" || (def.type === "chart" && item.view === "table");
      if (tv && isTable && item.view !== "chart" && !item.compact) {
        var f = el("input", { type: "search", class: "w-filter", placeholder: "filter…", value: filterVal, oninput: T.debounce(function () { filterVal = f.value; tv.setFilter(filterVal); }, 180) });
        tools.appendChild(f);
        // "My list": rows of the active watchlist only (a view choice, never a layout edit)
        if (tv.hasSymbolCol && tv.hasSymbolCol() && !def.symbolList && def.widgetId !== SCATTER) {
          var wlBtn = el("button", { class: "icon-btn wl-filter-btn" + (wlFilter ? " on" : ""), type: "button", "aria-pressed": wlFilter ? "true" : "false",
            title: wlFilter ? "Show all rows" : "Show only the symbols in your active watchlist", onclick: function () {
              wlFilter = !wlFilter;
              tv.setWatchlistFilter(wlFilter ? watchlistSymbols() : null);
              wlBtn.classList.toggle("on", wlFilter);
              wlBtn.setAttribute("aria-pressed", wlFilter ? "true" : "false");
              wlBtn.title = wlFilter ? "Show all rows" : "Show only the symbols in your active watchlist";
            } }, "My list");
          tools.appendChild(wlBtn);
        }
      }
      if (def.symbolList === "watchlist") {
        tools.appendChild(tool("Edit", "Create watchlists, add or remove symbols", function () {
          (lastJson && lastJson.results || []).forEach(function (r) { T.sec.learn(r.symbol, r.name); });
          T.lists.editWatchlist(T.lists.current(item).id, function (id) { if (id && id !== T.lists.current(item).id) pickList(id); else { paintTitle(); drawParams(); } });
        }));
      } else if (def.symbolList === "peers") {
        tools.appendChild(tool("Peers", "Change the peer group of this company", function () {
          (lastJson && lastJson.results || []).forEach(function (r) { T.sec.learn(r.symbol, r.name); });
          T.lists.editPeers(eff().symbol, lastJson && lastJson.auto ? lastJson.peers : null);
        }));
      }
      // the header keeps the title readable: export, reload and maximize stay visible, the rest sits in the "⋯" menu
      var more = [];
      if (/^x_policy_path(_table)?$/.test(def.widgetId)) {
        var fxSeen = {};
        String(eff().currency || "").split(",").forEach(function (currency) {
          var pair = T.fxPair(currency);
          if (pair && !fxSeen[pair]) { fxSeen[pair] = true; more.push({ label: "FX · " + pair, onClick: function () { T.openFxPair(pair); } }); }
        });
      }
      if (def.widgetId === "commodity_psd_data_usda_obb") Object.keys(T.psdCrops).forEach(function (crop) {
        more.push({ label: "U.S. PSD · " + T.psdCrops[crop], onClick: function () {
          invalidate();
          Object.assign(live, { commodity: crop, country: "US", report_id: null, aggregate_regions: false,
            attribute: ["exports", "domestic_consumption", "ending_stocks"], start_year: new Date().getFullYear() - 5, end_year: null });
          drawParams(); paintTitle(); refresh(false);
        } });
      });
      if (T.bankReport(def.widgetId)) more.push({ label: "FDIC-insured bank by CERT…", onClick: async function () {
        var cert = await T.ask("FDIC certificate · changes UBPR and executive summary only. Holding company stays separate.", "", "Look up");
        if (cert) T.insuredBank(cert.trim());
      } });
      if (def.widgetId === SCATTER) {
        tools.appendChild(tool("My list", scatterList ? "Return to the selected sample" : "Plot this card’s list (2–20 equity tickers)", function () {
          scatterList = !scatterList; invalidate(); drawTools(); refresh(false);
        }, scatterList));
      }
      if (def.symbolList === "watchlist" || def.widgetId === "x_key_developments") {
        more.push({ label: "Review list filings…", onClick: function () { T.research.review(item); } });
      }
      if (!def.symbolList && (def.widgetId === SCATTER || def.type === "newsfeed" || (tv && tv.hasSymbolCol()))) {
        more.push({ label: "Pin research list…", onClick: function () {
          var pin = T.lists.pin(item);
          T.menu(moreBtn, [{ label: (pin ? "" : "✓ ") + "Follow active list", onClick: function () { pickList(""); } }].concat(
            T.lists.all().map(function (l) {
              return { label: (pin && pin.id === l.id ? "✓ " : "") + l.name, onClick: function () { pickList(l.id); } };
            })));
        } });
      }
      if (research) more.push({ label: "Copy link", onClick: function () {
        var link = T.researchLink(def.widgetId, def.widgetId === FUNDAMENTAL ? T.resolveParam(cur("symbol")) : null);
        if (link) T.copyText(link, "Link");
        else T.toast("Choose a valid symbol to copy a link.");
      } });
      if (def.type === "table" && tv && !tv.statement) {
        if (/^economy_(fred_series_fred|survey_bls_series_bls)_obb$/.test(def.widgetId)) {
          tools.appendChild(tool(item.view === "chart" ? "Table" : "Chart", "Switch series view", function () {
            pref("view", item.view === "chart" ? "table" : "chart"); renderData();
          }));
        }
        more.push({ label: (item.view === "chart" ? "✓ " : "") + "Plot this table", onClick: function () { pref("view", item.view === "chart" ? "table" : "chart"); renderData(); } });
        if (tv.canTranspose && item.view !== "chart") more.push({ label: (tv.isTransposed() ? "✓ " : "") + "Flip rows and columns", onClick: function () { pref("flip", !tv.isTransposed()); tv.setTranspose(item.flip); drawTools(); } });
      }
      // a flipped table lists its columns as rows: the picker still chooses which of them are shown
      if (tv && isTable && item.view !== "chart" && !tv.statement && tv.cols.length > 3) {
        more.push({ label: "Columns… (" + tv.shownFields().length + " of " + tv.cols.length + ")", onClick: function () { columnPicker(moreBtn); } });
      }
      if (def.type === "chart" && lastJson && lastJson.results) {
        tools.appendChild(tool(item.view === "table" ? "Chart" : "Table", "Switch between chart and data", function () { pref("view", item.view === "table" ? "chart" : "table"); renderData(); }));
      }
      paintSource();
      var ex = exportItems();
      // a narrow card keeps its title readable: export and maximize move into the "⋯" menu
      if (ex.length && narrowNow) more.unshift({ label: "Export…", onClick: function () { setTimeout(function () { T.menu(moreBtn, exportItems()); }, 0); } });
      else if (ex.length) {
        var exBtn = tool("⤓", "Export: copy the table, download CSV or the chart as PNG", function () { T.menu(exBtn, exportItems()); });
        tools.appendChild(exBtn);
      }
      if (def.params.some(function (p) { return p.show !== false && p.paramName && !ctx.groupOf(item, p.paramName) && stripParams().indexOf(p.paramName) < 0; })) {
        more.push({ label: item.compact ? "Show settings" : "Hide settings", onClick: function () { pref("compact", !item.compact); drawParams(); drawTools(); } });
      }
      if (item.uid && String(item.uid).indexOf("ai-") !== 0) {
        var tagOn = !!(T.ai && T.ai.isCardTagged && T.ai.isCardTagged(item.uid));
        var aiTag = el("button", { class: "icon-btn w-ai-tag" + (tagOn ? " on" : ""), type: "button",
          title: tagOn ? "Remove card from AI chat context" : "Add card to AI chat context",
          "aria-pressed": tagOn ? "true" : "false" }, "✦");
        aiTag.addEventListener("mousedown", function (e) { e.stopPropagation(); });
        aiTag.addEventListener("click", function (e) {
          e.stopPropagation();
          if (T.ai && T.ai.toggleCardContext) T.ai.toggleCardContext(item.uid);
        });
        tools.appendChild(aiTag);
      }
      tools.appendChild(tool("↻", "Reload", function () { refresh(true); }));
      if (narrowNow) more.push({ label: "Maximize (Esc to restore)", onClick: toggleMax });
      else tools.appendChild(tool("⤢", "Maximize / restore (double-click header, Esc)", toggleMax));
      more.push("sep", { label: "Remove from dashboard", danger: true, onClick: function () { ctx.onRemove(); } });
      var moreBtn = tool("⋯", "More: columns, flip, plot, settings, remove", function () {
        var field = pdef("cusip") && cur("cusip") ? "cusip" : "symbol";
        var group = ctx.groupOf(item, field);
        var entity = group && ctx.groupRef ? ctx.groupRef(group) : T.entities.resolve(field, cur(field), null, item);
        T.menu(moreBtn, T.entities.actions(entity).concat(more));
      });
      tools.appendChild(moreBtn);
    }
    /** Pick the columns of a list; the choice is remembered for this card (not a layout edit). */
    function columnPicker(anchor) {
      if (!tv) return;
      var shown = tv.shownFields(), box = el("div", { class: "menu col-pick" });
      var list = el("div", { class: "pop-list", style: { padding: "4px", maxHeight: "360px", overflowY: "auto" } });
      var order = shown.concat(tv.cols.map(function (c) { return c.field; }).filter(function (f) { return shown.indexOf(f) < 0; }));
      var name = {}; tv.cols.forEach(function (c) { name[c.field] = c.name; });
      function apply(next) {
        tv.setColumns(next);
        var isDefault = !next || JSON.stringify(next) === JSON.stringify(tv.defaultFields());
        if (ctx.setCols) ctx.setCols(item, isDefault ? null : next);
      }
      order.forEach(function (f) {
        var cb = el("input", { type: "checkbox" });
        cb.checked = shown.indexOf(f) >= 0;
        cb.addEventListener("change", function () {
          var now = tv.shownFields();
          if (cb.checked) now.push(f); else now = now.filter(function (x) { return x !== f; });
          if (!now.length) { cb.checked = true; return; }
          apply(now);
        });
        list.appendChild(el("label", { class: "opt col-opt" }, [cb, el("span", null, name[f] || f)]));
      });
      var foot = el("div", { class: "col-foot" }, [
        el("button", { class: "btn", type: "button", onclick: function () { T.closePop(); apply(null); } }, "Default columns"),
        el("button", { class: "btn", type: "button", onclick: function () { T.closePop(); apply(tv.cols.map(function (c) { return c.field; })); } }, "All")]);
      box.appendChild(list); box.appendChild(foot);
      T.popover(anchor, box, { width: 280 });
    }

    // ---------- renderers ----------
    function renderTable(data) {
      var sk = T.statementKind ? T.statementKind(def) : null;
      if (sk) {                                    // income statement, balance sheet, cash flow: line items down, periods across
        var pp = def.params.filter(function (x) { return x.paramName === "period"; })[0];
        tv = T.statement(body, {
          answer: lastJson, memo: gridMemo,
          data: data, colDefs: pick(def, "data.table.columnsDefs"), kind: sk, provider: provName() || T.providerKey(def),
          period: eff().period, periodOptions: pp && pp.options, show: (ctx.overrides ? ctx.overrides(item) : {})._stmtview,
          onPeriod: function (v) { if (ctx.setView) ctx.setView(item, "period", v); else { item.params.period = v; ctx.onChange(); refresh(true); } },
          onShow: function (v) { if (ctx.setView) ctx.setView(item, "_stmtview", v === "values" ? null : v); },
          onCount: function (t) {
            stamp({ warn: lastJson && typeof lastJson.warning === "string" ? lastJson.warning : "",
                    conv: lastJson && typeof lastJson.convention === "string" ? lastJson.convention : "", details: [t] });
          }
        });
        if (filterVal) tv.setFilter(filterVal);
        if (!tv.baseRows.length) { message("info", noData()); tv = null; }
        return;
      }
      var noUpcoming = "", balanceNote = "";
      if (def.widgetId === "commodity_psd_data_usda_obb" && T.psdCrops[eff().commodity] && T.psdCountries[eff().country]) {
        var balance = T.psdBalance(data, eff().commodity, eff().country), where = eff().country === "US" ? "U.S." : T.psdCountries[eff().country];
        balanceNote = balance !== data ? where + (eff().country !== "US" && eff().commodity === "oilseed_soybean" ? " on USDA's October to September year, mid-season" : " marketing year") + " · stocks / (domestic consumption + exports), %. Blank if incomplete or zero use." :
          "Stocks-to-use unavailable without matching " + where + " stocks, domestic consumption and exports in 1,000 tonnes.";
        data = balance;
      }
      tv = T.table(body, {
        narrow: slimTier, subject: ctx.groupOf(item, "symbol") ? eff().symbol : null,
        onNoUpcoming: function (last) { noUpcoming = "No upcoming date in the source: the latest it lists is " + last + " (not updated since)"; },
        data: data, colDefs: pick(def, "data.table.columnsDefs"), dense: ctx.backend.id === "x", sort: item.sort, since: item.since,
        spec: T.colSpec ? T.colSpec(def.widgetId) : null, itemCols: item.cols, cols: ctx.colsel ? ctx.colsel(item) : null,
        curated: ctx.backend.id === "x", calendar: /calendar|upcoming/i.test(def.widgetId || ""),
        sourceCard: item, onAction: function (param, value, row) { return ctx.broadcast(item, param, value, row); },
        onCount: function (t, m) {
          var conv = balanceNote || (lastJson && typeof lastJson.convention === "string" ? lastJson.convention : "");
          // a board that came back mostly empty says so (review C4), rather than a table of dashes
          var warn = [lastJson && typeof lastJson.warning === "string" ? lastJson.warning : "", noUpcoming, capNote()];
          // the row count shows only when the table shows part of its rows (a filter); the rest is in the details
          stamp({ warn: warn, conv: conv, count: m && m.partial ? m.countText : "", details: [t], latest: m && m.latest });
        }
      });
      if (item.flip != null && tv.canTranspose) tv.setTranspose(item.flip);
      if (wlFilter && tv.hasSymbolCol()) tv.setWatchlistFilter(watchlistSymbols());
      if (filterVal) tv.setFilter(filterVal);
      else if (capNote() && item.flip == null) tv.setFilter("");   // repaint so the footer can say the result was capped
      if (!tv.baseRows.length) { message("info", noData()); tv = null; }
    }
    /** Days from one call of the lists to another ("2026Q4 2026-11-02 Post Call"). */
    function daysApart(from, to) {
      function at(k) { return Date.parse((/\d{4}-\d{2}-\d{2}/.exec(k || "") || [""])[0]); }
      return (at(to) - at(from)) / 864e5;
    }
    /** Whether two entries are two calls. The sources can file one call under another quarter, and up to 3 days apart (NEAR_DAYS in
     *  transcripts.py): so close, they are two only when one answer lists both. */
    function twoCalls(a, b, env) {
      var listed = (env.quarters || []).concat(env.quarters_missing || []);
      return Math.abs(daysApart(a, b)) > 3 || (a !== b && listed.indexOf(a) >= 0 && listed.indexOf(b) >= 0);
    }
    /** The company has reported again since the call shown was picked. A second call of the report that was the newest is no reason to leave. */
    function newerThanPick(env) {
      var top = (env.quarters || [])[0], pick = item.call;
      return !!(pick && top && eff().report === pick.call && !cur("report")) && (!pick.newest || daysApart(pick.newest, top) > 3) && !(daysApart(pick.call, top) <= 3);
    }
    /** A call of the same or a newer report than the one shown that could not be read when the user last loaded the card. */
    function newInList(env, shown) {
      return (env.quarters || []).some(function (k) { return daysApart(shown, k) >= -3 && twoCalls(shown, k, env) && known.every(function (o) { return twoCalls(o, k, env); }); });
    }
    var known = [], lists = {};         // the calls that could be read at that load; the answer the picker shows the calls of
    var picking = false;                // a call was just picked: its first answer may list calls the card did not know of
    /** Ends a picked call when another report was picked for the tab since, or when there is a call newer than any at the time of
     *  the pick: true then, the answer is not the one to show. Never on the hourly refresh: the call is being read. */
    function pickOver(env) {
      var asked = String(cur("report") || ""), pick = item.call, first = picking;
      picking = false;
      if (!pick) return false;
      var newer = newerThanPick(env);
      if (newer && first) { pref("call", Object.assign({}, pick, { newest: env.quarters[0] })); return false; }
      if (newer || pick.symbol === String(eff().symbol || "").toUpperCase() && pick.report !== asked) pref("call", null);
      return newer;
    }
    /** One earnings call to read: the picker, the search and the speakers are the reader's own (transcript.js). */
    function renderTranscript(env) {
      var asked = String(cur("report") || "");
      lists = env;
      var view = T.transcript(body, { env: env, symbol: env.symbol || eff().symbol, keep: reading,
        onPick: function (v) {
          picking = !!v;
          pref("call", !v ? null : { symbol: String(eff().symbol || "").toUpperCase(), report: asked, call: v, newest: (lists.quarters || [])[0] || "" });
          refresh(false);
        },
        onCount: function (part, all) { stamp({ count: part, details: [all] }); } });
      reader = view;
    }
    function renderQuickChart(data) {
      var holder = el("div", { style: { display: "none" } });
      tv = T.table(holder, { data: data, colDefs: pick(def, "data.table.columnsDefs"), spec: T.colSpec ? T.colSpec(def.widgetId) : null });   // declared units, as in the table
      if (!tv.baseRows.length) { message("info", noData()); tv = null; return; }
      if (live.symbol && /^economy_(fred_series_fred|survey_bls_series_bls)_obb$/.test(def.widgetId)) {
        var cfg = T.guessChart(tv.cols, tv.baseRows);
        if (/bls/.test(def.widgetId)) cfg = { x: "date", ys: ["value"], split: "", type: "line" };
        plotNode = T.quickChart(body, tv, cfg, function () {}).plot;
        stamp({ details: [tv.baseRows.length.toLocaleString() + " rows"] });
        return;
      }
      if (!item.chart) { item.chart = T.guessChart(tv.cols, tv.baseRows); item._guessedChart = true; }
      var qc = T.quickChart(body, tv, item.chart, function () { delete item._guessedChart; ctx.onChange(); });
      plotNode = qc.plot;
      stamp({ warn: [lastJson && typeof lastJson.warning === "string" ? lastJson.warning : "", capNote()],
              conv: lastJson && typeof lastJson.convention === "string" ? lastJson.convention : "",
              details: [tv.baseRows.length.toLocaleString() + " rows"] });
    }
    /** The backend returns only the latest 5,000 rows of an EIA dataset unless a limit is set: tables and charts say so. */
    function capNote() {
      var eia = /\/api\/v1\/eia\//.test(def.endpoint) || String(eff().provider || "").toLowerCase() === "eia";
      return eia && tv && tv.baseRows.length === 5000 && empty(eff().limit) ? "Latest 5,000 rows only: filter, set dates or a limit for more" : "";
    }
    /** The ownership summary: a tile a question, with its figure, direction and date; a click goes to the card behind it. */
    function renderTiles(tiles) {
      var box = el("div", { class: "own" });
      tiles.forEach(function (t) {
        var go = t.card && T.showCard, tile = el(go ? "button" : "div", { class: "own-t " + (/^(up|down|flat|warn|na)$/.test(t.tone) ? t.tone : "flat") }, [
          el("span", { class: "own-q" }, t.question), el("span", { class: "own-v" }, [el("b", null, t.value), t.label ? " " + t.label : ""])]
          .concat((t.lines || []).map(function (x) { return el("span", { class: "own-l", title: x }, x); }), t.as_of ? [el("span", { class: "own-d" }, t.as_of)] : []));
        if (go) { tile.type = "button"; tile.title = "Go to the card behind this answer"; tile.addEventListener("click", function () { T.showCard(t.card); }); }
        box.appendChild(tile);
      });
      body.appendChild(box);
      stamp("");
    }
    function renderMarkdown(d) {
      var text;
      if (def.widgetId === "x_ownership" && lastJson && Array.isArray(lastJson.tiles) && lastJson.tiles.length) return renderTiles(lastJson.tiles);
      if (typeof d === "string") text = d;
      else if (Array.isArray(d)) text = d.map(function (x) { return typeof x === "string" ? x : x && (x.content || x.markdown || x.text) || "```\n" + JSON.stringify(x, null, 1) + "\n```"; }).join("\n\n---\n\n");
      else if (d && typeof d === "object") text = d.content || d.markdown || d.text || "```\n" + JSON.stringify(d, null, 1) + "\n```";
      else text = "";
      if (!text) return message("info", "Nothing to show.");
      var box = el("div", { class: "md" + (def.widgetId === "x_snapshot" ? " snap" : "") });
      box.innerHTML = T.md(text);   // T.md escapes all input and emits only whitelisted tags
      body.appendChild(box);
      var pe = (d && d.period_ending) || (lastJson && lastJson.period_ending);   // dataKey "content" hands over the text alone
      stamp(pe ? "period ending " + pe : "");
    }
    function renderNews(d) {
      var rows = T.normalizeRows(d).slice();
      // a terminal news view says what it is about, why it is empty, and whether its order is a ranking (kept) or time
      var meta0 = lastJson && typeof lastJson === "object" && !Array.isArray(lastJson) ? lastJson : {};
      var cover = newsListOn() ? newsCoverage(meta0.coverage) : "";
      if (!rows.length) {
        message("info", meta0.empty || "No articles found.", cover);
        if (meta0.subject) stamp({ text: meta0.subject });
        return;
      }
      if (meta0.order !== "rank") rows.sort(function (a, b) { return String(b.date || "").localeCompare(String(a.date || "")); });
      var list = el("div", { class: "news" });
      var noMatch = el("div", { class: "news-item news-wl-empty" }, "No stories match this watchlist.");
      var fromList = newsListOn();
      /** Shows the loaded stories, or those about the list. Open story bodies stay open across list edits. */
      applyNews = function () {
        var matches = new Map(), filter = wlFilter && !fromList;
        if (fromList) rows.forEach(function (r) {
          if (Array.isArray(r.matched_symbols)) matches.set(r, { symbols: r.matched_symbols, how: r.match_kind });
        }); else if (filter) matches = newsMatches(rows, newsList().symbols);
        visibleNews = filter ? rows.filter(function (r) { return matches.has(r); }) : rows;
        rows.forEach(function (r, i) {
          var story = list.children[i], pills = story.querySelector(".news-syms"), match = matches.get(r);
          story.hidden = filter && !match;
          pills.textContent = "";
          var syms = match ? match.symbols : [], how = !match ? "" : match.how === "context" ? "Named by a product or person of the company"
            : match.how === "exact" || match.exact ? "Ticker, provider tag or the company's own filing" : match.how ? "Company name in the headline" : "Ticker or company name in the text";
          syms.slice(0, 4).forEach(function (s) { pills.appendChild(el("span", { class: "news-tag news-match", title: how }, s)); });
          if (syms.length > 4) pills.appendChild(el("span", { class: "news-more", title: syms.slice(4).join(", ") }, "+" + (syms.length - 4)));
        });
        var c = fromList && meta0.coverage;
        newsCount.textContent = c ? rows.length + (rows.length === 1 ? " story" : " stories") + " · " + c.with_news + "/" + c.symbols + " symbols"
          : filter ? visibleNews.length + "/" + rows.length + " stories" : "";
        if (!visibleNews.length) list.appendChild(noMatch); else noMatch.remove();
      };
      rows.forEach(function (r) {
        var bodyBox = null;
        var it = el("div", { class: "news-item" });
        var t = el("div", { class: "t" }, T.plain(r.title || r.headline || "(untitled)"));
        var url = T.safeUrl(r.url || r.link);
        // spans, not bare text: adjacent text nodes form one flex item and the gap vanished ("03:33Top stories")
        // an event says what happened; a preview or an update is not the result itself
        var event = r.event_type ? T.plain(r.event_type) + (r.stage === "preview" || r.stage === "update" ? " " + r.stage : "") : "";
        var src = T.plain(r.author || r.source || ""), n = Number(r.sources_n) || 0;
        if (n > 1) src = src.replace(/ \+\d+$/, "");
        var meta = el("div", { class: "m" }, [r.tag ? el("span", { class: "news-tag", title: r.tag === "Official" ? "Primary source: the institution's own release" : "Shown as a driver of the subject: " + r.tag }, T.plain(r.tag)) : null,
          event ? el("span", { class: "news-tag news-event", title: "Kind of event, read from the headline" }, event) : null,
          r.date ? el("span", null, T.fmtDate(r.date)) : null, src ? el("span", null, src) : null,
          n > 1 ? el("span", { class: "news-n", title: "Publishers with this story" }, n + " sources") : null]);
        if (url) meta.appendChild(el("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, "open ↗"));
        meta.appendChild(el("span", { class: "news-syms" }));
        it.appendChild(t); it.appendChild(meta);
        var ex = T.plain(r.excerpt || r.summary || r.text || "");
        if (ex) it.appendChild(el("div", { class: "e" }, ex));
        var full = r.body || r.content;
        // a body that is only a link to the article (x_news fills it for contract clients) adds nothing to "open ↗": the title opens the article
        if (full && url && /^\s*\[[^\]]*\]\([^)\s]*\)\s*$/.test(full)) full = null;
        t.addEventListener("click", function () {
          if (!full) { if (url) window.open(url, "_blank", "noopener"); return; }
          if (bodyBox) { bodyBox.remove(); bodyBox = null; return; }
          bodyBox = el("div", { class: "md" });
          bodyBox.innerHTML = T.md(full);
          it.appendChild(bodyBox);
        });
        list.appendChild(it);
      });
      if (cover) body.appendChild(el("div", { class: "news-cover" }, cover));
      body.appendChild(list);
      applyNews();
      stamp({ text: [meta0.subject, meta0.order === "rank" ? "most material first" : ""].filter(Boolean).join(" · "),
              details: [rows.length + (meta0.order ? " stories" : " articles")] });
    }
    function renderFiles(list) {
      if (!Array.isArray(list)) list = list ? [list] : [];
      list = list.filter(function (f) { return f && f.content != null; });
      if (!list.length) return message("info", "No document returned.");
      var bar = el("div", { class: "files-bar" }), view = el("div", { style: { flex: "1", minHeight: "0", display: "flex", flexDirection: "column" } });
      function show(i) {
        Array.prototype.forEach.call(bar.children, function (b, j) { b.classList.toggle("on", i === j); });
        view.textContent = "";
        var f = list[i], fmt = f.data_format || {}, type = String(fmt.data_type || "").toLowerCase();
        if (f.error_type) {
          var dc = T.classifyError(String(f.content), 0, { source: srcName() });
          view.appendChild(el("div", { class: "msg center" }, [el("span", null, dc.cls === "bug" ? "This document could not be opened." : dc.text), el("div", { class: "hint" }, dc.cls === "bug" ? "Try another document from the list." : dc.hint || "")]));
          return;
        }
        var mime = { pdf: "application/pdf", png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", gif: "image/gif" }[type];
        if (mime) {
          var bin = atob(f.content), arr = new Uint8Array(bin.length);
          for (var k = 0; k < bin.length; k++) arr[k] = bin.charCodeAt(k);
          var u = URL.createObjectURL(new Blob([arr], { type: mime })); blobUrls.push(u);
          view.appendChild(type === "pdf" ? el("iframe", { src: u, title: fmt.filename || "document" }) : el("div", { class: "md" }, el("img", { src: u, alt: fmt.filename || "" })));
        } else {
          var box = el("div", { class: "md" });
          box.innerHTML = T.md(String(f.content));
          view.appendChild(box);
        }
      }
      list.forEach(function (f, i) { bar.appendChild(el("button", { type: "button", onclick: function () { show(i); } }, (f.data_format && f.data_format.filename) || "Document " + (i + 1))); });
      if (fileParam && def.widgetId === "uscongress_bill_text_congress_gov_obb") {
        var params = eff(), urls = params[fileParam.paramName];
        [].concat(urls || []).forEach(function (url) {
          if (T.billDocument(params.bill_id, url)) bar.appendChild(el("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, params.bill_id + " PDF ↗"));
        });
      }
      if (bar.children.length > 1) body.appendChild(bar);
      body.appendChild(view);
      show(0);
      stamp({ details: [list.length + (list.length === 1 ? " document" : " documents")] });
    }

    function renderData() {
      clearBody();
      var d = lastJson;
      try {
        if (def.type === "chart" && item.view !== "table") {
          var fig = pick(d, pick(def, "data.dataKey") || "");
          if (fig && fig.content && !fig.data) fig = fig.content;
          plotNode = el("div", { class: "plot" });
          body.appendChild(plotNode);
          T.plotFigure(plotNode, fig);
          // a figure whose points carry an id (layout.meta.clickParam, ids in customdata): a click sets that group,
          // as a table cell does (Issuer Yield Curve: a point loads the bond's trade history)
          var clickParam = fig && fig.layout && fig.layout.meta && fig.layout.meta.clickParam;
          if (clickParam && plotNode.on) plotNode.on("plotly_click", function (ev) {
            var pt = ev && ev.points && ev.points[0], v = pt && pt.customdata;
            T.entities.point(clickParam, v, function (param, value, row) { ctx.broadcast(item, param, value, row); });
          });
          stamp(T.chartFooterInfo(Object.assign({}, d, { layout: fig && fig.layout })));
        } else if (def.type === "chart") {
          renderTable(d.results);
        } else if (def.type === "markdown") {
          renderMarkdown(pick(d, pick(def, "data.dataKey") || ""));
        } else if (def.type === "newsfeed") {
          renderNews(pick(d, pick(def, "data.dataKey") || ""));
        } else {
          var key = pick(def, "data.dataKey");
          var data = key ? pick(d, key) : (d && !Array.isArray(d) && d.results !== undefined ? d.results : d);
          if (def.widgetId === "imf_portwatch_disruption_sankey_imf_obb" && Array.isArray(data) &&
              data.some(function (r) { return String(r.eventid) !== String(eff().event_id); })) {
            clearFoot(); return message("info", "Spillover response does not match the selected event.");
          }
          if (def.reader === "transcript") renderTranscript(d);
          else if (item.view === "chart") renderQuickChart(data); else renderTable(data);
        }
      } catch (e) {
        var rc = T.classifyError("render: " + T.errDetail(e), 0, {});
        reportBug(rc);
        message("err", rc.text, rc.hint);
      }
      drawTools();
    }

    function missingParams(p) {
      var missing = def.params.filter(function (x) { return (x.optional === false || (item.require || []).indexOf(x.paramName) >= 0) && x !== fileParam && empty(p[x.paramName]); });
      (item.require || []).forEach(function (n) { if (!def.params.some(function (x) { return x.paramName === n; }) && empty(p[n])) missing.push({ paramName: n }); });
      return missing;
    }

    // ---------- loading ----------
    var loading = 0;                    // loads the user is waiting for: the hourly refresh does not cut into one
    async function load(force, silent) {
      if (silent) return loading ? undefined : fetchNow(force, true);
      loading++;
      try { return await fetchNow(force, false); } finally { loading--; }
    }
    async function fetchNow(force, silent) {
      pending = false;
      if (force) slowRetries = 0;
      if (slowTimer) { clearTimeout(slowTimer); slowTimer = null; }
      var quiet = !!(silent && lastJson !== null && !isFrame);
      var my = ++seq;
      if (abort) abort.abort();
      abort = new AbortController();
      var p = eff();
      if (def.widgetId === "imf_portwatch_disruption_sankey_imf_obb" && !/^[1-9]\d*$/.test(p.event_id)) {
        clearFoot(); return message("info", "Select a disruption event to show its spillover. Latest is not used automatically.");
      }
      if (/^ustreasury_award(_info)?_us_treasury_obb$/.test(def.widgetId) && !p.award_id) {
        clearFoot(); return message("info", "Select a USAspending award ID for details.");
      }
      if (item._nocover && !newsListOn()) {
        drawTools(); clearFoot();
        return message("info", item._nocover.text, item._nocover.hint, "covered");
      }
      // a group that waits for a pick from another card (Bond, set by clicking a CUSIP): say how to pick, fetch nothing
      var waiting = (ctx.groupsOf ? ctx.groupsOf(item) : []).filter(function (g) { return (g.prompt || g.syncFrom) && empty(g.value); })[0];
      if (waiting) { drawTools(); clearFoot(); return message("info", waiting.prompt || "Select a matching " + waiting.name + " for this " + waiting.syncFrom + "."); }
      delete item._keyBlocked;
      if (item.needsKey) {                        // the dashboard builder knows this key is not set: say so without a doomed request
        item._keyBlocked = true;
        var kc = T.classifyError("Missing credential '" + item.needsKey + "'", 400, {
          source: srcName(), provider: provName(), hasFreeOnTab: ctx.hasFreeOnTab ? ctx.hasFreeOnTab(item) : false
        });
        var ksh = sibsHint(true);
        drawTools(); clearFoot();
        return message("info", kc.text, ksh ? kc.hint + " " + ksh : kc.hint, kc.cls);
      }
      var missing = missingParams(p);
      if (missing.length) {
        drawTools();
        if (item.compact) { item.compact = false; drawParams(); }
        var names = missing.map(function (x) { return x.label || pretty(x.paramName); });
        var urlOnly = missing.every(function (x) { return /url$/i.test(x.paramName); });
        return message("info", urlOnly ? "Pick a filing in a list on this tab to open it here." : "Enter " + names.join(" and ") + " to load this card.",
          urlOnly ? "Or paste an SEC document URL in the field above." : "Clicking a row with that value in another card on this tab also fills it.");
      }
      var endpoint = (/^https?:/.test(def.endpoint) ? "" : base) + def.endpoint;
      try {
        if (isFrame) {
          var unsup = T.frameUnsupported(def, p);
          if (unsup) { clearBody(); drawTools(); clearFoot(); return message("info", unsup.text, unsup.hint); }
          var frameSrc = endpoint + qs(p);
          // Cross-origin frame load events do not expose HTTP errors. Read the
          // award summary once and isolate its formatting script in an opaque origin.
          if (!T.DEMO && def.widgetId === "ustreasury_award_info_us_treasury_obb") {
            message("load", "Loading award summary…");
            var summary = await T.request(frameSrc, Object.assign(fetchOptions(force, abort.signal, silent),
              { timeout: T.requestTimeout(frameSrc, false) }));
            var html = await summary.text();
            if (my !== seq || !alive) return;
            if (!summary.ok) throw T.httpError(summary.status, html);
            clearBody();
            var frame = el("iframe", { title: def.name, sandbox: "allow-scripts allow-popups", referrerpolicy: "no-referrer" });
            frame.srcdoc = html;
            body.appendChild(frame);
            drawTools(); stamp();
            return;
          }
          if (ctx.backend.id === "x") {
            // a terminal view picks the document ({frame} or {message}); the frame then loads the backend's viewer directly,
            // since Firefox calls a redirected frame load cross-site and the backend's request guard refuses it
            message("load", "Loading…");
            var frameHeaders = Object.assign({ Accept: "application/json" }, fetchOptions(force, abort.signal, silent).headers);
            var fr = await T.request(frameSrc, { headers: frameHeaders, signal: abort.signal, timeout: T.requestTimeout(frameSrc, false) });
            var ftxt = await fr.text().catch(function () { return ""; }), fj = null;
            try { fj = JSON.parse(ftxt); } catch (fe) { /* not JSON */ }
            if (my !== seq || !alive) return;
            if (!fr.ok || !fj) throw T.httpError(fr.status, ftxt, fj ? null : "The terminal could not pick a document (HTTP " + fr.status + ").");
            lastEnvelope = fj;
            if (Array.isArray(fj.sources)) answerSources = fj.sources;
            var demoFrameOk = T.DEMO && /^\.\/demo\/frames\/[A-Za-z0-9._-]+\.html$/.test(fj.frame || "");
            if (!demoFrameOk && !/^http:\/\/(127\.0\.0\.1|localhost):\d+\/api\/v1\/sec\/filing_viewer_app\?/.test(fj.frame || "")) {
              clearBody(); drawTools(); stamp();
              return message("info", fj.message || "Nothing to show for this choice.");
            }
            frameSrc = fj.frame;
          }
          if (ctx.backend.id !== "x" && T.DEMO && typeof T.DEMO.resolveFrame === "function") {
            var demoFrame = T.DEMO.resolveFrame(frameSrc, def, p);
            if (!demoFrame) {
              clearBody(); drawTools(); clearFoot();
              return message("info", "Not included in this frozen preview.", "Interactive embedded frames run locally. Download Libre Terminal for live data across all 28 dashboards and any global ticker.");
            }
            frameSrc = demoFrame;
          }
          clearBody();
          // sandboxed: the embedded page (a backend tool or a provider widget) cannot navigate the terminal itself
          // a frame shows nothing until its page has loaded (the rotation graph stayed black for 30 s+, review C4): say so
          var waitMsg = el("span", null, "Loading…");
          var waitBox = el("div", { class: "msg center frame-wait" }, [el("div", { class: "spin" }), waitMsg]);
          var fr2 = el("iframe", { title: def.name, referrerpolicy: "no-referrer", sandbox: "allow-scripts allow-same-origin allow-popups allow-forms" });
          fr2.style.visibility = "hidden";
          // the SEC filing viewer is a white document page on another origin: shown inverted to the dark palette (review G1)
          if (/filing_viewer_app/.test(frameSrc) || (T.DEMO && lastEnvelope && lastEnvelope.dark_doc)) fr2.classList.add("dark-doc");
          frameTimer = setTimeout(function () {
            if (!alive || my !== seq || !waitBox.isConnected) return;
            waitMsg.textContent = "Still loading this chart — fetching upstream data…";
            if (!waitBox.querySelector("button")) waitBox.appendChild(el("button", { class: "btn", type: "button", onclick: function () { refresh(true); } }, "Reload"));
          }, 12000);
          // a cold backend build can take longer than the 45 s request timeout: keep the frame loading, only reword the hint
          frameHardTimer = setTimeout(function () {
            if (!alive || my !== seq || !waitBox.isConnected) return;
            waitMsg.textContent = "This view is taking unusually long. It still appears here when ready, or press Reload.";
          }, 60000);
          var expectedOrigin = null;
          try { expectedOrigin = new URL(frameSrc, window.location.href).origin; } catch (e) { expectedOrigin = base || window.location.origin; }
          if (expectedOrigin === "null") expectedOrigin = null;
          var onChartMsg = function (ev) {
            if (!ev || !ev.data || ev.data.type !== "openbb-chart-ready" || !fr2 || ev.source !== fr2.contentWindow) return;
            if (expectedOrigin && ev.origin !== expectedOrigin) return;
            if (frameTimer) { clearTimeout(frameTimer); frameTimer = null; }
            if (frameHardTimer) { clearTimeout(frameHardTimer); frameHardTimer = null; }
            if (waitBox.parentNode) waitBox.parentNode.removeChild(waitBox);
            fr2.style.visibility = "";
            window.removeEventListener("message", onChartMsg);
            if (chartMsgHandler === onChartMsg) chartMsgHandler = null;
          };
          chartMsgHandler = onChartMsg;
          window.addEventListener("message", onChartMsg);
          if (abort && abort.signal) {
            abort.signal.addEventListener("abort", function () {
              if (frameTimer) { clearTimeout(frameTimer); frameTimer = null; }
              if (frameHardTimer) { clearTimeout(frameHardTimer); frameHardTimer = null; }
              window.removeEventListener("message", onChartMsg);
              if (chartMsgHandler === onChartMsg) chartMsgHandler = null;
              try { fr2.src = "about:blank"; } catch (e) { /* ignore */ }
            }, { once: true });
          }
          fr2.addEventListener("load", function () {
            window.removeEventListener("message", onChartMsg);
            if (chartMsgHandler === onChartMsg) chartMsgHandler = null;
            if (!alive || my !== seq) return;
            if (expectedOrigin && T.discoveryFrame(def.widgetId)) fr2.contentWindow.postMessage("lt:select", expectedOrigin);
            if (frameTimer) { clearTimeout(frameTimer); frameTimer = null; }
            if (frameHardTimer) { clearTimeout(frameHardTimer); frameHardTimer = null; }
            if (waitBox.parentNode) waitBox.parentNode.removeChild(waitBox);
            fr2.style.visibility = "";
          });
          fr2.addEventListener("error", function () {
            window.removeEventListener("message", onChartMsg);
            if (chartMsgHandler === onChartMsg) chartMsgHandler = null;
            if (!alive || my !== seq) return;
            if (base && ctx.backendDown && ctx.backend) {
              T.request(base + "/", { mode: "no-cors", timeout: 5000 }).catch(function () { ctx.backendDown(ctx.backend.id); });
            }
            clearBody();
            body.appendChild(el("div", { class: "msg err center" }, [el("b", null, "Could not load"), el("span", null, "This view did not load."),
              el("button", { class: "btn", type: "button", onclick: function () { refresh(true); } }, "Retry")]));
          });
          fr2.src = frameSrc;
          body.appendChild(waitBox);
          body.appendChild(fr2);
          drawTools(); stamp();                         // frames too: sources and as-of in the footer
          return;
        }
        if (item.manual && !force) {
          // the dashboard marked this dataset as too heavy to fetch automatically
          clearBody(); clearFoot(); drawTools();
          var ask = el("div", { class: "msg center" }, [el("span", null, item.manual), el("button", { class: "btn", type: "button", onclick: function () { load(true); } }, "Load it")]);
          body.appendChild(ask);
          return;
        }
        if (!quiet) {
          message("load", "Loading…");
          loadTimer = setTimeout(function () {
            if (!alive || my !== seq) return;
            var sp = body.querySelector(".msg span");
            if (sp) sp.textContent = "Still loading — first build fetches from upstream…";
            loadTimer = setTimeout(function () {
              if (!alive || my !== seq) return;
              var sp2 = body.querySelector(".msg span");
              if (sp2) sp2.textContent = "Building in the background — slow datasets take a bit longer on first launch.";
            }, 10000);
          }, 5000);
        }
        if (isFiles) {
          var files;
          if (fileParam) {
            var sel = p[fileParam.paramName];
            // the document list depends on the other parameters (Bill ID): a pick made for another bill is dropped and
            // the new bill's first document opens (review B2: 119-hr-2306 kept showing BILLS-119hr1enr.pdf)
            var fileSig = JSON.stringify(Object.keys(p).filter(function (k) { return k !== fileParam.paramName; }).sort().map(function (k) { return [k, p[k]]; }));
            if (!empty(sel) && lastFileSig !== null && lastFileSig !== fileSig) { sel = null; delete live[fileParam.paramName]; }
            lastFileSig = fileSig;
            if (empty(sel)) {
              var opts = await optionsFetcher(fileParam)();
              if (my !== seq) return;
              // a source may list a placeholder with no document ("No text available for this amendment currently.",
              // value null): say it instead of sending a null URL (review B2: HTTP 422)
              var real = opts.filter(function (o) { return o && o.value != null && o.value !== ""; });
              if (!real.length) return message("info", (opts[0] && opts[0].label) || "No documents available for these settings.");
              sel = [real[0].value];
              live[fileParam.paramName] = sel;
              drawParams();
            }
            var selList = (Array.isArray(sel) ? sel : [sel]).filter(function (v) { return v != null && v !== ""; });
            if (!selList.length) return message("info", "No documents available for these settings.");
            if (def.widgetId === "uscongress_bill_text_congress_gov_obb" &&
                !selList.every(function (url) { return T.billDocument(p.bill_id, url); }))
              return message("info", "No verified PDF for this bill ID.");
            var bodyObj = {}; bodyObj[fileParam.paramName] = selList;
            var ft = await postText(endpoint, bodyObj, abort.signal);
            if (!ft) throw new Error("The source returned nothing for this document. It may have moved; try another one from the list.");
            files = JSON.parse(ft);
          } else {
            files = await getJSON(endpoint + qs(p), force, abort.signal, silent);
          }
          if (my !== seq) return;
          slowRetries = 0; hourly = "";
          clearBody(); renderFiles(files); drawTools();
          return;
        }
        var list = def.symbolList && T.lists && T.lists.request(def, item, p);
        if (def.widgetId === SCATTER && (scatterList || p.symbols)) {
          var sample = scatterList ? watchlistSymbols().join(",") : String(p.symbols);
          if (!sample.trim()) {
            drawTools(); return message("info", "Choose a list of 2 to 20 equity tickers.");
          }
          list = { url: "/api/list-view/market_scatter", body: { symbols: sample, x: p.x, y: p.y } };
        }
        if (newsListOn()) {
          newsAsked = newsSymbols();
          if (!newsAsked) { drawTools(); clearFoot(); return message("info", "This watchlist has no symbols yet.", "Add some in the watchlist editor, or choose another list above."); }
          var monitor = p.mode === "monitor";            // as on the card itself, the feeds choice belongs to the monitor
          list = { url: "/api/list-view/news", body: { symbols: newsAsked, mode: monitor ? "monitor" : "top", feeds: monitor ? String(p.feeds || "all") : "all",
            hours: empty(p.hours) ? "" : String(p.hours) } };
        }
        var json = list ? await getJSON(list.url, force, abort.signal, silent, list.body)
          : await getJSON(endpoint + qs(p), force, abort.signal, silent);
        if (my !== seq || !alive) return;
        hourly = "";
        // The hourly refresh never touches a page with words on it: the list of calls, the notes and the footer say what is new.
        // A page without words has none to lose, and is drawn again when there is something else to show.
        var unchanged = false;
        if (quiet && reader && lastJson && lastJson.call) {
          var got = json || {}, now = got.call || {}, was = lastJson.call, told = !!(got.results || []).length;
          var later = now.key && now.key !== was.key && twoCalls(was.key, now.key, got) ? daysApart(was.key, now.key) : null;     // null: the same call
          var reads = JSON.stringify(got.results) === JSON.stringify(lastJson.results);
          unchanged = reads && JSON.stringify(got.call) === JSON.stringify(was);
          if (!reader.empty && (!told || later < -3)) hourly = STALE;             // no words, or only those of an earlier report
          else if (later === null ? newerThanPick(got) : !reader.empty && later > 3) hourly = "Another call can be read now: \u21bb opens it";
          else if (later === null ? newInList(got, was.key) : !reader.empty) hourly = "Another call can be read now: choose it in the list";
          else if (!reader.empty && !reads && (now.from !== "archive" || was.from === "archive")) hourly = "A revised text of this call can be read now: \u21bb opens it";
          if ((told || unchanged) && hourly !== STALE) { reader.setCalls(got, later === null); lists = got; }     // a source that is down does not take a call off the list
          if (!reader.empty && !unchanged) {
            if (/^Another call/.test(hourly)) {          // what the page says of a call that had no text (transcripts.py) is over
              lastJson.notes = (lastJson.notes || []).filter(function (n) { return !/^(The newest call, |Yahoo Finance lists another call of )/.test(n); });
              reader.setNotes(lastJson);
            }
            return stamp(stampInfo);
          }
        }
        lastJson = json; lastEnvelope = json && typeof json === "object" && !Array.isArray(json) ? json : null;
        if (json && Array.isArray(json.sources)) answerSources = json.sources;
        else if (ctx.backend.id !== "x") answerSources = null;      // the named source answers again
        paintSource();
        if (def.strip) drawStrip();
        failed = false;
        slowRetries = 0;
        if (ctx.backend.id === "x" && json && Array.isArray(json.results)) json.results.forEach(function (r) { if (r && r.symbol && r.name) T.sec.learn(r.symbol, r.name); });   // names for recent tickers
        if (json == null) { drawTools(); clearFoot(); return message("info", noData(), sibsHint()); }
        if (unchanged) { reader.setNotes(json); return stamp(stampInfo); }
        if (def.reader === "transcript" && !quiet) known = json.quarters || [];
        if (def.reader === "transcript" && !quiet && pickOver(json)) return refresh(force);
        renderData();
      } catch (e) {
        if (e && e.name === "AbortError") return;
        if (my !== seq || !alive) return;
        if (!quiet && e && Array.isArray(e.sources) && e.sources.length) { answerSources = e.sources; paintSource(); }
        var msg = e && e.message || String(e);
        if (quiet) {
          hourly = STALE;
          return stamp(stampInfo);
        }
        if (def.widgetId === "ustreasury_award_info_us_treasury_obb" && e.status === 400) {
          clearFoot(); return message("info", "USAspending rejected this award summary (400).", "Use Award detail for the same ID or pick another award.");
        }
        if (msg === "TOO_LARGE") {
          clearFoot(); drawTools();
          if (item.compact) { item.compact = false; drawParams(); }
          return message("info", "This result is very large (" + Math.round(e.size / 1e6) + " MB).", "Narrow it with the filters above, or press ↻ to load all of it anyway.");
        }
        lastJson = null; lastEnvelope = null;
        if (def.strip) drawStrip();
        clearFoot(); drawTools();
        var backendGone = e && e.backendDown;
        if (!backendGone && /Failed to fetch|NetworkError|Load failed/i.test(msg)) {
          var up = await T.request(base + "/", { mode: "no-cors", timeout: 5000 }).then(function () { return true; }, function () { return false; });
          if (my !== seq || !alive) return;
          backendGone = !up;
          if (up) msg = "upstream failed: the source did not answer (Bad Gateway)";
        }
        if (backendGone) {
          failed = true;
          if (ctx.backendDown) ctx.backendDown(ctx.backend.id);
          return message("info", "The data backend is restarting.", "This card reloads by itself as soon as it is back (usually within a minute).");
        }
        var cctx = {
          userMessage: !!(e && e.userMessage), source: srcName(), provider: provName(),
          hasFreeOnTab: ctx.hasFreeOnTab ? ctx.hasFreeOnTab(item) : false,
          symbol: def.params.some(function (p) { return p.paramName === "symbol"; }) ? String(eff().symbol || "").toUpperCase().split(",")[0] : null,
          param: function (n) { var np = def.params.filter(function (x) { return x.paramName === n; })[0]; return np ? (np.label || pretty(n)) : pretty(n); }
        };
        // the terminal's own views name the kind; only raw backend answers are still read by T.classifyError
        var c = e && e.errorKind ? T.classifyKind(e.errorKind, msg, cctx, e) : T.classifyError(msg, e && e.status, cctx);
        failed = true;
        if (c.cls === "slow" && slowRetries < T.SLOW_RETRY_DELAYS.length) {
          var delayS = T.SLOW_RETRY_DELAYS[slowRetries++];
          message("load", c.text || "This dataset is still building in the background.", T.slowRetryMessage(delayS));
          slowTimer = setTimeout(function () {
            slowTimer = null;
            if (alive && my === seq) load(false);
          }, delayS * 1000);
          return;
        }
        if (c.cls === "key" || c.cls === "paid") item._keyBlocked = true;
        if (c.cls === "input" && c.param && item.compact) { item.compact = false; drawParams(); }
        if (c.cls === "bug") reportBug(c);
        var sh = (c.cls === "covered" || c.cls === "upstream" || c.cls === "paid" || c.cls === "key") ? sibsHint(c.cls === "paid" || c.cls === "key") : null;
        message(c.kind, c.text, sh ? (c.hint || "") + " " + sh : c.hint, c.cls);
        if (def.reader === "transcript") {
          body.firstChild.appendChild(T.transcriptLinks(eff().symbol));
          // the picker went with the answer: a remembered pick that cannot be read must not hold the card
          if (item.call && eff().report === item.call.call) body.firstChild.appendChild(el("button", { class: "btn", type: "button", onclick: function () { pref("call", null); refresh(false); } }, "Back to the call of the tab"));
        }
      }
    }
    function measure() {
      var r = node.getBoundingClientRect(), s = ctx.scroller.getBoundingClientRect();
      // terminal views (/x/) answer from the server's warmed cache, so they load a screen ahead; data services, 300 px ahead
      var ahead = ctx.backend && ctx.backend.id === "x" ? 900 : 300;
      visible = node.classList.contains("max") || (r.width > 0 && r.bottom > s.top - ahead && r.top < s.bottom + ahead);
    }
    // A forced reload of a card that is off screen waits until it is near the viewport, and then still bypasses the
    // memory and browser caches for this card only (other cards keep their cached answers).
    var pendingForce = false;
    function refresh(force) {
      if (!alive) return;
      measure();
      if (!visible) {
        if (node.isConnected && (item.needsKey || item.manual || missingParams(eff()).length)) return load(false);
        pending = true;
        if (force) { pendingForce = true; dropCached((/^https?:/.test(def.endpoint) ? "" : base) + def.endpoint + qs(eff())); }
        return;
      }
      pendingForce = false;
      return load(force);
    }

    // Lazy loading: only fetch once the card is near the viewport (checked by the app on layout / scroll).
    // Responsive boards (review P4 / 1440 px): step columns down across width tiers so boards avoid sideways scroll.
    T.boardTier = T.boardTier || function (w) { return !w || w >= 920 ? 0 : w >= 640 ? 1 : w >= 460 ? 2 : 3; };
    var narrowNow = false, slimTier = 0;
    function checkNarrow() {
      var w = node.getBoundingClientRect().width, n = w > 0 && w < 480, st = T.boardTier(w);
      node.classList.toggle("xs", w > 0 && w < 380);
      if (st !== slimTier) {
        slimTier = st;
        node.classList.toggle("slim", st >= 1);
        if (tv && tv.setNarrow) tv.setNarrow(st);
      }
      if (n === narrowNow) return;
      narrowNow = n;
      node.classList.toggle("narrow", n);
      drawTools();
    }
    var needPlotResize = false;
    function check() {
      if (!alive) return;
      checkNarrow();
      measure();
      if (visible && needPlotResize && plotNode && window.Plotly && plotNode.data) {
        try { window.Plotly.Plots.resize(plotNode); needPlotResize = false; } catch (e) { /* ignore */ }
      }
      if ((visible || item.needsKey || item.manual) && pending) { var f = pendingForce; pendingForce = false; load(f); }
    }
    var ro = new ResizeObserver(T.debounce(function () {
      if (!alive) return;
      checkNarrow();
      if (plotNode && window.Plotly && plotNode.data) {
        var br = body.getBoundingClientRect();
        if (br.width > 0 && br.height > 0) {
          try { window.Plotly.Plots.resize(plotNode); needPlotResize = false; } catch (e) { /* ignore */ }
        } else {
          needPlotResize = true;
        }
      }
    }, 120));
    ro.observe(body);
    if (typeof def.refetchInterval === "number" && def.refetchInterval >= 30000) timer = setInterval(function () { if (visible && !document.hidden) load(true, true); }, def.refetchInterval);

    // A hidden card may defer load() indefinitely. Retire the old request and
    // response immediately so a late completion cannot repaint the new entity.
    function invalidate() {
      ++seq;
      if (abort) { abort.abort(); abort = null; }
      if (slowTimer) { clearTimeout(slowTimer); slowTimer = null; }
      slowRetries = 0;
      lastJson = lastEnvelope = answerSources = null;
      clearFoot();
      message("load", "Waiting…");
    }
    function clearLive(changedParam, filingsOnly) {
      if (filingsOnly && !own(live, "url") && !own(live, "document_url")) return false;
      var had = Object.keys(live).length > 0;
      live = {};
      filterVal = "";
      if (def.type !== "newsfeed") wlFilter = false;
      if (clearDepParams(changedParam, "live")) had = true;
      if (had || changedParam) invalidate();
      drawParams(); paintTitle(); paintSource();
      return had;
    }

    def.params.forEach(function (p) { anchors(p.paramName).forEach(function (a) { moved(a); }); });
    drawParams(); drawTools(); paintTitle(); paintSource();
    message("load", "Loads when scrolled into view…");

    return {
      node: node, head: head, resize: rz, item: item, def: def, isFrame: isFrame,
      refresh: refresh,
      listsChanged: listsChanged,
      rerender: function () { if (alive && lastJson !== null && !isFrame) renderData(); else if (alive) refresh(false); },
      ownsFrame: function (win, origin) {
        var fr = body.querySelector("iframe");
        return !!(alive && win && fr && fr.contentWindow === win && (!origin || new URL(fr.src, location.href).origin === origin));
      },
      check: check,
      /** Reload only if the last attempt failed (used when a backend comes back). */
      retryIfFailed: function () { if (failed && alive) { failed = false; pending = true; check(); } },
      backend: ctx.backend.id,
      redrawParams: function (changedParam) {      // the dashboard ticker changed: row picks no longer apply
        slowRetries = 0;
        clearLive(changedParam);             // saved picks of the old ticker are masked in eff(), the layout is not edited
      },
      clearLive: clearLive,
      liveParams: function () { return Object.assign({}, live); },
      effParams: function () { return eff(); },    // the parameters the next request sends (checks read them)
      hasParam: function (name) {
        return def.params.some(function (p) {
          if (p.paramName !== name) return false;
          if (p === fileParam || (p.roles && p.roles.indexOf("fileSelector") >= 0)) return def.widgetId === "tmx_equity_filings_viewer_obb" && name === "url";
          return true;
        });
      },
      /** A row clicked on another card sets this parameter for now (not saved in the layout). */
      chartSeries: function (symbol, category) {
        if (category) live.category = category;
        pref("view", "chart");
        this.setParamValue("symbol", symbol);
        node.scrollIntoView({ block: "center" });
      },
      setParamValue: function (name, value) {
        var pd = def.params.filter(function (p) { return p.paramName === name; })[0];
        if (!same(cur(name), value)) clearDepParams(name, "live");
        invalidate();
        live[name] = pd && pd.multiSelect === true && !Array.isArray(value) ? [value] : value;
        drawParams(); paintTitle(); paintSource();
        if ((isFrame || isFiles) && node.isConnected) load(false); else refresh(false);
      },
      destroy: function () { alive = false; ++seq; if (abort) abort.abort(); ro.disconnect(); if (timer) clearInterval(timer); clearBody(); }
    };
  };

  /**
   * A card whose definition is not available: its backend is down or restarting (it comes back by itself), or the
   * running backends no longer offer that function. Never shows the raw widget id as a title.
   */
  T.missingWidget = function (item, onRemove, backend) {
    var down = backend && backend.up !== true;
    var name = item.title || item.name || String(item.widgetId || "Card").replace(/_(obb|custom_obb)$/, "").replace(/_/g, " ").replace(/^\w/, function (c) { return c.toUpperCase(); });
    var node = el("div", { class: "w" });
    if (item.uid) node.dataset.uid = String(item.uid);
    var head = el("div", { class: "w-head" }, [el("span", { class: "w-title", title: name }, name), el("span", { class: "w-sub" }, down ? "waiting for the data backend" : ""),
      el("div", { class: "w-tools" }, el("button", { class: "icon-btn", type: "button", title: "Remove from dashboard", onclick: onRemove }, "✕"))]);
    node.appendChild(head);
    var stopped = down && (backend.service === "stopped" || backend.service === "not started");
    var msg = (!backend && item.backend === "v4")
      ? el("div", { class: "msg center" }, [el("span", null, "This card uses the optional legacy V4 backend."), el("div", { class: "hint" }, "Start with Start.cmd --with-v4 (after Install.cmd --with-v4), or remove the card with ✕.")])
      : stopped
      ? el("div", { class: "msg center" }, [el("span", null, backend.name + (backend.service === "stopped" ? " has stopped (it crashed repeatedly)." : " is not running.")), el("div", { class: "hint" }, "Start the terminal again with Start.cmd (or start.sh), then reload this page.")])
      : down
      ? el("div", { class: "msg center" }, [el("div", { class: "spin" }), el("span", null, "The data backend is starting or restarting."), el("div", { class: "hint" }, "This card loads by itself as soon as it is back (usually within a minute).")])
      : el("div", { class: "msg center" }, [el("span", null, "This data function is not offered by the running backends any more."), el("div", { class: "hint" }, "Remove the card with ✕, or reset the tab from the ⋯ menu.")]);
    node.appendChild(el("div", { class: "w-body" }, msg));
    var rz = el("div", { class: "w-resize" }); node.appendChild(rz);
    return { node: node, head: head, resize: rz, item: item, def: null, missing: true, isFrame: false, backend: item.backend, refresh: function () {}, check: function () {}, retryIfFailed: function () {},
      redrawParams: function () {}, hasParam: function () { return false; }, setParamValue: function () {}, destroy: function () {} };
  };
})(window.T);
