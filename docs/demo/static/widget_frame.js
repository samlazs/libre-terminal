/* Card chrome, messages and source details. The renderer owns the current response and table. */
(function (T) {
  "use strict";
  var el = T.el;

  /** Key-looking values out of any text (the backends redact too; this is the last line of defence). */
  var SECRET_RX = /((?:^|[^a-z0-9])["']?(?:[a-z0-9]+[_-])*(?:api[_-]?key|apikey|api[_-]?token|access[_-]?token|auth[_-]?token|app[_-]?token|token|key|secret|client[_-]?secret|password|passwd|pwd)["']?\s*[=:]\s*["']?)(?!REDACTED)[^\s&"',;}\]<>)]{3,}/gi;
  T.redact = function (s) { return String(s == null ? "" : s).replace(SECRET_RX, "$1REDACTED"); };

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
      if (PAID_ONLY[prov]) return { cls: "key", kind: "info", key: keyHit[1], keyName: PAID_ONLY[prov], text: "Needs a paid " + PAID_ONLY[prov] + " subscription.", hint: "If you have a " + PAID_ONLY[prov] + " key, add it in Settings › Keys." + tabNote };
      // only mention other cards on the tab when another keyless card actually exists on it (review E1)
      return { cls: "key", kind: "info", key: keyHit[1], keyName: nm, text: "Needs the free " + nm + " key.", hint: "Add it in Settings › Keys." + tabNote };
    }
    if (/\b402\b|Payment Required|Premium Query Parameter|Restricted Endpoint|Special Endpoint|Legacy Endpoint|current subscription|upgrade your plan|not available under your (current )?(plan|subscription)/i.test(m))
      return { cls: "paid", kind: "info", text: "Needs a paid " + src + " plan.", hint: "The free " + src + " plan does not include this data." + (ctx.hasFreeOnTab ? " Other cards on this tab work without a paid plan." : "") };
    if (/\b429\b|Too Many Requests|rate.?limit|exceeded your rate|temporarily blocked/i.test(m)) {
      var secs = /~(\d+)\s*s\b/.exec(m), wait;
      if (secs) { secs = +secs[1]; wait = secs < 90 ? secs + " seconds" : Math.ceil(secs / 60) + " minutes"; }
      else wait = (/OECD/i.test(m + src) ? 10 : 2) + " minutes";
      return { cls: "ratelimit", kind: "info", text: src + " is limiting how often it can be asked right now.", hint: "Try again in about " + wait + " (press Reload)." };
    }
    if (/\b40[13]\b|Unauthorized|Forbidden|Invalid API key|invalid credentials|Access denied/i.test(m))
      return { cls: "denied", kind: "info", key: KEY_NAMES[ctx.provider] ? ctx.provider + "_api_key" : null, keyName: KEY_NAMES[ctx.provider], text: src + " refused the request (access denied).",
        hint: KEY_NAMES[ctx.provider] ? "The " + KEY_NAMES[ctx.provider] + " key may be wrong or no longer valid. Settings › Keys can check it." : "The source blocks this kind of request at the moment. Try again later." };
    var req = /^(?:Error: )?(\w[\w ]*?) is a required field/i.exec(m);
    if (req) return { cls: "input", kind: "info", text: "Enter " + req[1] + " to load this card.", hint: null, param: null };
    if (/Invalid URL\..*HTM or HTML/i.test(m))
      return { cls: "input", kind: "info", text: "Open HTML only reads .htm/.html filings.", hint: "This filing is XML or another format — view it in Filing Viewer or pick a .htm document in Filing Headers.", param: "url" };
    if (/\b[45]\d\d (Client|Server) Error|HTTP Error [45]\d\d|status code [45]\d\d/i.test(m) && !/\b40[13]\b|Unauthorized|Forbidden/i.test(m))
      return { cls: "upstream", kind: "info", text: src + " is not answering properly right now (its server returned an error).", hint: "The problem is at the source, not in your settings. Try again later (press Reload)." };
    var need = /^(\w+): Field required/.exec(m) || /validation errors? for \w+\s+(\w+)\s+Field required/.exec(m) || /"loc":\s*\[[^\]]*"(\w+)"\][^}]*"type":\s*"missing"/.exec(m);
    if (need || /^Please (enter|select|provide)|^Provide |is required\.?$|must be provided|^Set \w/i.test(m)) {
      var label = need ? ((ctx.param && ctx.param(need[1])) || String(need[1]).replace(/_/g, " ")) : null;
      return { cls: "input", kind: "info", text: label ? "Enter " + label + " to load this card." : m.replace(/\s*\(.*$/, "").slice(0, 160), hint: null, param: need ? need[1] : null };
    }
    if (/slow to answer the first request|keeps loading in the background/i.test(m))
      return { cls: "slow", kind: "info", text: src + " is slow to answer the first request for this dataset.", hint: "It keeps loading in the background; press Reload in a minute." };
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
      return { cls: "upstream", kind: "info", text: src + " is not answering properly right now.", hint: "The problem is at the source, not in your settings. Try again later (press Reload)." };
    if (ctx.userMessage)            // the terminal's own views explain themselves; only URLs are taken out
      return { cls: "message", kind: "info", text: m.replace(/\s*\(?https?:\/\/[^\s)]+\)?/g, "").slice(0, 300), hint: null };
    var ref = T.errorRef(m);
    return { cls: "bug", kind: "err", text: "This card failed inside the terminal (ref " + ref + ").", hint: "Press Reload to retry. The details are written to local/logs/ui.log under that reference.", ref: ref, detail: m };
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
    if (/Missing credential '\w+'/.test(String(msg))) return T.classifyError(msg, 400, ctx);       // whatever kind the view calls it: the way to the key is the answer
    var src = ctx.source || "The source", clean = T.cleanMessage(msg), atSource = "The problem is at the source, not in your settings. Try again later (press Reload).";
    if (kind === "input") return { cls: "input", kind: "info", text: clean || "Choose the missing setting to load this card.", hint: null, param: null };
    if (kind === "not_covered") return { cls: "covered", kind: "info", text: clean || ("Not covered" + (ctx.symbol ? " for " + ctx.symbol : "") + " by " + src + "."), hint: "Try another symbol." };
    if (kind === "demo_unavailable") return { cls: "demo", kind: "info", text: clean || "Not included in this frozen preview.", hint: "Download Libre Terminal locally for live data across all 28 dashboards and any global ticker." };
    if (kind === "rate_limited") return { cls: "ratelimit", kind: "info", text: src + " is limiting how often it can be asked right now.", hint: "Try again in about " + waitText(info.retryAfter, /OECD/i.test(String(msg) + src) ? 10 : 2) + " (press Reload)." };
    if (kind === "timeout") {
      if (/^The data service is starting/.test(clean)) return { cls: "slow", kind: "info", text: "The data service is starting.", hint: "This card loads by itself as soon as it is ready." };
      if (/keeps loading in the background/i.test(String(msg))) return { cls: "slow", kind: "info", text: src + " is slow to answer the first request for this dataset.", hint: "It keeps loading in the background; press Reload in a minute." };
      return { cls: "upstream", kind: "info", text: src + " did not answer in time.", hint: atSource };
    }
    if (kind === "unavailable") {   // the server's own words (data services starting or restarting) when it marks them for the user
      var said = info && info.userMessage === true && clean;
      return { cls: "upstream", kind: "info", text: said || "The terminal is busy or restarting.", hint: said ? null : "Press Reload in a moment." };
    }
    if (kind === "upstream") {
      var own = ctx.userMessage && clean && !/not reachable|did not answer|answered with|^HTTP \d{3}\b|not answering/i.test(clean);
      return { cls: own ? "message" : "upstream", kind: "info", text: own ? clean : src + " is not answering properly right now.", hint: own ? null : atSource };
    }
    var ref = (/\(ref (\w+)/.exec(String(msg)) || [])[1] || T.errorRef(msg);
    return { cls: "bug", kind: "err", text: "This card failed inside the terminal (ref " + ref + ").", hint: "Press Reload to retry. The details are written to local/logs/ui.log under that reference.", ref: ref, detail: String(msg) };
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
    if (str(lj.fallback)) items.push({ mark: "⚠", text: lj.fallback, warn: true });
    if (str(lj.truncated)) items.push({ mark: "⚠", text: lj.truncated, warn: true });
    // the envelope's notes and status (core/contract.py), drawn generically: a view that adds a note needs no change here
    var said = [lj.stale, lj.cached, lj.fallback, lj.truncated, lj.delayed].filter(str);
    var extra = (Array.isArray(lj.notes) ? lj.notes : []).filter(function (n) { return str(n) && said.indexOf(n) < 0; });
    // a partial or substituted answer explains itself in its notes: those are warnings, not calm notes
    var degraded = lj.status === "partial" || lj.status === "fallback";
    extra.forEach(function (n) { items.push({ mark: degraded ? "⚠" : "ⓘ", text: n, warn: degraded }); });
    if ((lj.status === "partial" || lj.status === "fallback") && !extra.length && !str(lj.fallback))
      items.push({ mark: "⚠", text: lj.status === "partial" ? "partial answer" : "substitute source", warn: true,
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
      foot.appendChild(el("span", { class: (warns.length ? "stale-note foot-warn" : "info-note foot-grow"), title: items[0].tip || items[0].text }, T.signs(items[0].mark + " " + items[0].text)));
    } else if (warns.length) {
      // a warning stays readable (stale, partial, capped): the first one in words, the rest counted
      foot.appendChild(el("span", { class: "stale-note foot-warn", title: tipAll }, T.signs("⚠ " + warns[0].text)));
      foot.appendChild(el("button", { type: "button", tabindex: "-1", class: "notes-chip warn", title: tipAll }, "+" + (items.length - 1)));
    } else if (items.length) {
      foot.appendChild(el("button", { type: "button", tabindex: "-1", class: "notes-chip", title: tipAll }, T.signs("ⓘ " + items.length + " notes")));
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
    function line(mark, text, cls) { return el("div", { class: "notes-item" + (cls ? " " + cls : "") }, [el("span", { class: "notes-mark" }, T.signs(mark)), el("span", null, T.signs(text))]); }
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

  T.widgetFrame = function (card) {
    var { item, def, ctx, eff, own, newsListOn,
      empty, changeChart, clearBody, nonUSNote, SCATTER, receivedAt,
      pickList, drawParams, invalidate, refresh, FUNDAMENTAL, cur,
      renderData, columnPicker, exportItems, stripParams, pdef, facts } = card;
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
        return T.selection.entity(n) && (own(card.live, n) || ctx.groupOf(item, n)) &&
          n !== def.titleParam && !(item.titleParam && item.titleParam.param === n);
      });
      if (newsListOn()) t += " · my list";
      if (identity && !newsListOn()) {                 // a list's news is not about the dashboard's symbol
        var value = eff()[identity.paramName];
        if (!empty(value) && identity.paramName === "country") {                 // "United States", not the code the sources take
          value = String(value).split(",").map(function (c) {
            var o = (identity.options || []).filter(function (x) { return String(x.value) === c; })[0];
            return o && o.label && o.label !== c ? o.label : T.placeName(c);
          }).join(", ");
        }
        else if (!empty(value)) value = T.idLabel(identity.paramName, value);
        if (!empty(value) && t.indexOf(String(value)) < 0) t += " · " + value;
      }
      if (card.live.symbol && /^economy_(fred_series_fred|survey_bls_series_bls)_obb$/.test(def.widgetId))
        t = (/bls/.test(def.widgetId) ? "BLS" : "FRED") + " · " + card.live.symbol;
      if (T.bankReport(def.widgetId) && card.live.rssd_id) t += " · FDIC-insured bank RSSD " + card.live.rssd_id;
      title.textContent = t;
    }
    // Where the data comes from: the answer's own "sources" (terminal views), else the widget definition. Before the first
    // answer a terminal view shows the hint the dashboard stored for it (item.src), never a list of every possible source.
    var answerSources = null;
    function sources() { return answerSources && answerSources.length ? answerSources : expectedSources(); }
    /** The sources of this card before it has an answer. */
    function expectedSources() {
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
      sub.appendChild(document.createTextNode((card.narrowNow ? T.shortSource(lab) : lab) || "…"));
      if (alts.length > 1) sub.appendChild(el("span", { class: "dd" }, T.icon("down")));
      sub.classList.toggle("has-alt", alts.length > 1);
      sub.title = alts.length > 1 ? "Data source: " + (lab || "loading") + ". Click to switch source (" + alts.length + " available) or see the series used." : "Data source: " + (lab || "loading") + ". Click for details and links.";
    }
    function openSources() {
      var alts = ctx.alternatives ? ctx.alternatives(item, def, eff()) : [];
      var box = el("div", { class: "src-pop" });
      if (alts.length > 1) {
        box.appendChild(el("div", { class: "src-h" }, "Source for this card"));
        alts.forEach(function (a) {
          var row = el("div", { class: "opt" + (a.current ? " sel" : "") + (a.dim ? " dim" : ""), title: a.note || a.label }, [el("span", { class: "ck" }, a.current ? T.icon("check") : null), el("span", { class: "nm" }, a.label), a.note ? el("span", { class: "nt" }, a.note) : null]);
          row.addEventListener("mousedown", function (e) {
            e.preventDefault(); T.closePop();
            if (a.current) return;
            if (card.research && a.value.indexOf("param:") === 0) changeChart("source", a.value.slice(6));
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
    var alone = T.S && T.S.solo === item.uid;                  // this card has a window for itself
    if (ctx.initialPlace && ctx.initialPlace.max && !alone) node.classList.add("max");
    function toggleMax() { if (alone) return; node.classList.toggle("max"); drawTools(); ctx.relayout(); }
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
    /** The choices of a card stand beside its name where title, source, choices and tools fit in one row: both rows of them, or the first alone. */
    function placeChoices() {
      var at = document.activeElement;
      var need = 40 + title.scrollWidth + tools.offsetWidth, f = tools.querySelector(".w-filter"), r = document.createRange();
      if (f) need += Math.max(0, 104 - f.offsetWidth);                       // an opened row filter must not push the choices about
      r.selectNodeContents(sub); need += r.getBoundingClientRect().width;
      var fits = [strip, pbar].map(function (row) {
        [].forEach.call(row.children, function (k) { need += k.offsetWidth ? k.offsetWidth + 8 : 0; });
        return !card.narrowNow && need <= head.clientWidth;
      });
      if (fits[0] === (strip.parentNode === head) && fits[1] === (pbar.parentNode === head)) return;
      var had = strip.contains(at) || pbar.contains(at) ? at : null;
      if (had && had.matches("input[type=text], input:not([type])")) { had.addEventListener("blur", placeChoices, { once: true }); return; }      // not under a hand that types
      [strip, pbar].forEach(function (row, i) {
        if (fits[i] === (row.parentNode === head)) return;                      // the row that stays where it is keeps what is open in it
        if (fits[i]) head.insertBefore(row, tools); else node.insertBefore(row, row === strip && pbar.parentNode === node ? pbar : newsBar || body);
      });
      if (had) had.focus({ preventScroll: true });
    }
    var seating = 0;
    /** Right after what runs now (it changes what is observed), without waiting for a frame: a page out of sight gets none. */
    function seatSoon() { clearTimeout(seating); seating = setTimeout(placeChoices, 0); }
    var seat = new ResizeObserver(seatSoon), filled = new MutationObserver(seatSoon);
    [strip, pbar, tools].forEach(function (n) { filled.observe(n, { childList: true }); });
    [head, strip, pbar, title, tools].forEach(function (n) { seat.observe(n); });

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
      if (hint) m.appendChild(el("div", { class: "hint" }, typeof hint === "string" ? T.signs(hint) : hint));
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
      } catch (e) { }  // lt-allow: reporting is best effort
    }
    /** Says which source answered empty (P4: a blank copper curve read as a fault here, not "Yahoo has no copper curve"). */
    function noData() {
      if (card.lastJson && typeof card.lastJson.empty === "string" && card.lastJson.empty) return card.lastJson.empty;         // the view says in its own words why it is empty
      if (def.widgetId === "economy_shipping_port_info_imf_obb") return "IMF PortWatch returned no port records. Check country or continent and retry. Empty coverage does not mean zero traffic.";
      if (def.widgetId === "imf_portwatch_disruption_sankey_imf_obb") return "No spillover edges for event " + eff().event_id + ".";
      if (ctx.backend.id === "x" && card.lastJson && Array.isArray(card.lastJson.results) && !card.lastJson.results.length) {     // the view says why it is empty
        if (/^No /.test(card.lastJson.as_of_na || "")) return card.lastJson.as_of_na;
        if (Array.isArray(card.lastJson.notes) && typeof card.lastJson.notes[0] === "string") return card.lastJson.notes[0];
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
      var env = card.lastEnvelope || card.lastJson;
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

    // ---------- tools ----------
    /** name: its words, or with an icon alone its name for a screen reader. */
    function tool(name, tip, fn, on, icon, words) {
      return el("button", { class: "icon-btn" + (on ? " on" : ""), type: "button", icon: icon, title: tip, "aria-label": icon && !words ? name : null, onclick: fn }, icon && !words ? null : name);
    }
    /** Flip, chart/table and the settings bar: a view preference of this card (state.cardview), not a layout edit. */
    function pref(k, v) { if (ctx.setPref) ctx.setPref(item, k, v); else { item[k] = v; ctx.onChange(); } }
    function watchlistSymbols() {
      var l = T.lists && T.lists.current ? T.lists.current(item) : null;
      return l && Array.isArray(l.symbols) ? l.symbols : [];
    }
    /** The buttons of the header, drawn again without taking the focus from the one in use. */
    function drawTools() {
      var f = tools.querySelector(".w-filter"), typing = f && document.activeElement === f, at = typing ? f.selectionStart : 0, to = typing ? f.selectionEnd : 0;
      T.keepFocus(tools, paintTools, typing ? function () { var n = tools.querySelector(".w-filter"); if (n) { n.focus({ preventScroll: true }); n.setSelectionRange(at, to); } return null; } : null);
    }
    var filterSoon = T.debounce(function () { if (card.tv) card.tv.setFilter(card.filterVal); }, 180);
    var moreItems = [], headButtons = [];
    /** A narrow header keeps Reload and "⋯" in view: what does not fit beside the title goes into the "⋯" menu. */
    function fitTools() {
      moreItems = [];
      headButtons.forEach(function (b) { b.classList.remove("hidden"); });
      var head = tools.parentNode, name = head && head.querySelector(".w-title");
      if (!card.narrowNow || !head) return;
      headButtons.forEach(function (b) {
        if (head.scrollWidth <= head.clientWidth && name.scrollWidth <= name.clientWidth) return;      // the name of a card is worth more than its second-rank tools
        b.classList.add("hidden");
        if (!b.classList.contains("w-ai-tag")) moreItems.push({ label: b.textContent || b.getAttribute("aria-label"), onClick: function () { b.click(); } });
      });
    }
    function paintTools() {
      tools.textContent = "";
      var isTable = def.type === "table" || (def.type === "chart" && item.view === "table");
      if (card.tv && isTable && item.view !== "chart" && !item.compact) {
        var f = el("input", { type: "search", class: "w-filter", placeholder: "Filter rows…", "aria-label": "Filter rows", title: "Filter rows", value: card.filterVal, oninput: function () { card.filterVal = f.value; filterSoon(); } });      // known at once, so a table that comes meanwhile has it
        tools.appendChild(f);
        // "My list": rows of the active watchlist only (a view choice, never a layout edit)
        if (card.tv.hasSymbolCol && card.tv.hasSymbolCol() && !def.symbolList && def.widgetId !== SCATTER) {
          var wlBtn = el("button", { class: "icon-btn wl-filter-btn" + (card.wlFilter ? " on" : ""), type: "button", "aria-pressed": card.wlFilter ? "true" : "false",
            title: card.wlFilter ? "Show all rows" : "Show only the symbols in your active watchlist", onclick: function () {
              card.wlFilter = !card.wlFilter;
              card.tv.setWatchlistFilter(card.wlFilter ? watchlistSymbols() : null);
              wlBtn.classList.toggle("on", card.wlFilter);
              wlBtn.setAttribute("aria-pressed", card.wlFilter ? "true" : "false");
              wlBtn.title = card.wlFilter ? "Show all rows" : "Show only the symbols in your active watchlist";
            } }, "My list");
          tools.appendChild(wlBtn);
        }
      }
      if (def.symbolList === "watchlist") {
        tools.appendChild(tool("Edit", "Create watchlists, add or remove symbols", function () {
          (card.lastJson && card.lastJson.results || []).forEach(function (r) { T.sec.learn(r.symbol, r.name); });
          T.lists.editWatchlist(T.lists.current(item).id, function (id) { if (id && id !== T.lists.current(item).id) pickList(id); else { paintTitle(); drawParams(); } });
        }, false, "edit", true));
      } else if (def.symbolList === "peers") {
        var own = T.lists.request(def, item, eff());
        tools.appendChild(tool(own ? "Your peers" : "Peers", own ? "Compared with the companies you chose. Change them, or go back to the automatic ones" : "Found automatically. Choose the companies to compare with", function () {
          (card.lastJson && card.lastJson.results || []).forEach(function (r) { T.sec.learn(r.symbol, r.name); });
          T.lists.editPeers(eff().symbol, card.lastJson && card.lastJson.auto ? card.lastJson.peers : null);
        }, false, "edit", true));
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
          Object.assign(card.live, { commodity: crop, country: "US", report_id: null, aggregate_regions: false,
            attribute: ["exports", "domestic_consumption", "ending_stocks"], start_year: new Date().getFullYear() - 5, end_year: null });
          drawParams(); paintTitle(); refresh(false);
        } });
      });
      if (T.bankReport(def.widgetId)) more.push({ label: "FDIC-insured bank by CERT…", onClick: async function () {
        var cert = await T.ask("FDIC certificate · changes UBPR and executive summary only. Holding company stays separate.", "", "Look up");
        if (cert) T.insuredBank(cert.trim());
      } });
      if (def.widgetId === SCATTER) {
        tools.appendChild(tool("My list", card.scatterList ? "Return to the selected sample" : "Plot this card’s list (2–20 equity tickers)", function () {
          card.scatterList = !card.scatterList; invalidate(); drawTools(); refresh(false);
        }, card.scatterList));
      }
      if (def.symbolList === "watchlist" || def.widgetId === "x_key_developments") {
        more.push({ label: "Review list filings…", onClick: function () { T.research.review(item); } });
      }
      if (!def.symbolList && (def.widgetId === SCATTER || def.type === "newsfeed" || (card.tv && card.tv.hasSymbolCol()))) {
        more.push({ label: "Pin research list…", onClick: function () {
          var pin = T.lists.pin(item);
          T.menu(moreBtn, [{ label: "Follow active list", on: !pin, onClick: function () { pickList(""); } }].concat(
            T.lists.all().map(function (l) {
              return { label: l.name, on: !!pin && pin.id === l.id, onClick: function () { pickList(l.id); } };
            })));
        } });
      }
      if (card.research) more.push({ label: "Copy link", onClick: function () {
        var link = T.researchLink(def.widgetId, def.widgetId === FUNDAMENTAL ? T.resolveParam(cur("symbol")) : null);
        if (link) T.copyText(link, "Link");
        else T.toast("Choose a valid symbol to copy a link.");
      } });
      if (def.type === "table" && card.tv && !card.tv.statement) {
        if (/^economy_(fred_series_fred|survey_bls_series_bls)_obb$/.test(def.widgetId)) {
          tools.appendChild(tool(item.view === "chart" ? "Table" : "Chart", "Switch series view", function () {
            pref("view", item.view === "chart" ? "table" : "chart"); renderData();
          }, false, item.view === "chart" ? "table" : "chart"));
        }
        more.push({ label: "Plot this table", on: item.view === "chart", onClick: function () { pref("view", item.view === "chart" ? "table" : "chart"); renderData(); } });
        if (card.tv.canTranspose && item.view !== "chart") more.push({ label: "Flip rows and columns", on: !!card.tv.isTransposed(), onClick: function () { pref("flip", !card.tv.isTransposed()); card.tv.setTranspose(item.flip); drawTools(); } });
      }
      // a flipped table lists its columns as rows: the picker still chooses which of them are shown
      if (card.tv && isTable && item.view !== "chart" && !card.tv.statement && card.tv.cols.length > 3) {
        more.push({ label: "Columns… (" + card.tv.shownFields().length + " of " + card.tv.cols.length + ")", onClick: function () { columnPicker(moreBtn); } });
      }
      if (def.type === "chart" && card.lastJson && card.lastJson.results) {
        tools.appendChild(tool(item.view === "table" ? "Chart" : "Table", "Switch between chart and data", function () { pref("view", item.view === "table" ? "chart" : "table"); renderData(); }, false, item.view === "table" ? "chart" : "table"));
      }
      paintSource();
      var ex = exportItems();
      // a narrow card keeps its title readable: export and maximize move into the "⋯" menu
      if (ex.length && card.narrowNow) more.unshift({ label: "Export…", onClick: function () { setTimeout(function () { T.menu(moreBtn, exportItems()); }, 0); } });
      else if (ex.length) {
        var exBtn = tool("Export", "Export: copy the table, download CSV or the chart as PNG", function () { T.menu(exBtn, exportItems()); }, false, "download");
        tools.appendChild(exBtn);
      }
      if (def.params.some(function (p) { return p.show !== false && p.paramName && !ctx.groupOf(item, p.paramName) && stripParams().indexOf(p.paramName) < 0; })) {
        more.push({ label: item.compact ? "Show settings" : "Hide settings", onClick: function () { pref("compact", !item.compact); drawParams(); drawTools(); } });
      }
      if (item.uid) {
        var tagOn = !!(T.ai && T.ai.isCardTagged && T.ai.isCardTagged(item.uid));
        var aiTag = el("button", { class: "icon-btn w-ai-tag" + (tagOn ? " on" : ""), type: "button",
          title: T.desks && T.desks.on() ? tagOn ? "The next question is about this card" : "Ask to change this card" : tagOn ? "Remove card from AI chat context" : "Add card to AI chat context",
          "aria-label": T.desks && T.desks.on() ? "Ask to change this card" : "AI chat context", icon: "spark",
          "aria-pressed": tagOn ? "true" : "false" });
        aiTag.addEventListener("mousedown", function (e) { e.stopPropagation(); });
        aiTag.addEventListener("click", function (e) {
          e.stopPropagation();
          if (T.ai && T.ai.toggleCardContext) T.ai.toggleCardContext(item.uid);
        });
        tools.appendChild(aiTag);
      }
      var reloadBtn = tool("Reload", "Reload", function () { refresh(true); }, false, "reload");
      reloadBtn.classList.add("w-reload");                                      // turns while it is asked (.asking)
      tools.appendChild(reloadBtn);
      var big = node.classList.contains("max");
      if (alone) { /* it has the whole window */ }
      else if (card.narrowNow) more.push({ label: big ? "Restore" : "Maximize (Esc to restore)", onClick: toggleMax });
      else tools.appendChild(tool(big ? "Restore" : "Maximize", big ? "Restore (double-click header, Esc)" : "Maximize (double-click header)", toggleMax, false, big ? "restore" : "expand"));
      if (facts) more.push("sep", { label: "Report a wrong number…", onClick: function () { T.report(facts()); } });
      if (!alone && T.popOut && item.uid) more.push("sep", { label: "Open in a new window", onClick: function () { T.popOut(item.uid); } });
      if (!alone) more.push("sep", { label: "Remove from dashboard", danger: true, onClick: function () { ctx.onRemove(); } });
      var moreBtn = tool("More", "More: columns, flip, plot, settings, remove", function () {
        var field = pdef("cusip") && cur("cusip") ? "cusip" : "symbol";
        var group = ctx.groupOf(item, field);
        var entity = group && ctx.groupRef ? ctx.groupRef(group) : T.entities.resolve(field, cur(field), null, item);
        T.menu(moreBtn, T.entities.actions(entity).concat(moreItems, more));
      }, false, "more");
      tools.appendChild(moreBtn);
      headButtons = [].filter.call(tools.querySelectorAll("button"), function (b) { return b !== moreBtn && b !== reloadBtn; });
      headButtons.sort(function (a, b) { return !!a.textContent - !!b.textContent; });      // what every card has goes first, a tool with a word (Edit, Peers) last
      fitTools();
    }

    return {
      paintSource, paintTitle, watchlistSymbols, drawTools, strip, pbar,
      newsBar, pref, body, title, sources, provName,
      stamp, message, noData, srcName, clearFoot, reportBug,
      sibsHint, expectedSources, STALE, node, fitTools, head,
      rz,
      get provenance() { return provenance; },
      get stampEnv() { return stampEnv; },
      get answerSources() { return answerSources; }, set answerSources(v) { answerSources = v; },
      get hourly() { return hourly; }, set hourly(v) { hourly = v; },
      get stampInfo() { return stampInfo; }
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
    var apart = down && (backend.service === "blocked" || backend.service === "moved");         // the banner says what to do
    var head = el("div", { class: "w-head" }, [el("span", { class: "w-title", title: name }, name), el("span", { class: "w-sub" }, down && !apart ? "waiting for the data backend" : ""),
      el("div", { class: "w-tools" }, el("button", { class: "icon-btn", type: "button", icon: "close", title: "Remove from dashboard", onclick: onRemove }))]);
    node.appendChild(head);
    var stopped = down && (backend.service === "stopped" || backend.service === "not started");
    var msg = (!backend && item.backend === "v4")
      ? el("div", { class: "msg center" }, [el("span", null, "This card uses the optional legacy V4 backend."), el("div", { class: "hint" }, "Start with Start.cmd --with-v4 (after Install.cmd --with-v4), or remove this card.")])
      : apart
      ? el("div", { class: "msg center" }, [el("span", null, backend.service === "moved" ? backend.name + " is on another port now." : backend.name + " cannot start: " + backend.serviceWhy + "."),
        el("div", { class: "hint" }, backend.service === "moved" ? "Reload this page to use it." : "The message at the top of the page says what to do.")])
      : stopped
      ? el("div", { class: "msg center" }, [el("span", null, backend.name + (backend.service === "stopped" ? " has stopped (it crashed repeatedly)." : " is not running.")), el("div", { class: "hint" }, "Start the terminal again with Start.cmd (or start.sh), then reload this page.")])
      : down
      ? el("div", { class: "msg center" }, [el("div", { class: "spin" }), el("span", null, "The data backend is starting or restarting."), el("div", { class: "hint" }, "This card loads by itself as soon as it is back (usually within a minute).")])
      : el("div", { class: "msg center" }, [el("span", null, "This data function is not offered by the running backends any more."), el("div", { class: "hint" }, "Remove this card, or reset the dashboard in its menu (top bar › Dashboard actions).")]);
    node.appendChild(el("div", { class: "w-body" }, msg));
    var rz = el("div", { class: "w-resize" }); node.appendChild(rz);
    return { node: node, head: head, resize: rz, item: item, def: null, missing: true, isFrame: false, backend: item.backend, refresh: function () {}, check: function () {}, retryIfFailed: function () {},
      redrawParams: function () {}, hasParam: function () { return false; }, setParamValue: function () {}, destroy: function () {} };
  };
})(window.T);
