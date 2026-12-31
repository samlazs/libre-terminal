/* Data table (sort / filter / lazy rows / transpose / CSV) and quick charts. */
(function (T) {
  "use strict";
  var el = T.el;

  // ---------- formatting ----------
  var nfCache = {};
  function nf(min, max, group) {
    var k = min + "|" + max + "|" + group;
    return nfCache[k] || (nfCache[k] = new Intl.NumberFormat("en-US", { minimumFractionDigits: min, maximumFractionDigits: max, useGrouping: group }));
  }
  var NO_GROUP = /(^|_)(year|cik|id|code|number|sic|zip|lei|cusip|isin|figi|naics|fy|rssd|fips|crd|key|uuid)($|_)/i;
  T.NO_GROUP = NO_GROUP;
  var DATE_RE = /^\d{4}-\d{2}-\d{2}/;

  T.fmtNum = function (v, def, abbrevMin) {
    if (typeof v !== "number" || !isFinite(v)) return String(v);
    def = def || {};
    if (def.paren && v < 0) {                                  // accounting negatives
      var bare = T.fmtNum(-v, Object.assign({}, def, { paren: false, prefix: "", suffix: "" }), abbrevMin);
      return /[1-9]/.test(bare) ? "(" + bare + ")" : bare;
    }
    var f = def.formatterFn, dp = def.decimalPlaces, out;
    if (f === "percent") out = nf(dp == null ? 2 : dp, dp == null ? 2 : dp, true).format(v) + "%";
    else if (f === "normalizedPercent") out = nf(dp == null ? 2 : dp, dp == null ? 2 : dp, true).format(v * 100) + "%";
    else if (f === "int") out = nf(0, 0, true).format(v);
    else if (f === "none" || def.kind === "id" || NO_GROUP.test(def.field || "")) out = Number.isInteger(v) && !def.even ? String(v) : nf(def.even ? dp : 0, dp == null ? 4 : dp, false).format(v);
    else if (def.scale) out = nf(dp == null ? 2 : dp, dp == null ? 2 : dp, true).format(v / def.scale) + def.scaleUnit;   // one unit per column
    else {
      var a = Math.abs(v);
      // a price under 1 that two decimals would round away (a penny stock at 0.0134) keeps the digits it trades in
      if (def.coarse && a >= 100) out = nf(2, 2, true).format(v);                // 49,672.29 in a column that is mostly prices like 0.0319
      else if (def.big && a >= 1e6) out = a >= 1e9 ? nf(2, 2, true).format(v / 1e9) + "B" : nf(2, 2, true).format(v / 1e6) + "M";
      else if (def.finer && a < 1 && a > 0 && Math.abs(a * 100 - Math.round(a * 100)) > 1e-6) { var fine = a >= 0.01 || Math.abs(a * 1e4 - Math.round(a * 1e4)) < 1e-6 ? 4 : 6; out = nf(fine, fine, true).format(v); }
      else if (dp != null) out = nf(dp, def.maxDecimals || dp, true).format(v);       // maxDecimals: more where the figure has them (a policy rate of 4.125%)
      else if (abbrevMin && a >= abbrevMin) {
        if (a >= 1e12) out = nf(2, 2, true).format(v / 1e12) + "T";
        else if (a >= 1e9) out = nf(2, 2, true).format(v / 1e9) + "B";
        else out = nf(2, 2, true).format(v / 1e6) + "M";
      } else if (Number.isInteger(v)) out = nf(0, 0, true).format(v);
      else if (a >= 100) out = nf(2, 2, true).format(v);
      else if (a >= 1) out = nf(2, 4, true).format(v);
      else if (a >= 0.01 || a === 0) out = nf(2, 4, true).format(v);
      else out = nf(2, 6, true).format(v);
    }
    if (/^-/.test(out) && !/[1-9]/.test(out)) out = out.slice(1);            // rounds to zero (or is -0): 0.0, not -0.0
    if (def.prefix && out.charAt(0) === "-") return "-" + def.prefix + out.slice(1) + (def.suffix || "");      // -$5, not $-5
    return (def.prefix || "") + out + (def.suffix || "");
  };

  /**
   * One CSV / clipboard cell. Text that a spreadsheet would run as a formula (=, +, -, @ at the start: news titles,
   * company names and filing descriptions come from providers) gets a leading apostrophe; numbers stay numbers.
   */
  T.csvCell = function (v, sep) {
    if (v && typeof v === "object" && !Array.isArray(v) && "value" in v && Object.keys(v).length <= 3) v = v.value;   // {value, footnote} cells
    if (v == null) return "";
    var s = typeof v === "object" ? JSON.stringify(v) : String(v);
    if (typeof v === "string" && /^[=+\-@\t\r]/.test(s) && !/^[+\-]?(\d[\d,]*\.?\d*|\.\d+)(e[+\-]?\d+)?%?$/i.test(s)) s = "'" + s;
    return s.indexOf(sep || ",") >= 0 || /["\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  };

  // Every time is shown in Montreal time (owner, 2026-11-19), whatever the browser's own zone. A time that carries its
  // zone (Z, +01:00) is converted; a time with no zone is already Montreal/New York time at the source (U.S. feeds;
  // Yahoo intraday bars and Nasdaq Nordic notices are converted on the backend). Midnight UTC is a date, not a time.
  T.TZ = "America/Toronto";
  var MTL = new Intl.DateTimeFormat("en-CA", { timeZone: T.TZ, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });
  var ZONED = /^(\d{4}-\d{2}-\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?\s*(Z|[+-]\d{2}:?\d{2})$/i;
  /** Date -> "YYYY-MM-DD HH:MM:SS" in Montreal time. */
  T.mtlParts = function (d) {
    var p = {};
    MTL.formatToParts(d).forEach(function (x) { p[x.type] = x.value; });
    return p.year + "-" + p.month + "-" + p.day + " " + (p.hour === "24" ? "00" : p.hour) + ":" + p.minute + ":" + p.second;
  };
  function midnightUTC(m) { return m[2] === "00" && m[3] === "00" && (m[4] || "00") === "00" && /^(Z|[+-]00:?00)$/i.test(m[5]); }
  /** Whether a column holds times of the day: then its midnight UTC is a time like the others (hourly funding), not a bare date. */
  T.hasClock = function (rows, field) {
    return rows.slice(0, 50).some(function (r) { var m = r && typeof r[field] === "string" && ZONED.exec(r[field].trim()); return !!m && !midnightUTC(m); });
  };
  /** A zoned ISO time -> the same instant as a Montreal wall-clock string; anything else unchanged. clock: see T.hasClock. */
  T.toMtl = function (s, clock) {
    if (typeof s !== "string") return s;
    var m = ZONED.exec(s.trim());
    if (!m) return s;
    if (!clock && midnightUTC(m)) return m[1];   // a date sent as midnight UTC
    var d = new Date(s.trim().replace(" ", "T").replace(/([+-]\d{2})(\d{2})$/, "$1:$2"));
    return isNaN(d) ? s : T.mtlParts(d);
  };
  /** "HH:MM" now, in Montreal time (card footers). */
  T.mtlNow = function () { return T.mtlParts(new Date()).slice(11, 16); };
  T.fmtDate = function (s, clock) {
    s = T.toMtl(String(s), clock);
    var m = /^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})(:\d{2})?/.exec(s);
    if (!m) return s.length > 10 && DATE_RE.test(s) ? s.slice(0, 10) : s;
    return m[2] === "00:00" && !clock ? m[1] : m[1] + " " + m[2];
  };

  // Readable headers for columns the source did not describe (same rules as terminal/columns.py header()).
  var WORDS = { pe: "P/E", eps: "EPS", ytd: "YTD", mtd: "MTD", qtd: "QTD", usd: "USD", id: "ID", cik: "CIK", cusip: "CUSIP", isin: "ISIN", lei: "LEI", figi: "FIGI",
    sic: "SIC", etf: "ETF", nav: "NAV", aum: "AUM", ebitda: "EBITDA", ebit: "EBIT", roe: "ROE", roa: "ROA", roic: "ROIC", gdp: "GDP", cpi: "CPI", pce: "PCE",
    iv: "IV", oi: "OI", fx: "FX", ttm: "TTM", yoy: "y/y", qoq: "q/q", url: "URL", sec: "SEC", otc: "OTC", pct: "%", percent: "%", num: "No.", avg: "Avg",
    fcf: "FCF", sga: "SG&A", rd: "R&D", ceo: "CEO", ois: "OIS", us: "US", uk: "UK", aaa: "AAA", aa: "AA", bbb: "BBB", bb: "BB", ccc: "CCC", ma: "MA", nsa: "NSA", sa: "SA", rfq: "RFQ", crd: "CRD", rssd: "RSSD", npi: "NPI", tips: "TIPS" };
  function pretty(field) {
    var f = String(field), m;
    if ((m = /^sven(y|py|f)(\d\d)$/i.exec(f))) return +m[2] + "Y " + { y: "zero-coupon", py: "par", f: "inst. forward" }[m[1].toLowerCase()];
    if ((m = /^s?ma_?(\d+)d?$/i.exec(f))) return m[1] + "-day MA";
    if ((m = /^(?:tenor_)?(\d+[dwmy])$/i.exec(f))) return m[1].toUpperCase();
    if ((m = /^(day|week|month|year)_(\d+)$/i.exec(f))) return m[2] + m[1].charAt(0).toUpperCase();
    // maturity buckets (Fed primary dealer statistics): tips_gt_6_years_lt_11_years -> TIPS 6-11Y, coupons_lte_2_years -> Coupons <=2Y
    f = f.replace(/_gt_(\d+)_years?_lt_(\d+)_years?/i, "_$1-$2Y").replace(/_gt_(\d+)_years?$/i, "_>$1Y")
      .replace(/_lte_(\d+)_years?$/i, "_<=$1Y").replace(/_lt_(\d+)_years?$/i, "_<$1Y");
    var s = f.replace(/([a-z])([A-Z])/g, "$1_$2").split(/_+/).filter(Boolean).map(function (t) {
      var lo = t.toLowerCase();
      if (WORDS[lo]) return WORDS[lo];
      if (/^\d+[dwmyq]$/.test(lo)) return lo.toUpperCase();
      return t.charAt(0).toUpperCase() + t.slice(1);
    }).join(" ");
    return s.replace(/^% (Change|Chg)\b/, "$1 %");
  }
  T.prettyField = pretty;

  /**
   * A choice or a cell written as a code word, as a reader says it: soft_commodities -> Soft Commodities, new_york -> New York.
   * "" where it is no such word: capitals, figures, a sentence, and the plain codes of the parameters in CODES.
   */
  var CODES = /(^|_)(symbol|symbols|ticker|currency|pair|instrument|combo|coin|asset|exchange|series|taxonomy|breakpoint_type|prime_mover|interval|span|form_type|fact|id|code|key|slug|url|cusip|isin)$/i;
  var SMALL = { of: 1, and: 1, to: 1, the: 1, by: 1, or: 1, as: 1, at: 1, but: 1, not: 1, "for": 1, "in": 1, on: 1 };
  // short forms in capitals beside those of WORDS; a short word without a vowel (ltv, hgl, a state's tx) is one too
  var CAPS = {}, PLACE = { el: 1, la: 1, st: 1, no: 1, up: 1, re: 1 };
  "padd opec oecd jolts necta idv idvs msha usa btu ipp aeo ieo eia iso lpg etn etp api fha bea msa oas adr fob fte eod sod ugp pud usmca nyc tips ak al ar az ca co de ga hi ia id il me mi mo ne oh ok pa ri ut va wa ba ot su".split(" ").forEach(function (t) { CAPS[t] = 1; });
  T.sayWord = function (v, name) {
    if (typeof v !== "string" || v.length > 90 || !/^[a-z0-9]+(_[a-z0-9]+)*$/.test(v) || !/[a-z]/.test(v)) return "";
    var parts = v.split("_");
    if (v === "all" || v === "any") return v === "all" ? "All" : "Any";
    if (parts.length === 1 && (CODES.test(name || "") || /\d/.test(v) || v.length < 3)) return "";
    if (v === "asc" || v === "desc") return v === "asc" ? "Ascending" : "Descending";
    return parts.map(function (t, i) {
      if (i && SMALL[t]) return t;
      if (CAPS[t] || (t.length <= 3 && !SMALL[t] && !PLACE[t] && !WORDS[t] && !/[aeiouy\d]/.test(t)) || (parts.length === 1 && t.length === 3 && /region|country/.test(name || ""))) return t.toUpperCase();
      return WORDS[t] || t.charAt(0).toUpperCase() + t.slice(1);
    }).join(" ").replace(/\b(Census)region\b/, "$1 Region").replace(/^Mutualfunds?$/, function (m) { return m.replace("fund", " Fund"); });
  };
  /** The choices of a parameter whose source gives a bare code for a name: "pch = Percent Change" of its description, or the word read out. */
  T.sayOptions = function (p) {
    var said = null;
    (p.options || []).forEach(function (o) {
      if (!o || typeof o !== "object" || typeof o.value !== "string" || (o.label != null && String(o.label) !== o.value)) return;
      if (/country/.test(p.paramName) && /^[a-z]{2}$/i.test(o.value)) {
        try { o.label = new Intl.DisplayNames(["en"], { type: "region" }).of(o.value.toUpperCase()) || o.label; } catch (e) { o.label = o.value; }
        return;
      }
      if (!said) {
        said = {};
        String(p.description || "").replace(/^\s*([\w-]+) = (\S.{0,59})$/gm, function (_, k, w) { said[k] = w.trim(); });
      }
      var w = Object.prototype.hasOwnProperty.call(said, o.value) ? said[o.value] : T.sayWord(o.value, p.paramName);
      if (w) o.label = w;
    });
  };

  /**
   * One scale and one number of decimals per column the source left unformatted: big amounts -> all in M, B or T;
   * otherwise 0, 2, 4 or 6 decimals by the column's typical size. Dates held as numbers and ids keep their digits.
   * A unit (percent, fraction, %) is never decided here: it comes from the source or from terminal/columns.py UNITS.
   * An undeclared column shows the number as delivered, so it cannot change unit with the day's data.
   */
  var PRICE = /(^|_)(price|open|high|low|close|bid|ask|mid)$|^target_(low|high|mean|median|consensus)$/i;
  var PERIOD = /^(\d{4}([-_ ]?(\d\d(-\d\d)?|Q[1-4]|FY))?|(FY|Q[1-4])[-_ ]?\d{4})$/i;
  /** priced: the field with the price of the row, where the table has one: a change is written like the price it belongs to. */
  function settle(c, scan, priced) {
    var d = c.def;
    if (c.type !== "number" || d.renderFn === "sparkline" || d.renderFn === "range" || d.renderFn === "heat") return;
    // a score of 100 beside one of 34.8 reads 100.0, where the source says how many decimals its column has
    if (d.formatterFn === "none" && d.decimalPlaces > 0 && !NO_GROUP.test(c.field) && scan.some(function (r) { return typeof r[c.field] === "number" && !Number.isInteger(r[c.field]); })) { c.def = Object.assign({}, d, { even: true }); return; }
    if (d.formatterFn || d.decimalPlaces != null || d.kind === "id" || NO_GROUP.test(c.field)) return;
    if (/id$/i.test(c.field) && !/(bid|mid|paid|valid|liquid|grid)$/i.test(c.field)) { c.def = Object.assign({}, d, { kind: "id" }); return; }   // eventid, portid
    if (/(^|_)(date|period|time|timestamp)$/i.test(c.field) && !/_to_date$/i.test(c.field)) { c.def = Object.assign({}, d, { formatterFn: "none" }); return; }
    var vals = [], allInt = true;
    for (var i = 0; i < scan.length; i++) {
      var v = scan[i][c.field];
      if (typeof v !== "number" || !isFinite(v) || (scan[i]._fmt && scan[i]._fmt[c.field])) continue;
      vals.push(Math.abs(v)); if (!Number.isInteger(v)) allInt = false;
    }
    if (!vals.length) return;
    vals.sort(function (a, b) { return a - b; });
    var med = vals[Math.floor(vals.length / 2)], p90 = vals[Math.min(vals.length - 1, Math.floor(vals.length * 0.9))];
    if (p90 >= 1e6 && med >= 1e5) {
      var u = p90 >= 1e12 ? [1e12, "T"] : p90 >= 1e9 ? [1e9, "B"] : [1e6, "M"];
      c.def = Object.assign({}, d, { scale: u[0], scaleUnit: u[1], decimalPlaces: 2 });
      return;
    }
    if (allInt && PRICE.test(c.field)) allInt = false;           // a price target of 360 beside a price of 339.98 is 360.00
    c.def = Object.assign({}, d, { decimalPlaces: allInt ? 0 : p90 >= 1 || p90 === 0 ? 2 : p90 >= 0.01 ? 4 : 6 });
    if (PERIOD.test(c.field) && p90 >= 1e6) c.def.big = true;     // a report with amounts and ratios under one another: 26.88B, 2.59
    if (/^(change|chg|net_change)$/i.test(c.field) && !allInt && priced) { c.def.decimalPlaces = 2; c.def.finer = true; c.def.byPrice = priced; }
    else if (PRICE.test(c.field)) c.def[c.def.decimalPlaces === 2 ? "finer" : "coarse"] = true;
  }
  T.settleColumn = settle; T.buildColumns = buildColumns;

  function typeOf(v) {
    if (typeof v === "number") return "number";
    if (typeof v === "boolean") return "boolean";
    if (typeof v === "string" && DATE_RE.test(v) && v.length <= 35) return "date";
    return "text";
  }

  /** Any JSON payload -> array of flat row objects. */
  T.normalizeRows = function (data) {
    if (data == null) return [];
    if (typeof data === "string") { try { data = JSON.parse(data); } catch (e) { return [{ value: data }]; } }
    if (Array.isArray(data)) {
      if (!data.length) return [];
      if (typeof data[0] !== "object" || data[0] === null) return data.map(function (v) { return { value: v }; });
      return data;
    }
    if (typeof data === "object") {
      var keys = Object.keys(data);
      // columnar {a:[..], b:[..]}
      if (keys.length && keys.every(function (k) { return Array.isArray(data[k]); }) && data[keys[0]].length) {
        var n = data[keys[0]].length, rows = [];
        if (keys.every(function (k) { return data[k].length === n; })) {
          for (var i = 0; i < n; i++) { var r = {}; keys.forEach(function (k) { r[k] = data[k][i]; }); rows.push(r); }
          return rows;
        }
      }
      return [data];
    }
    return [{ value: data }];
  };

  // TMX names no currency beside a trade. Toronto quotes in Canadian dollars, except a line whose ticker ends in .U: U.S. dollars.
  function tmxCurrency(rows) {
    if (!rows.length || !rows.every(function (r) { return /^(TSX|TSXV)$/.test(r.exchange || "") && r.symbol; })) return "";
    var usd = rows.filter(function (r) { return /\.U$/i.test(r.symbol); }).length;
    return !usd ? "CAD" : usd === rows.length ? "USD" : "";
  }
  function buildColumns(rows, defs, spec) {
    var cols = [], seen = {}, H = (spec && spec.h) || {}, F = (spec && spec.f) || {};
    (defs || []).forEach(function (d) {
      if (!d || !d.field || seen[d.field]) return;
      seen[d.field] = 1;
      if (F[d.field]) {                       // build-time format overrides (terminal/columns.py): units, percent, no colour on levels
        d = Object.assign({}, d, F[d.field]);
        if (d.renderFn === null) delete d.renderFn;
      }
      cols.push({
        field: d.field, name: H[d.field] || d.headerName || pretty(d.field), tip: d.headerTooltip || "", def: d,
        type: d.cellDataType === "number" ? "number" : (d.cellDataType === "date" || d.cellDataType === "dateString") ? "date" : d.cellDataType === "boolean" ? "boolean" : "text",
        // showIfAny: a hidden column that appears only when some row fills it (a board's "Last trade" for stale rows)
        hide: !!d.hide && !(d.showIfAny && rows.some(function (r) { return r && r[d.field] != null && r[d.field] !== ""; })),
        pin: d.pinned === "left", sort: d.sort || null, fromDef: true
      });
    });
    rows.forEach(function (r) {
      for (var k in r) if (!seen[k] && k.charAt(0) !== "_") { seen[k] = 1; cols.push({ field: k, name: H[k] || pretty(k), tip: "", def: Object.assign({ field: k }, F[k]), type: null, hide: false, pin: false }); }
    });
    // infer types + drop all-empty columns
    var scan = rows.length > 3000 ? rows.slice(0, 3000) : rows;
    // a column empty in the first 3,000 rows may start later (the 2-year yield beside a 10-year one that is 14 years older):
    // look on to its first figure, and judge it by the rows from there
    function scanFor(c) {
      var has = function (r) { var v = r && r[c.field]; return v != null && v !== ""; };
      if (scan === rows || scan.some(has)) return scan;
      for (var i = scan.length; i < rows.length; i++) if (has(rows[i])) return rows.slice(i, i + 3000);
      return scan;
    }
    cols = cols.filter(function (c) {
      var scan = c.scan = scanFor(c);
      // the type most cells have: a statement whose first row is "Reported Currency: CAD" is still a column of amounts,
      // so it gets one scale (review A3: TMX showed 320,000,000 beside 1.57B in one row)
      var has = false, t = null, other = null, nums = 0, others = 0;
      for (var i = 0; i < scan.length; i++) {
        var v = scan[i][c.field];
        if (v != null && v !== "" && v !== "N/A") { has = true; var tv = typeOf(v); if (tv === "number") nums++; else { others++; if (!other) other = tv; } }
      }
      if (has) t = nums > others ? "number" : other;
      if (!c.type) c.type = t || "text";
      else if (has && c.type === "number" && t && t !== "number") c.type = t;
      return has;
    });
    cols.forEach(function (c) { var ccy = c.def && c.def.ccyOf === "tmx" && tmxCurrency(rows); if (ccy) c.name += " (" + ccy + ")"; });
    var priced = (cols.filter(function (c) { return c.type === "number" && /^(price|last|last_price|close|last_sale_price)$/i.test(c.field); })[0] || {}).field;
    cols.forEach(function (c) { c.def = Object.assign({ field: c.field }, c.def); if (!(spec && spec.mixed && !c.fromDef)) settle(c, c.scan, priced); });   // mixed: each row has its own unit
    // the periods of a statement are one table: 0.07T in one year beside 113.85B in the next cannot be compared, so the smaller unit counts for all
    var units = cols.filter(function (c) { return PERIOD.test(c.field) && c.def.scale; });
    if (units.length > 1) {
      var unit = units.reduce(function (a, b) { return b.def.scale < a.def.scale ? b : a; }).def;
      units.forEach(function (c) { c.def.scale = unit.scale; c.def.scaleUnit = unit.scaleUnit; });
    }
    cols.forEach(function (c) { if (c.type === "date") c.clock = T.hasClock(c.scan, c.field); delete c.scan; });
    cols.sort(function (a, b) { return (b.pin ? 1 : 0) - (a.pin ? 1 : 0); });
    return cols;
  }

  // ids, links and keys say nothing in a list view; they stay available under "Columns" (and in the flipped record view)
  var ID_HIDE = /(^|_)(id|cik|cusip|isin|figi|lei|uuid|guid|key|url|link|hash|timezone|orderbook_id|sequence_number|mic_code|upi_fisn|unique_product_identifier)$/i;
  var EXPIRY = /(^|_)(expiration|expiry|expiry_date|expiration_date|maturity|maturity_date|delivery|settlement_date|contract_month)$/i;
  // the day something starts, ends or was launched, listed or issued: never the day of the figures ("latest")
  var NOT_ASOF = /(^|_)(start|end|begin|beginning|from|to|inception|launch|listing|listed|issue|issued|issuance|ipo|first_trade|first_stock_price|first_fundamental|founded|established|period_end)(_?date)?$/i;
  // what a list of trades is about: it stays even when a quiet minute gives every row the same price or time
  var TRADED = /(^|_)(price|last|close)$|(^|_)(time|timestamp|datetime)$/i;
  var DATEISH = /(date|timestamp)$|(^|_)(period|period_ending|time|month|quarter)$/i;
  /** The newest date in a list's date column, for its footer: never a future expiry or forecast period end ("updated" is only the fetch time). */
  T.latestDate = function (cols, rows) {
    var today = T.marketDate ? T.marketDate() : new Date().toISOString().slice(0, 10), out = "";
    var c = cols.filter(function (c) { return c.type === "date" && !EXPIRY.test(c.field) && !NOT_ASOF.test(c.field); })[0];
    if (c) rows.forEach(function (r) { var v = String(r[c.field] || "").slice(0, 10); if (DATE_RE.test(v) && v <= today && v > out) out = v; });
    return out;
  };
  /** The columns a list shows by default. The ticker the card is about (opts.subject, in its title) is not repeated on every row. */
  function defaultColumns(baseCols, rows, opts, spec) {
    var out = chosenColumns(baseCols, rows, opts, spec), subject = String(opts.subject || "").toUpperCase();
    if (!subject || opts.cols && opts.cols.length || out.length < 3 || rows.length === 1 && out.length >= 6) return out;       // a single wide row is shown as a record
    if (!rows.every(function (r) { return !r || r.symbol == null || String(r.symbol).toUpperCase() === subject; })) return out;
    var kept = out.filter(function (c) { return c.field !== "symbol"; });
    kept.subject = out.filter(function (c) { return c.field === "symbol"; })[0];      // an export still names it (toCSV)
    return kept;
  }
  /** Preset (user pick, card, endpoint), else a generic choice without clutter. */
  function chosenColumns(baseCols, rows, opts, spec) {
    var avail = baseCols.filter(function (c) { return !c.hide; });
    if (!avail.length) avail = baseCols;
    var by = {}; baseCols.forEach(function (c) { by[c.field] = c; });
    function pick(list) { var out = []; (list || []).forEach(function (f) { if (by[f] && out.indexOf(by[f]) < 0) out.push(by[f]); }); return out; }
    if (opts.cols && opts.cols.length) { var u = pick(opts.cols); if (u.length) return u; }
    var want = opts.itemCols || (spec && spec.show);
    // a column of the card's own choice that says showIfAny (the hour of a report, which the source leaves out for whole weeks) goes while no row fills it
    if (want) { var p = pick(want).filter(function (c) { return !c.def.showIfAny || rows.some(function (r) { return r && r[c.field] != null && r[c.field] !== ""; }); }); if (p.length >= 2) return p; }
    if (opts.curated || rows.length <= 3 || rows.some(function (r) { return r && r._section; })) return avail;
    // the columns the source declared, unless they are only keys (period, fiscal year...) while the data has the rest
    var declared = avail.filter(function (c) { return c.fromDef; });
    var declaredData = declared.filter(function (c) { return !DATEISH.test(c.field) && !/^fiscal_|_(year|id)$|^(symbol|name)$/.test(c.field); });
    // rows sampled across the whole set, not the first 400: long panels (Fama-French, 21,654 rows) list one portfolio
    // for hundreds of rows, and "the same value on every row" then hid the Portfolio column (review F1)
    // (the first 200 rows as they come, plus every step-th after: a stride alone aliases on panels, e.g. every 4th row of
    // Richmond Fed's 4 adjustment x horizon rows per date is always the same pair)
    var step = Math.max(1, Math.ceil(rows.length / 200)), scan = rows.filter(function (r, k) { return k < 200 || k % step === 0; });
    var numeric = function (c) { return scan.some(function (r) { return r && typeof r[c.field] === "number"; }); };
    // a line number is a key too (SEC as-filed statements: order, label, unit; the periods are undeclared)
    // declared keys only (Richmond Fed: date, adjustment, horizon; USDA vegetables: year, commodity, end use) while the numbers come in undeclared columns: open on the data (beside a year one figure is enough: USDA world production)
    var keysOnly = !declared.some(function (c) { return !/^(year|order)$/.test(c.field) && numeric(c); }) && avail.filter(function (c) { return !c.fromDef && numeric(c); }).length >= (by.year && by.year.fromDef ? 1 : 2);
    var pool = declared.length >= 3 && declaredData.length >= 2 && !keysOnly ? declared : avail;
    pool = pool.filter(function (c, i) {
      var isClick = c.def && c.def.renderFn === "cellOnClick";
      if (!isClick && ID_HIDE.test(c.field)) return false;
      var first = null, same = true, n = 0, len = 0;
      for (var k = 0; k < scan.length; k++) {
        var v = scan[k][c.field];
        if (v == null || v === "") continue;
        var s = typeof v === "object" ? JSON.stringify(v) : String(v);
        n++; len += s.length;
        if (first === null) first = s; else if (s !== first) same = false;
      }
      // the same value on every row (symbol, currency, provider); a unit or survey year stays: it is what the numbers are
      if (!isClick && n >= 4 && same && n === scan.length && !/^(units?|survey year)$/i.test(c.field) && !c.clock && !TRADED.test(c.field)) return false;
      if (!isClick && n && len / n > 120 && i > 1) return false;                // long text reads better in the flipped record view
      return true;
    });
    // years as columns (USDA farm income: 1910 ... 2026 across): the latest years first, after the labels (review F1)
    var yearCols = pool.filter(function (c) { return /^(1[89]|20)\d\d$/.test(c.field); });
    if (yearCols.length >= 5) {
      yearCols.sort(function (a, b) { return Number(b.field) - Number(a.field); });
      pool = pool.filter(function (c) { return yearCols.indexOf(c) < 0; }).concat(yearCols);
    }
    // a curve (1M ... 30Y across) keeps its whole term structure; other lists open with ten columns
    var tenors = pool.filter(function (c) { return /^\d+(-\d+)?[DWMY]\b/.test(c.name); }).length;
    var cap = tenors >= 5 ? 18 : 10;
    var chosen = (pool.length ? pool : avail).slice(0, cap);
    pool.forEach(function (c) {
      if (!(c.def && c.def.renderFn === "cellOnClick") || chosen.indexOf(c) >= 0) return;
      for (var k = chosen.length - 1; k >= 0 && chosen.length >= cap; k--) {
        if (!(chosen[k].def && chosen[k].def.renderFn === "cellOnClick")) { chosen.splice(k, 1); break; }
      }
      chosen.push(c);
    });
    // a panel (several rows per date: Richmond Fed by adjustment and horizon) keeps the short text columns that tell
    // those rows apart, even when the source marks them hidden; without them the rows read as duplicates (review F1)
    var lead = chosen[0];
    if (lead && DATEISH.test(lead.field)) {
      var seenD = {}, repeats = scan.some(function (r) { var k = String(r && r[lead.field]); if (seenD[k]) return true; seenD[k] = 1; return false; });
      if (repeats) {
        baseCols.forEach(function (c) {
          if (chosen.indexOf(c) >= 0) return;
          var vals = {}, n = 0, ok = true;
          scan.forEach(function (r) { var v = r && r[c.field]; if (v == null || v === "") return; if (typeof v !== "string" || v.length > 40) ok = false; vals[v] = 1; n++; });
          var k = Object.keys(vals).length;
          if (ok && n === scan.length && k >= 2 && k <= 12) chosen.splice(1, 0, c);
        });
        if (chosen.length > cap + 2) chosen = chosen.slice(0, cap + 2);
      }
    }
    return chosen;
  }

  // "2026 September" / "September 2026" / "Sep 2026": month periods sort by date, not alphabetically (review F2: USDA ERS
  // Ag Trade read 2026 September, May, March, June, July)
  var MONTHS = { jan: 1, feb: 2, mar: 3, apr: 4, may: 5, jun: 6, jul: 7, aug: 8, sep: 9, oct: 10, nov: 11, dec: 12 };
  function monthKey(s) {
    var span = /^\s*(\d{4})\s+([A-Za-z]{3})-([A-Za-z]{3})\s*$/.exec(s);      // "2026 Jan-Oct", a year to date: beside its last month
    if (span && MONTHS[span[2].toLowerCase()] && MONTHS[span[3].toLowerCase()]) return Number(span[1]) * 100 + MONTHS[span[3].toLowerCase()] + 0.5;
    var m = /^\s*(\d{4})\s+([A-Za-z]{3})[a-z]*\.?\s*$/.exec(s) || /^\s*([A-Za-z]{3})[a-z]*\.?\s+(\d{4})\s*$/.exec(s);
    if (!m) return null;
    var y = /^\d/.test(m[1]) ? m[1] : m[2], mon = MONTHS[(/^\d/.test(m[1]) ? m[2] : m[1]).toLowerCase()];
    return mon ? Number(y) * 100 + mon : null;
  }
  T.monthKey = monthKey;
  // a cell sent as {value, footnote} (BLS CPI/PPI release labels: "Services less rent of shelter(1)" with its note) is
  // its value; the note goes in the tooltip (review F3: the table printed the raw JSON)
  function noted(v) { return v && typeof v === "object" && !Array.isArray(v) && "value" in v && Object.keys(v).length <= 3 && (v.value == null || typeof v.value !== "object"); }
  function plain(v) { return noted(v) ? v.value : v; }
  T.cellPlain = plain;
  function cmp(a, b) {
    a = plain(a); b = plain(b);
    if (a == null || a === "") return b == null || b === "" ? 0 : 1;
    if (b == null || b === "") return -1;
    if (typeof a === "number" && typeof b === "number") return a - b;
    var ka = typeof a === "string" ? monthKey(a) : null, kb = ka != null && typeof b === "string" ? monthKey(b) : null;
    if (ka != null && kb != null) return ka - kb;
    return String(a).localeCompare(String(b), undefined, { numeric: true });
  }

  /**
   * The unit a number is shown in, from its format: {key, factor}. Percent columns are "%" (fractions × 100, so a
   * fraction and a percent column compare and plot alike); a suffix names its unit ("bp", "pp", "USD/JPY"); "" = as
   * delivered. A row may carry its own unit for a column (a yield's change in bp on a board of returns): sorting,
   * exporting and charting compare numbers only within one unit.
   */
  function unitOf(d) {
    d = d || {};
    if (d.formatterFn === "normalizedPercent") return { key: "%", factor: 100 };
    if (d.formatterFn === "percent") return { key: "%", factor: 1 };
    return { key: String(d.suffix || "").trim(), factor: 1 };
  }
  T.unitOf = unitOf;
  function rowDef(r, field, base) { return r && r._fmt && r._fmt[field] ? Object.assign({}, base, r._fmt[field]) : base || {}; }
  /** A column's unit for these rows: the declared one, unless every number in it carries the same other unit (a board of yields: all bp). */
  function colUnit(def, field, rows) {
    var own = unitOf(def).key, other = null;
    for (var i = 0; i < rows.length; i++) {
      var r = rows[i], v = r && r[field];
      if (typeof v !== "number" || !isFinite(v)) continue;
      var k = unitOf(rowDef(r, field, def)).key;
      if (k === own) return own;
      if (other === null) other = k; else if (other !== k) return own;
    }
    return other === null ? own : other;
  }
  /** " (%)" / " (bp)" for a header, unless the name already says it. */
  function unitTag(name, key) { return key && String(name).indexOf(key) < 0 ? " (" + key + ")" : ""; }

  var HEADER_KEYS = ["period_ending", "date", "fiscal_period", "period", "quarter", "maturity", "tenor", "symbol", "name", "country", "title"];

  /**
   * The history of a financial figure, oldest to newest, one place per period: a period without a figure leaves a gap (never a line
   * across it), a figure between two gaps is a dot. hist: {labels, fmt, better: "up" | "down" | null}. The line is neutral unless
   * the figure has a better direction and the newest period has one; then green or red says whether that is better than the oldest.
   */
  function history(vals, hist) {
    var W = 84, H = 18, ns = "http://www.w3.org/2000/svg", has = function (v) { return typeof v === "number" && isFinite(v); };
    var svg = document.createElementNS(ns, "svg"), nums = vals.filter(has), labels = hist.labels || [];
    svg.setAttribute("width", W); svg.setAttribute("height", H); svg.setAttribute("viewBox", "0 0 " + W + " " + H);
    svg.setAttribute("preserveAspectRatio", "none");
    if (nums.length < 2) return svg;
    var lo = Math.min.apply(null, nums), hi = Math.max.apply(null, nums), first = nums[0], last = nums[nums.length - 1];
    var X = function (i) { return +(i / (vals.length - 1) * (W - 4) + 2).toFixed(1); };
    var Y = function (v) { return +(hi === lo ? H / 2 : H - 2 - (v - lo) / (hi - lo) * (H - 4)).toFixed(1); };
    var gain = hist.better === "down" ? first - last : last - first;
    var tone = !hist.better || !gain || !has(vals[vals.length - 1]) ? "flat" : gain > 0 ? "good" : "bad";
    svg.setAttribute("data-tone", tone);
    var runs = [], run = [];
    vals.forEach(function (v, i) { if (has(v)) run.push([X(i), Y(v)]); else if (run.length) { runs.push(run); run = []; } });
    if (run.length) runs.push(run);
    runs.forEach(function (r) {
      var n = document.createElementNS(ns, "polyline");
      if (r.length === 1) r = [[r[0][0] - 1, r[0][1]], [r[0][0] + 1, r[0][1]]];
      n.setAttribute("points", r.map(function (p) { return p.join(","); }).join(" "));
      n.setAttribute("fill", "none"); n.setAttribute("stroke-width", "1.5"); n.setAttribute("vector-effect", "non-scaling-stroke");
      n.setAttribute("stroke", { flat: "#c3c2b7", good: "#0ca30c", bad: "#e66767" }[tone]);
      svg.appendChild(n);
    });
    var from = labels[vals.findIndex(has)] || "", to = labels[vals.lastIndexOf(last)] || "";
    var gaps = labels.filter(function (l, i) { return !has(vals[i]); });
    var t = document.createElementNS(ns, "title");
    t.textContent = from + ": " + T.fmtNum(first, hist.fmt) + " → " + to + ": " + T.fmtNum(last, hist.fmt)
      + (hist.better ? " (" + (hist.better === "down" ? "lower" : "higher") + " is better)" : "") + (gaps.length ? " · no figure: " + gaps.join(", ") : "");
    svg.appendChild(t);
    return svg;
  }
  T.historyLine = history;

  /** Tiny inline line chart for a table cell. Direction is also in the adjacent return columns, so colour is not the only cue. */
  function sparkline(vals, bp, pctOnly) {
    var W = 84, H = 18, ns = "http://www.w3.org/2000/svg";
    var nums = vals.filter(function (v) { return typeof v === "number" && isFinite(v); });
    var svg = document.createElementNS(ns, "svg");
    svg.setAttribute("width", W); svg.setAttribute("height", H); svg.setAttribute("viewBox", "0 0 " + W + " " + H);
    svg.setAttribute("preserveAspectRatio", "none");          // narrow cards draw it 56 px wide (app.css), same height
    if (nums.length < 2) return svg;
    var lo = Math.min.apply(null, nums), hi = Math.max.apply(null, nums), span = hi - lo || 1;
    var pts = nums.map(function (v, i) { return (i / (nums.length - 1) * (W - 2) + 1).toFixed(1) + "," + (H - 2 - (v - lo) / span * (H - 4)).toFixed(1); }).join(" ");
    var line = document.createElementNS(ns, "polyline");
    line.setAttribute("points", pts); line.setAttribute("fill", "none"); line.setAttribute("stroke-width", "1.5"); line.setAttribute("vector-effect", "non-scaling-stroke");
    line.setAttribute("stroke", nums[nums.length - 1] >= nums[0] ? "#0ca30c" : "#e66767");
    svg.appendChild(line);
    var t = document.createElementNS(ns, "title");
    var pctDelta = nums[0] !== 0 ? ((nums[nums.length - 1] / nums[0] - 1) * 100).toFixed(1) + "%" : "–";
    t.textContent = pctOnly ? "3 months: " + pctDelta + " against the dollar" : "3 months: " + T.fmtNum(nums[0]) + " → " + T.fmtNum(nums[nums.length - 1]) + " (" + (bp ? ((nums[nums.length - 1] - nums[0]) * 100 >= 0 ? "+" : "") + Math.round((nums[nums.length - 1] - nums[0]) * 100) + " bp" : pctDelta) + ")";
    svg.appendChild(t);
    return svg;
  }

  /**
   * T.table(host, {data, colDefs, onAction(param, value) -> bool, onCount(text)})
   * Also: a row {_node: function () -> element} is drawn across all columns (under a filter only when _open() and the row above is in); hidden(row) leaves rows out while nothing is typed in
   * the filter; onRow(tr, row) finishes each row drawn; redraw() draws again where the reader is.
   */
  /**
   * A unit the source states on the row itself: OECD sends a y/y change as a fraction with unit "Year-over-year (YOY)
   * percent change" and unit_multiplier 100 (France CPI 2025-12: 0.0079 = 0.79%), and an index level with multiplier 1,
   * on the same endpoint (review A5). Declared by the row, never guessed from the value.
   */
  T.rowUnits = function (r) {
    if (r && typeof r === "object" && r.unit_multiplier === 100 && typeof r.value === "number" && /percent|%/i.test(String(r.unit || "")))
      return Object.assign({}, r, { _fmt: Object.assign({}, r._fmt, { value: { formatterFn: "normalizedPercent", decimalPlaces: 2 } }) });
    // Yahoo's insider purchases: "% Buy Shares" is a fraction of the shares held, in the column that counts shares above it
    if (r && typeof r === "object" && typeof r.shares === "number" && /^% /.test(String(r.category || "")))
      return Object.assign({}, r, { _fmt: Object.assign({}, r._fmt, { shares: { formatterFn: "normalizedPercent", decimalPlaces: 1 } }) });
    // Yahoo names a fund after its trust: "VANGUARD INDEX FUNDS-Vanguard Growth Index Fund" reads as the fund; the filed name stays in the row
    var m = r && typeof r === "object" && typeof r.holder === "string" && r.percent_held != null && (/\b(?:trust|trt|funds?|inc\.?|series|portfolios?|corp\.?|company)-(\w.*\s.*)$/i.exec(r.holder) || /^[^a-z]*\s[^a-z]*?-(\w.*\s.*[a-z].*)$/.exec(r.holder));
    var fund = m ? m[1] : r && r.holder;
    if (r && typeof fund === "string" && r.percent_held != null && !/[a-z]|\bISHARES\b/.test(fund))        // all in capitals: the long words, which are no acronyms
      fund = fund.replace(/\b(?:[A-Z]{5,}|FUNDS?)\b/g, function (w) { return w.charAt(0) + w.slice(1).toLowerCase(); });
    return r && typeof fund === "string" && r.percent_held != null && fund !== r.holder ? Object.assign({}, r, { _text: Object.assign({}, r._text, { holder: fund }) }) : r;
  };

  // ---------- calendar export (RFC 5545) ----------
  var ICS_DAY = /^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2}))?)?/;
  function icsKind(r) {
    if (!r || typeof r !== "object" || r._section || r._pin) return null;
    if (r.report_date && r.symbol) return "earnings";
    if (r.ex_dividend_date && r.symbol) return "dividend";
    if (r.date && r.event) return "economic";
    return null;
  }
  function icsEsc(v) { return String(v == null ? "" : v).replace(/\\/g, "\\\\").replace(/;/g, "\\;").replace(/,/g, "\\,").replace(/\r\n|\r|\n/g, "\\n"); }
  /** Fold a content line at 75 octets (UTF-8), continuation lines start with one space. */
  function icsFold(line) {
    var out = [], cur = "", bytes = 0;
    for (var i = 0; i < line.length; i++) {
      var ch = line.charAt(i), code = line.charCodeAt(i);
      if (code >= 0xd800 && code <= 0xdbff && i + 1 < line.length) { ch += line.charAt(++i); }
      var b = code < 0x80 ? 1 : code < 0x800 ? 2 : ch.length > 1 ? 4 : 3;
      if (bytes + b > (out.length ? 74 : 75)) { out.push(cur); cur = ""; bytes = 0; }
      cur += ch; bytes += b;
    }
    out.push(cur);
    return out.join("\r\n ");
  }
  function icsHash(s) {
    var h = 5381;
    for (var i = 0; i < s.length; i++) h = ((h << 5) + h + s.charCodeAt(i)) >>> 0;
    return h.toString(36);
  }
  function pad2(n) { return (n < 10 ? "0" : "") + n; }
  function icsNextDay(y, m, d) {
    var t = new Date(Date.UTC(y, m - 1, d + 1));
    return t.getUTCFullYear() + pad2(t.getUTCMonth() + 1) + pad2(t.getUTCDate());
  }
  function icsStamp(d) {
    return d.getUTCFullYear() + pad2(d.getUTCMonth() + 1) + pad2(d.getUTCDate()) + "T" + pad2(d.getUTCHours()) + pad2(d.getUTCMinutes()) + pad2(d.getUTCSeconds()) + "Z";
  }
  function icsVal(v) {
    if (v == null || v === "") return "";
    if (typeof v === "object" && v.value != null) v = v.value;
    return typeof v === "number" ? (isFinite(v) ? String(+v.toFixed(6)) : "") : String(v);
  }
  /**
   * Calendar rows (earnings: report_date + symbol; dividends: ex_dividend_date + symbol; economic: date + event) as an
   * RFC 5545 VCALENDAR: CRLF lines folded at 75 octets, escaped text, a stable UID per event. Rows without a valid
   * ISO date are skipped. opts: { name, stamp (Date or ISO text for DTSTAMP) }. Returns "" when no row is an event.
   */
  T.calendarToICS = function (rows, opts) {
    opts = opts || {};
    var st = opts.stamp ? new Date(opts.stamp) : new Date();
    var stamp = icsStamp(isNaN(st.getTime()) ? new Date() : st);
    var events = [], timed = false, seen = {};
    (rows || []).forEach(function (r) {
      var kind = icsKind(r);
      if (!kind) return;
      var raw = String(kind === "earnings" ? r.report_date : kind === "dividend" ? r.ex_dividend_date : r.date);
      var m = ICS_DAY.exec(raw);
      if (!m) return;
      var y = +m[1], mo = +m[2], d = +m[3];
      var chk = new Date(Date.UTC(y, mo - 1, d));
      if (chk.getUTCFullYear() !== y || chk.getUTCMonth() !== mo - 1 || chk.getUTCDate() !== d) return;
      var day = m[1] + m[2] + m[3], ev = ["BEGIN:VEVENT"], summary, desc = [], key;
      if (kind === "economic" && m[4] != null && +m[4] < 24 && +m[5] < 60) {
        var startMin = +m[4] * 60 + +m[5], endMin = startMin + 30, endDay = day;
        if (endMin >= 1440) { endMin -= 1440; endDay = icsNextDay(y, mo, d); }
        ev.push("DTSTART;TZID=America/New_York:" + day + "T" + m[4] + m[5] + (m[6] || "00"));
        ev.push("DTEND;TZID=America/New_York:" + endDay + "T" + pad2(Math.floor(endMin / 60)) + pad2(endMin % 60) + (m[6] || "00"));
        timed = true;
      } else {
        ev.push("DTSTART;VALUE=DATE:" + day);
        ev.push("DTEND;VALUE=DATE:" + icsNextDay(y, mo, d));
      }
      if (kind === "earnings") {
        var sym = String(r.symbol).toUpperCase();
        summary = sym + " Earnings" + (r.name ? " (" + icsVal(r.name) + ")" : "");
        if (icsVal(r.reporting_time)) desc.push("Reporting time: " + icsVal(r.reporting_time));
        if (icsVal(r.eps_consensus)) desc.push("EPS consensus: " + icsVal(r.eps_consensus));
        if (icsVal(r.period_ending)) desc.push("Period ending: " + icsVal(r.period_ending));
        key = "earn|" + sym + "|" + day;
      } else if (kind === "dividend") {
        var dsym = String(r.symbol).toUpperCase(), amt = icsVal(r.amount != null ? r.amount : r.dividend), ccy = icsVal(r.currency);
        summary = dsym + " Ex-Dividend" + (amt ? " (" + (ccy ? ccy + " " : "") + amt + ")" : "");
        if (r.name) desc.push(icsVal(r.name));
        if (icsVal(r.record_date)) desc.push("Record date: " + icsVal(r.record_date));
        if (icsVal(r.payment_date)) desc.push("Payment date: " + icsVal(r.payment_date));
        key = "div|" + dsym + "|" + day;
      } else {
        var country = icsVal(r.country);
        summary = (country ? country + ": " : "") + icsVal(r.event);
        [["Importance", r.importance], ["Consensus", r.consensus], ["Previous", r.previous], ["Actual", r.actual]].forEach(function (p) {
          var v = icsVal(p[1]);
          if (v) desc.push(p[0] + ": " + v);
        });
        key = "eco|" + raw + "|" + country + "|" + icsVal(r.event);
      }
      var uid = kind + "-" + day + "-" + icsHash(key);
      if (seen[uid]) uid += "-" + (++seen[uid]); else seen[uid] = 1;
      ev.push("UID:" + uid + "@libre-terminal");
      ev.push("DTSTAMP:" + stamp);
      ev.push("SUMMARY:" + icsEsc(summary));
      if (desc.length) ev.push("DESCRIPTION:" + icsEsc(desc.join("\n")));
      ev.push("TRANSP:TRANSPARENT");
      ev.push("END:VEVENT");
      events.push(ev);
    });
    if (!events.length) return "";
    var lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Libre Terminal//Calendar//EN", "CALSCALE:GREGORIAN", "METHOD:PUBLISH"];
    if (opts.name) lines.push("X-WR-CALNAME:" + icsEsc(opts.name));
    if (timed) lines.push("BEGIN:VTIMEZONE", "TZID:America/New_York",
      "BEGIN:DAYLIGHT", "TZOFFSETFROM:-0500", "TZOFFSETTO:-0400", "TZNAME:EDT", "DTSTART:20070311T020000", "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU", "END:DAYLIGHT",
      "BEGIN:STANDARD", "TZOFFSETFROM:-0400", "TZOFFSETTO:-0500", "TZNAME:EST", "DTSTART:20071104T020000", "RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU", "END:STANDARD",
      "END:VTIMEZONE");
    events.forEach(function (ev) { lines = lines.concat(ev); });
    lines.push("END:VCALENDAR");
    return lines.map(icsFold).join("\r\n") + "\r\n";
  };
  T.isCalendarRow = function (r) { return !!icsKind(r); };

  // comps summary rows (pinned): which statistic a row holds; an older /x/comps sends only the "Peer median" row
  var STAT_KINDS = { median: 1, trimmed: 1, mean: 1, high: 1, low: 1 };
  function statOf(r) {
    if (!r || !r._pin) return null;
    if (r._stat && STAT_KINDS[r._stat]) return r._stat;
    return !r._stat && r.name === "Peer median" ? "median" : null;
  }
  function statOver(kind, vals) {
    if (!vals.length) return null;
    if (kind === "high") return Math.max.apply(null, vals);
    if (kind === "low") return Math.min.apply(null, vals);
    if (kind === "mean") return vals.reduce(function (a, b) { return a + b; }, 0) / vals.length;
    var s = vals.slice().sort(function (a, b) { return a - b; }), k = s.length >> 1;
    if (kind === "trimmed") {   // 20% trimmed mean, as comps.py: floor(0.2 x n) values left out at each end
      var t = Math.floor(s.length * 0.2), kept = s.slice(t, s.length - t);
      if (!kept.length) kept = s;
      return kept.reduce(function (a, b) { return a + b; }, 0) / kept.length;
    }
    return s.length % 2 ? s[k] : (s[k - 1] + s[k]) / 2;
  }

  /** Black or white, whichever reads better on this colour (one of the two always has a contrast of 4.5 or more). */
  function inkOn(hex) {
    var m = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex || "");
    if (!m) return "#fff";
    var l = [0.2126, 0.7152, 0.0722].reduce(function (sum, k, i) { var x = parseInt(m[i + 1], 16) / 255; return sum + k * (x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4)); }, 0);
    return 1.05 / (l + 0.05) >= 4.5 ? "#fff" : "#000";
  }

  /** The words of a coded value (terminal/columns.py LABELS), or "". */
  function labelOf(def, v) { return typeof v === "string" && def && def.labels && Object.prototype.hasOwnProperty.call(def.labels, v) ? def.labels[v] : ""; }

  function codedAs(c, def, v) { return labelOf(def, v) || (/(^|_)pair$/.test(c.field) && /^[a-z0-9]+_[a-z0-9]+$/.test(v) ? v.toUpperCase().replace("_", "/") : "") || (typeof v === "string" && !(def && def.labels) && v.indexOf("_") > 0 && !CODES.test(c.field) && T.sayWord(v, c.field)) || ""; }

  // A figure sent as text (the economic calendar's "-0.40%", "1,204K", "<0.1"): the whole text is one number, or a range of two,
  // with its comparison, sign, currency, unit and a note in brackets. A date, a tenor or a count of days is not one.
  var FIGURE = (function () {
    var ccy = "(?:[A-Z]{0,3}[$€£¥]|(?:USD|EUR|GBP|JPY|CAD|CHF|AUD)(?=[\\s\\d.+−-]))?", sign = "[-−–+±]?", per = "(?:\\s?(?:[ymq]\\/[ymq]|[YMQ]o[YMQ]|p\\.a\\.))?";
    var one = "(?:<=|>=|[<>≤≥~≈])?\\s?\\(?" + sign + "\\s?" + ccy + "\\s?" + sign + "(?:\\d+(?:,\\d+)*(?:\\.\\d+)?|\\.\\d+)\\s?(?:%|‰|x|bps?|pp|pts?|[KMBTmbt]n?|k)?(?:\\s(?:USD|EUR|GBP|JPY|CAD|CHF|AUD))?" + per + "\\)?";
    return new RegExp("^" + one + "(?:(?:\\s?(?:–|to)\\s?|-)" + one + ")?(?:\\s*\\([^)]*\\))?$");
  })();
  var NOT_FIGURE = /^\d[Mm]$|^\d{4}\s?–\s?\d{2,4}$|^\d+-\d+$/;      // a tenor (3M), a span of years, a month (2026-12) or a bare pair
  T.isFigure = function (text) { text = String(text).trim(); return FIGURE.test(text) && !NOT_FIGURE.test(text); };
  /** Where the text of a cell starts on screen, by its characters: a line of its own (.cw) is as wide as the cell, its word is not. */
  function textLeft(td) {
    var left = Infinity, walk = document.createTreeWalker(td, NodeFilter.SHOW_TEXT), at = document.createRange(), t;
    while ((t = walk.nextNode())) {
      at.selectNodeContents(t);
      [].forEach.call(at.getClientRects(), function (r) { if (r.width) left = Math.min(left, r.left); });
    }
    return left;
  }

  /** The words a row's figure needs beside it ("midpoint", "upper bound"), or "": def.word is {field, is, text}, or a list of them. */
  function wordOf(def, row) {
    var hit = def && def.word && [].concat(def.word).filter(function (w) { return row && row[w.field] === w.is; })[0];
    return hit ? hit.text : "";
  }
  /**
   * What a file must say about the figures in it, which on screen is a hover or a word beside them: the columns not shown that
   * explain a shown one (its tipField, or their own explains: [fields]), and a column of the words where no column says it.
   * Only what some exported row fills.
   */
  function explaining(all, shown, rows) {
    var has = {}, on = {}, out = [];
    shown.forEach(function (c) { on[c.field] = 1; if (c.def.tipField) has[c.def.tipField] = 1; });
    all.forEach(function (c) {
      if (on[c.field] || !(has[c.field] || (c.def.explains || []).some(function (f) { return on[f]; }))) return;
      if (rows.some(function (r) { return r[c.field] != null && r[c.field] !== ""; })) out.push({ name: c.name, of: function (r) { return r[c.field]; } });
    });
    shown.forEach(function (c) {
      if (c.def.word && !c.def.tipField && rows.some(function (r) { return wordOf(c.def, r); })) out.push({ name: c.name + " basis", of: function (r) { return wordOf(c.def, r); } });
    });
    return out;
  }

  T.table = function (host, opts) {
    var baseRows = T.normalizeRows(opts.data).map(T.rowUnits);
    // comps: summary rows are recomputed when the owner leaves a peer out, so the table keeps its own copies
    var hasStats = baseRows.some(function (r) { return statOf(r); });
    var statRows = [], statOrig = [], peerRows = [], excl = [];
    if (hasStats) {
      baseRows = baseRows.map(function (r) { return statOf(r) ? Object.assign({}, r) : r; });
      statRows = baseRows.filter(function (r) { return statOf(r); });
      statOrig = statRows.map(function (r) { return Object.assign({}, r); });
      peerRows = baseRows.filter(function (r) { return r && !r._hl && !r._pin && !r._section; });
    }
    function recomputeStats() {
      if (!excl.length) { statRows.forEach(function (r, i) { Object.keys(r).forEach(function (k) { delete r[k]; }); Object.assign(r, statOrig[i]); }); return; }
      var kept = peerRows.filter(function (r) { return excl.indexOf(r) < 0; });
      var fields = {};
      peerRows.concat(statOrig).forEach(function (r) {
        Object.keys(r).forEach(function (k) { if (k.charAt(0) !== "_" && typeof r[k] === "number") fields[k] = 1; });
      });
      statRows.forEach(function (r, i) {
        var kind = statOf(statOrig[i]);
        Object.keys(fields).forEach(function (f) {
          var vals = [];
          kept.forEach(function (p) { var v = p[f]; if (typeof v === "number" && isFinite(v)) vals.push(v); });
          r[f] = statOver(kind, vals);
        });
        Object.keys(statOrig[i]).forEach(function (k) {
          if (statOrig[i][k] === "Peer median") r[k] = "Peer median (" + kept.length + "/" + peerRows.length + ")";
        });
      });
    }
    var baseCols = buildColumns(baseRows, opts.colDefs, opts.spec);
    var state = { filter: "", sortField: null, sortDir: 0, transposed: false, wl: null };
    var view = { rows: [], cols: [] };
    var wrap = el("div", { class: "tv" });
    var table = el("table"), thead = el("thead"), tbody = el("tbody");
    table.appendChild(thead); table.appendChild(tbody); wrap.appendChild(table);
    host.appendChild(wrap);
    var popLine = null;                         // comps: who the summary rows are made of, when it is not every peer shown
    var rendered = 0, CHUNK = 120;
    /**
     * Scrolled sideways, a figure half under the pinned columns would lose its minus sign (-88.88% read 88.88%): it is
     * hidden whole, with a mark, until it fits. The second pinned column stands beside the first, not on it.
     */
    function guardCut() {
      var pins = thead.querySelectorAll("th.pin"), box = wrap.getBoundingClientRect();
      if (!box.width) return;
      if (pins.length > 1) wrap.style.setProperty("--pin2", pins[0].getBoundingClientRect().width + "px");
      [].forEach.call(tbody.querySelectorAll("td.cut"), function (td) { td.classList.remove("cut"); });
      if (!wrap.scrollLeft) return;
      var edge = box.left + wrap.clientLeft;
      [].slice.call(pins, 0, 2).forEach(function (th) { edge = Math.max(edge, th.getBoundingClientRect().right); });
      var under = [].filter.call(thead.querySelectorAll("th"), function (th) { if (th === pins[0] || th === pins[1]) return false; var r = th.getBoundingClientRect(); return r.left < edge && r.right > edge; })[0];
      if (!under) return;
      var at = under.cellIndex, rows = tbody.rows, lo = 0, hi = rows.length;
      while (lo < hi) { var mid = (lo + hi) >> 1; if (rows[mid].getBoundingClientRect().bottom < box.top) lo = mid + 1; else hi = mid; }
      var cut = [];
      function look(row) {
        var td = row && row.cells[at];
        if (!td || td.classList.contains("null") || !td.firstChild) return;
        var word = td.querySelector(".cw");
        if (!td.classList.contains("n") && !T.isFigure(td.textContent.slice(word ? word.textContent.length : 0))) return;
        if (textLeft(td) < edge) cut.push(td);
      }
      for (; lo < rows.length && rows[lo].getBoundingClientRect().top <= box.bottom; lo++) look(rows[lo]);
      if (pinCount === 1) look(rows[rows.length - 1]);              // a single summary row stays at the bottom of the card
      cut.forEach(function (td) { td.classList.add("cut"); });
    }

    var hasSections = baseRows.some(function (r) { return r && r._section; });
    var defaultVis = defaultColumns(baseCols, baseRows, Object.assign({}, opts, { cols: null }), opts.spec);
    var visCols = defaultColumns(baseCols, baseRows, opts, opts.spec);
    function pinFirst(list) {
      list = list.filter(function (c) { return c.pin; }).concat(list.filter(function (c) { return !c.pin; }));
      // a wide list keeps its first column (name, ticker, date) in view while scrolling sideways
      if (list.length > 5 && !list[0].pin && list[0].type !== "number") list[0].pin = true;
      return list;
    }
    var subjectCol = visCols.subject;
    visCols = pinFirst(visCols);
    // _hl marks the subject row (highlighted); _pin marks summary rows (median...) that stay at the bottom whatever the sort
    var hasMarks = baseRows.some(function (r) { return r && (r._hl || r._pin); });
    var pinCount = baseRows.filter(function (r) { return r && r._pin; }).length;
    var dataCount = baseRows.filter(function (r) { return !r._section && !r._pin && !r._node; }).length;
    var special = visCols.some(function (c) { return /sparkline|heat|range/.test(String(c.def.renderFn)); });
    var canTranspose = !opts.noTranspose && !hasSections && !special && baseRows.length >= 1 && baseRows.length <= 60 && visCols.length >= 3;
    // Responsive boards (P4): step columns down across 3 width tiers so boards avoid horizontal scroll at 1440 px
    // while keeping the full column set in the column picker.
    var tier = opts.narrow === true ? 1 : Number(opts.narrow || 0);
    var NARROW_1 = /^(m3|symbol|currency|quote)$/;
    var NARROW_2 = /^(m3|symbol|currency|quote|range52|w1|m1)$/;
    var NARROW_3 = /^(m3|symbol|currency|quote|range52|w1|m1|spark|y1)$/;
    var chgRedundant = baseRows.every(function (r) { return r._section || r.chg == null || (typeof r.chg_pct === "number" && !(r._fmt && r._fmt.chg && r._fmt.chg.suffix)); });
    // a narrow board without a sparkline (three cards across at 1280 px with the sidebar open, about 300 px) sheds the
    // secondary columns instead of clipping YTD at the right edge; the column picker still has them. Only boards (a
    // w1 / m1 / range52 column): a quote, comps or fund table keeps its currency column at any width.
    var NARROW_PLAIN = /^(currency|w1|m1|m3|range52)$/;
    var isBoard = visCols.some(function (c) { return /^(w1|m1|range52)$/.test(c.field); });
    function shownCols() {
      if (tier >= 3 && isBoard && !(opts.cols && opts.cols.length) && !visCols.some(function (c) { return c.def.renderFn === "sparkline"; })) {
        var keep = visCols.filter(function (c) { return !NARROW_PLAIN.test(c.field); });
        return keep.length >= 3 ? keep : visCols;
      }
      if (!tier || (opts.cols && opts.cols.length) || !visCols.some(function (c) { return c.def.renderFn === "sparkline"; })) return visCols;
      var drop = tier >= 3 ? NARROW_3 : tier === 2 ? NARROW_2 : NARROW_1;
      var kept = visCols.filter(function (c) {
        if (tier >= 3 && c.field === "w1" && chgRedundant) return true;
        return !drop.test(c.field) && !(c.field === "chg" && chgRedundant);
      });
      return kept.length >= 3 ? kept : visCols;
    }
    // only a single-row record opens flipped; a multi-row schedule (even 2-3 periods) reads down, as sent (manual flip stays in "⋯")
    state.transposed = canTranspose && !hasMarks && baseRows.length === 1 && visCols.length >= 6;
    if (opts.dense) wrap.classList.add("dense");

    function upcomingOnly(sc) {
      var today = T.marketDate ? T.marketDate() : new Date().toISOString().slice(0, 10);   // calendars list U.S. dates: New York's today
      var upcoming = baseRows.filter(function (r) { return String(r[sc.field] || "").slice(0, 10) >= today; });
      if (upcoming.length) { baseRows = upcoming; dataCount = baseRows.filter(function (r) { return !r._section && !r._pin; }).length; }
      else if (baseRows.length && opts.onNoUpcoming) {
        // nothing from today on: the past rows stay, but the card says the source has not moved on (never silently)
        var last = baseRows.map(function (r) { return String(r[sc.field] || "").slice(0, 10); }).filter(Boolean).sort().pop();
        if (last) opts.onNoUpcoming(last);
      }
    }
    var initSort = baseCols.filter(function (c) { return c.sort; })[0];
    if (initSort) { state.sortField = initSort.field; state.sortDir = initSort.sort === "desc" ? -1 : 1; }
    // a card may open sorted its own way ("date:asc") and, for calendars, from today on ("since": "today")
    if (opts.sort) {
      // "date:desc,holdings:desc": the second key orders rows that tie on the first (the newest month, largest first)
      var sorts = String(opts.sort).split(","), sp = sorts[0].split(":"), sf = sp[0];
      if (sorts[1]) {
        var tp = sorts[1].split(":"), tc = baseCols.filter(function (c) { return c.field === tp[0]; })[0];
        if (tc) state.then = { field: tc.field, dir: tp[1] === "desc" ? -1 : 1 };
      }
      var sc = baseCols.filter(function (c) { return c.field === sf; })[0]
        || (sf === "percent_change" ? baseCols.filter(function (c) { return c.field === "change_percent"; })[0] : null);
      if (sc) {
        state.sortField = sc.field; state.sortDir = sp[1] === "desc" ? -1 : 1;
        if (opts.since === "today" && sc.type === "date") upcomingOnly(sc);
      }
    } else if ((!initSort || opts.calendar) && !opts.curated && !hasSections && !hasMarks && baseRows.length > 1) {
      // dated lists open newest first; curves by expiry (nearest first); calendars from today on, soonest first
      var lead = visCols.slice(0, 4);
      // an expiry-like column is a curve only when most of its dates lie ahead AND the table doesn't already lead
      // with a trade/auction date column (FX Option Trades, Treasury Auctions open newest first; review F2)
      var leadDate = lead[0] && (lead[0].type === "date" || DATEISH.test(lead[0].field)) && !EXPIRY.test(lead[0].field);
      var today0 = T.marketDate ? T.marketDate() : new Date().toISOString().slice(0, 10);
      var ex = leadDate ? null : lead.filter(function (c) {
        if (!EXPIRY.test(c.field)) return false;
        var vals = baseRows.map(function (r) { return String(r[c.field] || "").slice(0, 10); }).filter(function (v) { return DATE_RE.test(v); });
        return !vals.length || vals.filter(function (v) { return v >= today0; }).length * 2 >= vals.length;
      })[0];
      var dc = ex || lead.filter(function (c) { return c.type === "date" || DATEISH.test(c.field); })[0];
      if (dc) {
        var asc = !!ex || !!opts.calendar;
        state.sortField = dc.field; state.sortDir = asc ? 1 : -1;
        if (opts.calendar && dc.type === "date") upcomingOnly(dc);
      }
    }

    var symField = (baseCols.filter(function (c) { return /^(symbol|ticker)$/i.test(c.field); })[0] || {}).field || null;
    /** The rows of the active watchlist only ("My list"); summary rows stay, section headers go. */
    function wlRows(rows) {
      if (!state.wl) return rows;
      return rows.filter(function (r) {
        if (r._section) return false;
        if (r._pin) return true;
        var s = r[symField];
        return s != null && state.wl[String(s).trim().toUpperCase()] === 1;
      });
    }
    function filtered() {
      var q = state.filter.trim().toLowerCase();
      if (!q) return wlRows(opts.hidden ? baseRows.filter(function (r) { return !opts.hidden(r); }) : baseRows);
      var terms = q.split(/\s+/);
      var above = false;
      return wlRows(baseRows).filter(function (r) {
        if (r._node) return above && !!r._open && r._open();
        above = false;
        if (r._section) return false;
        if (r._pin) return true;
        var hay = "";
        for (var i = 0; i < visCols.length; i++) {
          var v = r[visCols[i].field];
          if (v != null) hay += " " + (typeof v === "object" ? JSON.stringify(v) : v);
          if (r._text && r._text[visCols[i].field]) hay += " " + r._text[visCols[i].field];
          hay += " " + codedAs(visCols[i], visCols[i].def, v);
        }
        hay = hay.toLowerCase();
        return (above = terms.every(function (t) { return hay.indexOf(t) >= 0; }));
      });
    }

    function compute() {
      var rows = state.transposed && canTranspose ? wlRows(baseRows) : filtered();
      if (state.transposed && canTranspose) {
        var hk = null;
        for (var i = 0; i < HEADER_KEYS.length && !hk; i++) {
          var k = HEADER_KEYS[i];
          if (rows.length && rows.every(function (r) { return r[k] != null && r[k] !== ""; })) {
            var uniq = {}; rows.forEach(function (r) { uniq[r[k]] = 1; });
            if (Object.keys(uniq).length === rows.length) hk = k;
          }
        }
        var src = rows.slice(), hClock = !!hk && T.hasClock(rows, hk);
        if (hk && src.length && DATE_RE.test(String(src[0][hk]))) src.sort(function (a, b) { return cmp(a[hk], b[hk]); });
        var cols = [{ field: "__f", name: hk ? pretty(hk) : "Field", type: "text", pin: true, def: {} }];
        src.forEach(function (r, j) {
          cols.push({ field: "c" + j, name: hk ? T.fmtDate(r[hk], hClock) : (src.length > 1 ? "#" + (j + 1) : "Value"), type: "mixed", def: {}, perRow: true, src: r });
        });
        var out = [], numRows = 0, txtRows = 0;
        visCols.forEach(function (c) {
          if (c.field === hk) return;
          var row = { __f: c.name, __col: c };
          var any = false;
          src.forEach(function (r, j) { row["c" + j] = r[c.field]; if (r[c.field] != null && r[c.field] !== "") any = true; });
          if (any) { out.push(row); if (c.type === "number") numRows++; else txtRows++; }
        });
        var numHead = numRows >= txtRows;
        cols.forEach(function (c) { if (c.perRow) c.numHead = numHead; });
        var outTotal = out.length, q = state.filter.trim().toLowerCase();
        if (q) {
          var terms = q.split(/\s+/);
          out = out.filter(function (r) {
            var hay = String(r.__f || "");
            for (var j = 0; j < src.length; j++) { var rv = r["c" + j]; if (rv != null) hay += " " + (typeof rv === "object" ? JSON.stringify(rv) : rv); }
            hay = hay.toLowerCase();
            return terms.every(function (t) { return hay.indexOf(t) >= 0; });
          });
        }
        view = { rows: out, cols: cols, transposed: true, totalFields: outTotal };
      } else {
        var sorted = rows;
        visCols.forEach(function (c) {
          if (c.def.renderFn !== "heat") return;
          var vals = [];
          rows.forEach(function (r) { var v = r[c.field]; if (typeof v === "number" && isFinite(v) && !(r._fmt && r._fmt[c.field])) vals.push(Math.abs(v)); });
          vals.sort(function (a, b) { return a - b; });
          c.heatMax = vals.length ? vals[Math.min(vals.length - 1, Math.floor(vals.length * 0.9))] || vals[vals.length - 1] : 0;   // 90th percentile, so one outlier does not wash out the rest
        });
        if (state.sortField && state.sortDir) {
          var f = state.sortField, d = state.sortDir;
          var sc = baseCols.filter(function (c) { return c.field === f; })[0], sdef = (sc && sc.def) || {}, skey = colUnit(sdef, f, rows);
          // rows in the column's own unit first, then each other unit as its own block (bp after %), empties last
          var keyed = rows.filter(function (r) { return !r._section && !r._pin; }).map(function (r) {
            var v = r[f], u = unitOf(rowDef(r, f, sdef)), num = typeof v === "number" && isFinite(v);
            return { r: r, empty: v == null || v === "", g: num && u.key !== skey ? "1" + u.key : "0", v: num ? v * u.factor : v };
          });
          sorted = keyed.sort(function (a, b) {
            if (a.empty || b.empty) return a.empty === b.empty ? 0 : a.empty ? 1 : -1;
            if (a.g !== b.g) return a.g < b.g ? -1 : 1;
            var t = state.then;
            return d * cmp(a.v, b.v) || (t && t.field !== f ? t.dir * cmp(a.r[t.field], b.r[t.field]) : 0);
          }).map(function (k) { return k.r; }).concat(rows.filter(function (r) { return r._pin; }));
        }
        view = { rows: sorted, cols: shownCols(), transposed: false };
      }
    }

    function cell(row, c) {
      var v = row[c.field];
      var colMeta = c.perRow ? row.__col : c;       // transposed: format by the original column
      var def = (colMeta && colMeta.def) || {};
      // a row may carry its own unit for a column (a yield row on a board shows changes in bp, not percent)
      var rowFmt = !c.perRow && row._fmt && row._fmt[c.field];
      if (rowFmt) def = Object.assign({}, def, rowFmt);
      var type = c.perRow ? (colMeta.type === "number" || typeof v === "number" ? "number" : colMeta.type) : c.type;
      var td = document.createElement("td");
      var cls = c.pin ? "pin" : "";
      if (v == null || v === "" || v === "N/A") {
        var ntip = !c.perRow && def.tipField && row[def.tipField] ? String(row[def.tipField]) : "";
        td.className = cls + (type === "number" ? " n" : "") + " null" + (ntip ? " has-tip" : "");
        var nwhy = !c.perRow && row._why && row._why[c.field];
        if (nwhy) td.className += " why";
        if (nwhy || ntip) td.title = nwhy || ntip;
        td.textContent = c.field === "__f" ? "" : !c.perRow && row._text && row._text[c.field] || "–";      // "n.m." says more than a dash
        return td;
      }
      // a readable form of what the source wrote (a filed name, a stake that is gone), for the eye only: sorting, links and exports use the row's value
      var said = !c.perRow && row._text && row._text[c.field];
      // a code in words (strong_buy: Strong buy), in the same way
      var coded = codedAs(c, def, v);
      var wid = opts.sourceCard && opts.sourceCard.widgetId || "";
      if (wid === "imf_portwatch_disruption_events_imf_obb" && /^(eventid|eventname)$/.test(c.field)) {
        def = { renderFn: "cellOnClick", renderFnParams: { groupBy: { paramName: "event_id", valueField: "eventid" } } };
      }
      if ((wid === "economy_shipping_port_info_imf_obb" && /^(port_name|port_code)$/.test(c.field)) ||
          (wid === "imf_portwatch_disruption_sankey_imf_obb" && /^(source|target)_port(_id)?$/.test(c.field))) {
        var portField = c.field.startsWith("port_") ? "port_code" : c.field.split("_")[0] + "_port_id";
        if (row[portField]) def = { renderFn: "cellOnClick", renderFnParams: { groupBy: { paramName: "port_code", valueField: portField } } };
      }
      if (wid === "ustreasury_recipient_search_us_treasury_obb" && c.field === "name")
        def = { renderFn: "cellOnClick", renderFnParams: { groupBy: { paramName: "recipient_id", valueField: "recipient_id" } } };
      if (/^ustreasury_(award_search|recipient_awards)_/.test(wid) && c.field === "recipient_name" && row.recipient_id)
        def = { renderFn: "cellOnClick", renderFnParams: { groupBy: { paramName: "recipient_id", valueField: "recipient_id" } } };
      if (wid === "ustreasury_spending_explorer_us_treasury_obb" && c.field === "name" && row.code && opts.sourceCard.params && opts.sourceCard.params.explorer_type === "agency")
        def = { renderFn: "cellOnClick", renderFnParams: { groupBy: { paramName: "agency", valueField: "name" } } };
      if (/^ustreasury_(award_search|recipient_awards)_/.test(wid) && /^(award_number|award_id|description)$/.test(c.field) && row.award_id)
        def = { renderFn: "cellOnClick", renderFnParams: { groupBy: { paramName: "award_id", valueField: "award_id" } } };
      if (/^uscongress_/.test(wid) && !c.perRow) {
        // the source's own tables: a bill, a member and a law open from their name as well as from their code, and codes read as people write them
        var law = (c.field === "title" || c.field === "law_id") && row.law_id, bill = !law && (c.field === "bill_id" || c.field === "title" || c.field === "amended_bill") && (row.bill_id || (row.amended_bill && T.billId((row.congress || "") + "-" + row.amended_bill)));
        var opens = law ? ["law_id", row.law_id] : bill ? ["bill_id", bill] : c.field === "name" && row.bioguide_id ? ["bioguide_id", row.bioguide_id] :
          c.field === "amendment_id" ? ["amendment_id", v] : c.field === "title" && row.package_id ? ["package_id", row.package_id] : null;
        if (opens) {
          var words = c.field === "title" || c.field === "name" ? String(v) : T.idLabel(opens[0], opens[1]);
          td.className = cls + " click"; td.tabIndex = -1; td.textContent = words.length > 160 ? words.slice(0, 160) + "…" : words; td.title = words;
          td.addEventListener("click", function () { if (opts.onAction) opts.onAction(opens[0], opens[1], row); });
          return td;
        }
      }
      if ((wid === "economy_fred_search_fred_obb" && c.field === "series_id") ||
          (wid === "economy_survey_bls_search_bls_obb" && c.field === "symbol")) {
        td.className = cls + " click"; td.tabIndex = -1; td.textContent = v + " · Chart";
        td.addEventListener("click", function () { opts.onAction("chart_series", v, row); });
        return td;
      }
      if (c.field === "expiration" && /^(derivatives_options_chains_(yfinance|cboe)|cboe_options_(straddle|strangle|spreads))_/.test(wid)) {
        def = { renderFn: "cellOnClick", renderFnParams: { groupByParamName: "option_expiration" } };
      }
      if (def.hist && Array.isArray(v)) { td.className = cls + " spark"; td.appendChild(history(v, def.hist)); return td; }
      if (def.renderFn === "sparkline" && Array.isArray(v)) { td.className = cls + " spark"; td.appendChild(sparkline(v, row._fmt && row._fmt.spark && row._fmt.spark.bp, row._fmt && row._fmt.spark && row._fmt.spark.pct)); return td; }
      if (def.renderFn === "range" && typeof v === "number") {
        td.className = cls + " rng";
        td.title = row._rangeTip || "52-week low " + T.fmtNum(row.low52) + " · high " + T.fmtNum(row.high52) + " · position " + v + "%";
        td.appendChild(el("span", { class: "rng-track" }, el("i", { style: { left: Math.max(0, Math.min(100, v)) + "%" } })));
        return td;
      }
      if (def.renderFn === "heat" && typeof v === "number") {
        var mx = (rowFmt && rowFmt.heatScale) || (c.perRow ? 0 : c.heatMax) || Math.abs(v) || 1;
        var a = (0.10 + 0.55 * Math.min(1, Math.abs(v) / mx)).toFixed(2);
        var heat = T.fmtNum(v, def), nil = !/[1-9]/.test(heat);                   // shown as zero: no sign, no colour
        td.className = cls + " n heat";
        td.style.background = nil ? "" : v > 0 ? "rgba(12,163,12," + a + ")" : "rgba(208,59,59," + a + ")";
        td.textContent = (v > 0 && !nil ? "+" : "") + heat;
        td.title = String(v);
        return td;
      }
      if (opts.sourceCard && opts.sourceCard.widgetId === "x_key_developments" && c.field === "exhibit" && row.exhibit) {
        td.appendChild(T.research.exhibit(row)); return td;
      }
      // Numeric agency identifiers follow the same click path as text IDs.
      if (typeof v === "number" && def.renderFn === "cellOnClick") v = String(v);
      if (typeof v === "number") {
        cls += " n";
        if (def.byPrice && Math.abs(row[def.byPrice]) >= 1 && Math.abs(v) >= 0.005) def = Object.assign({}, def, { finer: false });
        var num = T.fmtNum(v, def, view.transposed ? 1e6 : 1e9), flat = !/[1-9]/.test(num);     // shown as zero: neither up nor down
        td.textContent = (def.signed && v > 0 && !flat ? "+" : "") + num;
        if (def.paren && v < 0 && !flat) cls += " neg";         // statements: (1,234) in red
        var ftip = !c.perRow && def.tipField && row[def.tipField] ? String(row[def.tipField]) : "";
        td.title = ftip ? td.textContent + " — " + ftip : String(v);
        if (said) td.textContent = said;
        if (ftip) cls += " has-tip";
        var rf = def.renderFn;
        if (rf === "greenRed" || (Array.isArray(rf) && rf.indexOf("greenRed") >= 0)) cls += flat ? "" : v > 0 ? " pos" : v < 0 ? " neg" : "";
        // a figure coloured by another field of its row ({field, classes}): an earnings figure green / red as the source rates it
        if (rf === "textClass" && def.renderFnParams && def.renderFnParams.field && def.renderFnParams.classes && !c.perRow) {
          var nKey = String(row[def.renderFnParams.field]);
          var nc = Object.prototype.hasOwnProperty.call(def.renderFnParams.classes, nKey) ? def.renderFnParams.classes[nKey] : "";
          if (nc && /^[a-z][a-z0-9-]*$/.test(nc)) cls += " " + nc;
        }
        if (rf === "columnColor" && def.renderFnParams && def.renderFnParams.colorRules) {
          var rules = def.renderFnParams.colorRules;
          for (var i = 0; i < rules.length; i++) {
            var r = rules[i].range || {};
            var how = rules[i].condition, lim = rules[i].value;
            if (how === "between" ? v >= r.min && v <= r.max : how === "lt" ? v < lim : how === "lte" ? v <= lim : how === "gt" ? v > lim : how === "gte" ? v >= lim : how === "eq" && v === lim) {
              td.style.background = rules[i].color; td.style.color = inkOn(rules[i].color); break;
            }
          }
        }
      } else if (typeof v === "boolean") {
        td.textContent = v ? "Yes" : "No";
      } else if (noted(v)) {
        td.textContent = v.value == null ? "" : String(v.value);
        td.title = String(v.footnote || v.tooltip || v.note || "");
      } else if (typeof v === "object") {
        var js = JSON.stringify(v);
        td.textContent = js.length > 140 ? js.slice(0, 140) + "…" : js;
        td.title = js.slice(0, 2000);
      } else {
        var s = String(v);
        var url = T.safeUrl(s);
        var act = def.renderFn === "cellOnClick" && def.renderFnParams;
        if (act && act.groupBy && act.groupBy.valueField && !c.perRow && (row[act.groupBy.valueField] == null || row[act.groupBy.valueField] === "")) act = null;      // nothing to open: plain text
        if (act) {
          cls += " click"; td.tabIndex = -1;
          td.textContent = url ? (opts.opensHere && opts.opensHere(act.groupByParamName || (act.groupBy && act.groupBy.paramName), url) ? "Open" : "Open ↗") : said || s;      // the arrow only where the terminal is left
          td.title = said ? "Filed as " + s : s;
          var p = act.groupByParamName || (act.groupBy && act.groupBy.paramName);
          var vf = act.groupBy && act.groupBy.valueField;
          var val = vf && !c.perRow ? row[vf] : v;
          td.addEventListener("click", function () {
            var handled = p && opts.onAction ? opts.onAction(p, val, row) : false;
            if (!handled && url) window.open(url, "_blank", "noopener");
          });
          if (opts.onAction && !url) td.addEventListener("contextmenu", function (event) {
            var actions = T.entities.actions(T.entities.resolve(p, val, row, opts.sourceCard));
            if (!actions.length) return;
            event.preventDefault();
            T.menu(td, actions);
          });
        } else if (url) {
          var a = document.createElement("a");
          a.href = url; a.target = "_blank"; a.rel = "noopener noreferrer";
          var tail = url.replace(/[?#].*$/, "").replace(/\/+$/, "").split("/").pop();
          a.textContent = (def.linkLabel || (tail && tail.length < 40 ? tail : "link")) + " ↗";
          a.title = url;
          td.appendChild(a);
        } else {
          var isDate = type === "date" || DATE_RE.test(s);
          s = isDate ? T.fmtDate(s, c.clock) : s;
          if (isDate && opts.fromNow && tier >= 3 && s.length > 10) { td.title = s; s = s.slice(5); }      // a narrow calendar: the day and the hour, the year on hover
          // a source that writes the level of a row as ">  >  gold": the level as an indent
          var level = /^((?:>\s+)+)(?=\S)/.exec(s);
          if (level) { s = s.slice(level[1].length); td.style.paddingLeft = 8 + 14 * level[1].match(/>/g).length + "px"; }
          if (s.length > 160) { td.title = s.slice(0, 3000); s = s.slice(0, 160) + "…"; }
          td.textContent = said || coded || s;
          if (said) td.title = "Filed as " + s; else if (coded) td.title = s;
          if (!c.perRow && def.tipField && row[def.tipField]) { td.title = td.textContent + " — " + row[def.tipField]; cls += " has-tip"; }
          if (def.nm && s === "NM") { cls += " n nm"; td.title = def.nm; }             // not meaningful: in line with the figures, said on hover
          // a text cell coloured by its value, or by another field of its row ({field, classes: {value: class}}): the
          // economic calendar's importance, and its actual green / red as the source rates it against the consensus
          if (def.renderFn === "textClass" && def.renderFnParams && def.renderFnParams.classes && !c.perRow) {
            var tcKey = def.renderFnParams.field ? row[def.renderFnParams.field] : v;
            var tc = Object.prototype.hasOwnProperty.call(def.renderFnParams.classes, String(tcKey)) ? def.renderFnParams.classes[String(tcKey)] : "";
            if (tc && /^[a-z][a-z0-9-]*$/.test(tc)) cls += " " + tc;
          }
          if (def.renderFn === "hoverCard" && def.renderFnParams && def.renderFnParams.hoverCard && def.renderFnParams.hoverCard.markdown && !c.perRow) {
            var tip = String(def.renderFnParams.hoverCard.markdown).replace(/\{(\w+)\}/g, function (_, k) { return row[k] == null ? "" : row[k]; }).trim();
            if (tip) td.title = tip;
          }
        }
      }
      // what this row's figure is, beside it (in a narrow card above it): the midpoint or the upper bound of a target range
      var beside = wordOf(def, c.perRow ? c.src : row);
      if (beside) td.insertBefore(el("span", { class: "cw" }, beside + " "), td.firstChild);
      // why a cell has no figure, and what is to be known of one that has: said by the row itself, on hover
      var why = !c.perRow && row._why && row._why[c.field], mark = !c.perRow && row._marks && row._marks[c.field];
      if (why) { td.title = why; cls += " why"; }
      if (mark) { td.title = td.title + " — " + mark; cls += " marked"; }
      // a flipped record of figures: its few words stand in the same column edge as the figures
      if (c.perRow && c.numHead && !/(^| )n( |$)/.test(cls) && td.textContent.length <= 40) cls += " n";
      td.className = cls;
      return td;
    }

    function peerName(r) { return String(r.symbol || r.name || "peer"); }
    /** Who the summary rows are made of: null when it is every peer and all of them are on screen. */
    function population() {
      if (!hasStats || view.transposed) return null;
      var hid = peerRows.filter(function (r) { return view.rows.indexOf(r) < 0; });
      if (!excl.length && !hid.length) return null;
      var used = peerRows.filter(function (r) { return excl.indexOf(r) < 0; });
      return { used: used, hidden: hid, text: "Summary uses " + used.length + " of " + peerRows.length + " peers" + (hid.length ? " · " + hid.length + " hidden by filter" : "") };
    }
    function sayPopulation() {
      var p = population();
      if (!p) { if (popLine) popLine.textContent = ""; return; }
      if (!popLine) { popLine = el("div", { class: "comp-pop", role: "status" }); wrap.parentNode.insertBefore(popLine, wrap.nextSibling); }
      popLine.textContent = p.text;
      popLine.title = "In the summary: " + (p.used.map(peerName).join(", ") || "none") + (p.hidden.length ? "\nHidden by filter: " + p.hidden.map(peerName).join(", ") : "");
    }

    /** Comps: a peer can be left out of the summary rows (median, trimmed mean, mean, high, low); a view choice, never a layout edit. */
    function addExclude(tr, row) {
      var out = excl.indexOf(row) >= 0;
      if (out) tr.classList.add("comp-excl");
      var b = el("button", { type: "button", class: "comp-excl-btn", "aria-pressed": out ? "true" : "false",
        title: out ? "Include this peer in the summary rows" : "Leave this peer out of the summary rows",
        "aria-label": (out ? "Include " + peerName(row) + " in" : "Exclude " + peerName(row) + " from") + " summaries" }, out ? "○" : "●");
      b._peer = row;
      b.addEventListener("click", function (e) {
        e.stopPropagation(); e.preventDefault();
        var k = excl.indexOf(row);
        if (k >= 0) excl.splice(k, 1); else excl.push(row);
        recomputeStats();
        var top = wrap.scrollTop, left = wrap.scrollLeft;
        var shownRows = rendered;
        render();
        while (rendered < shownRows && rendered < view.rows.length) appendChunk();
        wrap.scrollTop = top; wrap.scrollLeft = left;
        var again = [].filter.call(tbody.querySelectorAll(".comp-excl-btn"), function (x) { return x._peer === row; })[0];
        if (again) again.focus({ preventScroll: true });
      });
      tr.firstChild.insertBefore(b, tr.firstChild.firstChild);
    }

    function appendChunk() {
      var end = Math.min(rendered + CHUNK, view.rows.length);
      var frag = document.createDocumentFragment();
      for (var i = rendered; i < end; i++) {
        var tr = document.createElement("tr");
        if (view.rows[i]._section) {
          tr.className = "sec";
          tr.appendChild(el("td", { colspan: view.cols.length }, el("span", null, view.rows[i]._section)));
        } else if (view.rows[i]._node) {
          tr.className = "node";
          tr.appendChild(el("td", { colspan: view.cols.length }, view.rows[i]._node()));
        } else {
          if (view.rows[i]._hl) tr.className = "hl";
          else if (view.rows[i]._pin) {
            var isFirstPin = i === 0 || !view.rows[i - 1]._pin;
            var subStat = view.rows[i]._stat === "mean" || view.rows[i]._stat === "high" || view.rows[i]._stat === "low";
            tr.className = "pinrow" + (pinCount === 1 ? " pin-one" : "") + (isFirstPin ? " pin-first" : "") + (subStat ? " pin-sub" : "");
          }
          else if (view.rows[i]._em) tr.className = view.rows[i]._em;          // statements: "sub" (subtotal) or "tot" (total)
          for (var j = 0; j < view.cols.length; j++) tr.appendChild(cell(view.rows[i], view.cols[j]));
          if (view.rows[i]._ind && tr.firstChild) tr.firstChild.classList.add("ind");
          if (hasStats && !view.transposed && tr.firstChild && peerRows.indexOf(view.rows[i]) >= 0) addExclude(tr, view.rows[i]);
        }
        if (opts.onRow) opts.onRow(tr, view.rows[i]);
        frag.appendChild(tr);
      }
      tbody.appendChild(frag);
      rendered = end;
      if (!tbody.querySelector('td.click[tabindex="0"]')) enter(tbody.querySelector("td.click"));
    }
    /** Names that open something, by keyboard: Tab comes to one of them, the arrows go to the others, Enter opens. One stop a table, so a
     *  list of 500 names does not stand between two cards. */
    function enter(td) {
      if (!td) return;
      tbody.querySelectorAll('td.click[tabindex="0"]').forEach(function (x) { x.tabIndex = -1; });
      td.tabIndex = 0;
    }
    tbody.addEventListener("focusin", function (e) { if (e.target.matches("td.click")) enter(e.target); });
    tbody.addEventListener("keydown", function (e) {
      var td = e.target;
      if (!td.matches("td.click") || e.ctrlKey || e.altKey || e.metaKey || e.shiftKey) return;
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); td.click(); return; }
      var to = null, tr = td.parentNode, step = { ArrowDown: "nextElementSibling", ArrowUp: "previousElementSibling" }[e.key], side = { ArrowRight: "nextElementSibling", ArrowLeft: "previousElementSibling" }[e.key];
      if (side) for (to = td[side]; to && !to.matches("td.click");) to = to[side];
      else if (step) for (tr = tr[step]; tr && !to; tr = tr[step]) to = tr.cells[td.cellIndex] && tr.cells[td.cellIndex].matches("td.click") ? tr.cells[td.cellIndex] : tr.querySelector("td.click");
      else return;
      e.preventDefault();
      if (to) to.focus();                                    // the browser brings it into view, and the next rows come with the scroll
    });

    /** What a row is about, to find it among newer ones: its symbol or names and dates, never its figures. */
    function rowKey(r) {
      if (r._section || r._node) return "";
      if (r.__f) return String(r.__f);
      var by = baseCols.filter(function (c) { return c.type !== "number" && r[c.field] != null && typeof r[c.field] !== "object"; }).slice(0, 6);
      return (symField ? r[symField] + "|" : "") + by.map(function (c) { return r[c.field]; }).join("|");
    }

    function render() {
      compute();
      thead.textContent = ""; tbody.textContent = ""; rendered = 0;
      var tr = document.createElement("tr");
      view.cols.forEach(function (c) {
        var th = el("th", { class: (c.pin ? "pin " : "") + (c.type === "number" || (c.perRow && c.numHead) ? "n" : ""), title: c.tip || c.name }, c.name);
        var hl = c.def && c.def.headerLink, hurl = hl && T.safeUrl(hl.url);          // a document behind the whole column
        if (hurl) th.appendChild(el("a", { class: "th-link", href: hurl, target: "_blank", rel: "noopener noreferrer", title: hl.title || hurl,
          onclick: function (ev) { ev.stopPropagation(); } }, hl.text + " ↗"));
        if (!view.transposed && !opts.noSort) {
          var activeSort = state.sortField === c.field && state.sortDir;
          th.setAttribute("aria-sort", activeSort ? (state.sortDir > 0 ? "ascending" : "descending") : "none");
          if (activeSort) th.appendChild(el("span", { class: "s" }, state.sortDir > 0 ? "▲" : "▼"));
          th.addEventListener("click", function () {
            state.then = null;                    // the owner's own sort replaces the card's two-key default
            var numOrDate = c.type === "number" || c.type === "date";
            if (state.sortField !== c.field) { state.sortField = c.field; state.sortDir = numOrDate ? -1 : 1; }
            else state.sortDir = numOrDate
              ? (state.sortDir === -1 ? 1 : state.sortDir === 1 ? 0 : -1)
              : (state.sortDir === 1 ? -1 : state.sortDir === -1 ? 0 : 1);
            if (state.sortDir === 0) state.sortField = null;
            render();
          });
        }
        tr.appendChild(th);
      });
      thead.appendChild(tr);
      appendChunk();
      if (state.wl && !wlRows(baseRows).some(function (r) { return !r._section && !r._pin; })) {
        tbody.insertBefore(el("tr", { class: "wl-empty" }, el("td", { colspan: Math.max(1, view.cols.length) }, "No rows match your active watchlist")), tbody.firstChild);
      }
      wrap.scrollTop = 0;
      guardCut();
      sayPopulation();
      if (opts.onCount) {
        var isData = function (r) { return !r._section && !r._pin && !r._node; };
        var total = dataCount, shown = view.transposed ? (state.wl && !state.filter.trim() ? wlRows(baseRows).filter(isData).length : view.rows.length) : view.rows.filter(isData).length;
        var nAll = baseCols.length, asOf = "";
        if (total >= 1 && !opts.calendar) asOf = T.latestDate(visCols, baseRows);
        var countText = view.transposed && state.filter.trim()
          ? nf(0, 0, true).format(shown) + " of " + nf(0, 0, true).format(view.totalFields) + " fields"
          : (state.filter || state.wl ? nf(0, 0, true).format(shown) + " of " : "") + nf(0, 0, true).format(total) + (total === 1 ? " row" : " rows");
        if (state.wl) countText += " · My list";
        // text: the full line (details panel); meta: what a footer shows (the count only when part of the rows show)
        opts.onCount((asOf ? "latest " + asOf + " · " : "") + countText + " · " +
          (visCols.length < nAll ? visCols.length + " of " + nAll + " columns" : visCols.length + " columns"),
          { countText: countText, partial: !!state.wl || (!!state.filter.trim() && shown < (view.transposed ? view.totalFields : total)), latest: asOf });
      }
    }

    wrap.addEventListener("scroll", function () {
      if (rendered < view.rows.length && wrap.scrollTop + wrap.clientHeight > wrap.scrollHeight - 400) appendChunk();
      guardCut();
    });

    render();
    if (opts.fromNow && state.sortField === opts.fromNow && state.sortDir > 0) startAtNow();
    /** A day already half over opens at what comes next, the last two that are out above it. */
    function startAtNow() {
      var now = T.mtlParts(new Date()).slice(0, 16), i = view.rows.findIndex(function (r) { return String(r[opts.fromNow] || "").replace("T", " ") > now; });
      var tr = i > 2 && table.tBodies[0] && table.tBodies[0].rows[i - 2];
      if (tr) wrap.scrollTop = tr.offsetTop - (table.tHead ? table.tHead.offsetHeight : 0);
    }
    if (window.ResizeObserver) { var sized = new ResizeObserver(function () { guardCut(); }); sized.observe(wrap); sized.observe(table); }

    return {
      el: wrap,
      baseRows: baseRows,
      cols: baseCols,
      visCols: visCols,
      /** Columns shown now / by default, and a new set (null: back to the default). */
      shownFields: function () { return visCols.map(function (c) { return c.field; }); },
      defaultFields: function () { return defaultVis.map(function (c) { return c.field; }); },
      setColumns: function (fields) {
        var by = {}; baseCols.forEach(function (c) { by[c.field] = c; });
        var next = (fields || []).map(function (f) { return by[f]; }).filter(Boolean);
        visCols = pinFirst(next.length ? next : defaultVis);
        this.visCols = visCols;
        render();
      },
      canTranspose: canTranspose,
      shownNow: function () { compute(); return view.cols.map(function (c) { return c.field; }); },
      setNarrow: function (v) { var t = v === true ? 1 : Number(v || 0); if (tier === t) return; tier = t; render(); },
      isTransposed: function () { return state.transposed && canTranspose; },
      setTranspose: function (b) { state.transposed = !!b; render(); },
      setFilter: function (q) { state.filter = q || ""; render(); },
      /** What the reader did to this table and where they are in it, for a table of newer rows that takes its place (setView). */
      view: function () {
        var td = document.activeElement, i = td && td.parentNode && td.parentNode.parentNode === tbody && !tbody.querySelector(".wl-empty") ? [].indexOf.call(tbody.children, td.parentNode) : -1, r = i >= 0 && view.rows[i];
        return { field: state.sortField, dir: state.sortDir, then: state.then, out: excl.map(peerName), flip: state.transposed, drawn: rendered, top: wrap.scrollTop, left: wrap.scrollLeft,
          at: r && { row: rowKey(r), i: i, cell: td.cellIndex, y: td.getBoundingClientRect().top - wrap.getBoundingClientRect().top } || null };
      },
      /** mark: the reader comes back from another page. The row they left from is shown where it was, and the keyboard goes on there; returns its cell. */
      setView: function (v, mark) {
        if (mark && canTranspose && v.flip != null) state.transposed = v.flip;
        if (!v.field || baseCols.some(function (c) { return c.field === v.field; })) { state.sortField = v.field; state.sortDir = v.dir; state.then = v.then; }
        excl = peerRows.filter(function (r) { return v.out.indexOf(peerName(r)) >= 0; });
        if (excl.length) recomputeStats();
        render();
        while (rendered < v.drawn && rendered < view.rows.length) appendChunk();
        wrap.scrollTop = v.top; wrap.scrollLeft = v.left;
        if (!mark || !v.at) return null;
        var i = view.rows[v.at.i] && rowKey(view.rows[v.at.i]) === v.at.row ? v.at.i : view.rows.findIndex(function (r) { return rowKey(r) === v.at.row; });
        while (i >= rendered && rendered < view.rows.length) appendChunk();
        var tr = i >= 0 && tbody.children[i], td = tr && (tr.cells[v.at.cell] || tr.cells[0]);
        if (!td) return null;
        wrap.scrollTop += td.getBoundingClientRect().top - wrap.getBoundingClientRect().top - v.at.y;
        tr.classList.add("came");
        td.addEventListener("blur", function () { if (document.hasFocus()) tr.classList.remove("came"); });
        return td;
      },
      redraw: function () { var y = wrap.scrollTop, x = wrap.scrollLeft; render(); wrap.scrollTop = y; wrap.scrollLeft = x; },
      filteredRows: filtered,
      /** "My list": the table has a symbol column; show only the rows of these symbols (null: all rows). Never a layout edit. */
      hasSymbolCol: function () { return !!symField; },
      setWatchlistFilter: function (symbols) {
        if (!symField || !symbols) state.wl = null;
        else { state.wl = {}; symbols.forEach(function (s) { if (s != null && String(s).trim()) state.wl[String(s).trim().toUpperCase()] = 1; }); }
        render();
      },
      watchlistFilterOn: function () { return !!state.wl; },
      /** Earnings, dividend and economic calendars export as .ics: the rows shown now (filter and "My list" applied). */
      canExportICS: function () {
        return baseRows.some(function (r) {
          var k = icsKind(r);
          return !!k && ICS_DAY.test(String(k === "earnings" ? r.report_date : k === "dividend" ? r.ex_dividend_date : r.date));
        });
      },
      toICS: function (title) {
        compute();
        return T.calendarToICS(view.transposed ? filtered() : view.rows, { name: title || "" });
      },
      /** The table as shown (filter, sort, flip), raw values; sep "\t" gives text that pastes into Excel as cells. */
      toCSV: function (sep) {
        compute();
        sep = sep || ",";
        var q = function (v) { return T.csvCell(v, sep); };
        // numbers as shown (percent columns in percent), without float noise; sparkline columns are left out. The header
        // names the column's unit; a cell in another unit than its column (a yield's bp on a board of returns) is
        // written with its unit ("12 bp"), so no number can be read in the wrong unit.
        var cols = view.cols.filter(function (c) { return c.def.renderFn !== "sparkline"; });
        // the ticker is in the card's title, which a file does not have
        if (subjectCol && !view.transposed && cols.indexOf(subjectCol) < 0) cols = [subjectCol].concat(cols);
        var units = {};
        cols.forEach(function (c) { if (!c.perRow) units[c.field] = colUnit(c.def, c.field, view.rows); });
        function val(r, c) {
          var v = r[c.field], cd = ((c.perRow ? r.__col : c) || {}).def || {}, d = cd;
          if (c.field === "__f" && r.__col) return v + unitTag(v, unitOf(r.__col.def).key);  // flipped table: the unit goes with the row name
          if (!c.perRow) d = rowDef(r, c.field, cd);
          if (c.perRow && d.renderFn === "sparkline") return "";
          if (typeof v === "number" && isFinite(v)) {
            var u = unitOf(d);
            if (u.key !== (c.perRow ? unitOf(cd).key : units[c.field])) return T.fmtNum(v, Object.assign({}, d, { paren: false }));
            v = v * u.factor;
            return Math.abs(v) >= 1e15 ? v : +v.toFixed(6);
          }
          return Array.isArray(v) ? v.join(" ") : v;
        }
        // comps: which peers the summary rows were made of travels with the file, also the peers a filter keeps off it
        var pop = population(), isIn = function (r) { return peerRows.indexOf(r) < 0 ? "" : excl.indexOf(r) < 0 ? "yes" : "no"; };
        var flat = view.transposed, src = flat ? cols.filter(function (c) { return c.perRow; }).map(function (c) { return c.src; }) : view.rows.filter(function (r) { return !r._section; });
        var more = explaining(baseCols, flat ? view.rows.map(function (r) { return r.__col; }) : cols, src), side = flat ? [] : more;
        var lines = [cols.map(function (c) { return q(c.perRow ? c.name : c.name + unitTag(c.name, units[c.field])); }).concat(side.map(function (m) { return q(m.name); }), pop ? ["In summary"] : []).join(sep)];
        view.rows.forEach(function (r) { if (!r._section) lines.push(cols.map(function (c) { return q(val(r, c)); }).concat(side.map(function (m) { return q(m.of(r)); }), pop ? [isIn(r)] : []).join(sep)); });
        if (flat) more.forEach(function (m) { lines.push([q(m.name)].concat(src.map(function (r) { return q(m.of(r)); })).join(sep)); });
        if (pop) {
          var out = excl.map(peerName).join(" "), hid = pop.hidden.map(peerName).join(" ");
          lines.push("", q(pop.text + ". In the summary: " + (pop.used.map(peerName).join(" ") || "none") + (out ? ". Left out: " + out : "") + (hid ? ". Hidden by filter: " + hid : "")));
        }
        return lines.join("\r\n");
      }
    };
  };

  // ---------- charts ----------
  T.PALETTE = ["#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#008300", "#9085e9", "#e66767"];
  var INK = { text: "#f0efec", text2: "#c3c2b7", muted: "#898781", grid: "#2c2c2a", axis: "#383835", surface: "#1a1a19" };

  function baseLayout(multi) {
    return {
      paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)",
      font: { family: 'system-ui, -apple-system, "Segoe UI", sans-serif', size: 11, color: INK.muted },
      margin: { l: 52, r: 14, t: multi ? 26 : 10, b: 34 },
      colorway: T.PALETTE,
      hovermode: "x unified",
      hoverlabel: { bgcolor: "#222220", bordercolor: INK.axis, font: { color: INK.text, size: 12 } },
      showlegend: multi,
      legend: { orientation: "h", x: 0, y: 1.02, yanchor: "bottom", font: { color: INK.text2, size: 11 }, bgcolor: "rgba(0,0,0,0)" },
      xaxis: { showgrid: false, linecolor: INK.axis, tickcolor: INK.axis, zeroline: false, automargin: true },
      yaxis: { gridcolor: INK.grid, gridwidth: 1, zerolinecolor: INK.axis, linecolor: "rgba(0,0,0,0)", automargin: true }
    };
  }

  // Every chart follows its own box, through one observer. Plotly's own way ("responsive") is a listener on the window for each chart:
  // it stayed behind with the chart after a change of page, missed a box that changed alone, and drew twice when both changed.
  var drawnAt = new WeakMap(), late = new Set(), lateTimer = null;
  function sizeOf(node) { return node.clientWidth + "x" + node.clientHeight; }
  var boxes = new ResizeObserver(function (seen) {
    seen.forEach(function (e) {
      if (!e.target.isConnected) { boxes.unobserve(e.target); late.delete(e.target); }
      else late.add(e.target);
    });
    clearTimeout(lateTimer);
    lateTimer = setTimeout(fitCharts, 120);                             // once, when an edge that is dragged stands still
  });
  /** Two charts a frame, so that a change of the page's width does not stop it. A hidden one is drawn when it has a size again. */
  function fitCharts() {
    var n = 0;
    late.forEach(function (node) {
      if (n >= 2) return;
      late.delete(node);
      if (!node.data || !node.clientWidth || !node.clientHeight || drawnAt.get(node) === sizeOf(node)) return;
      n++;
      drawnAt.set(node, sizeOf(node));
      spareTicks(node.layout, node);
      Promise.resolve().then(function () { return window.Plotly.Plots.resize(node); }).catch(function () { drawnAt.delete(node); });      // hidden or gone in between
    });
    if (late.size) requestAnimationFrame(fitCharts);
  }
  /** Named ticks (3M, 2Y, 10Y) that would run into each other: the ones that matter less give way. layout.meta.ticks: {vals, text, first: names by weight}. */
  function spareTicks(layout, node) {
    var all = layout && layout.meta && layout.meta.ticks, ax = layout && layout.xaxis, m = (layout && layout.margin) || {};
    if (!all || !ax || !ax.range) return;
    var room = node.clientWidth - (m.l == null ? 80 : m.l) - (m.r == null ? 80 : m.r), taken = [];
    if (room <= 0) return;
    all.first.forEach(function (name) {
      var at = (Math.log10(all.vals[all.text.indexOf(name)]) - ax.range[0]) / (ax.range[1] - ax.range[0]) * room;
      if (taken.every(function (t) { return Math.abs(t.at - at) >= 30; })) taken.push({ at: at, name: name });
    });
    ax.ticktext = all.text.filter(function (name) { return taken.some(function (t) { return t.name === name; }); });
    ax.tickvals = ax.ticktext.map(function (name) { return all.vals[all.text.indexOf(name)]; });
  }
  T.followBox = function (node) { drawnAt.set(node, sizeOf(node)); boxes.observe(node); };

  /** A second scale over the first gets round figures of its own (0, 1, 2), not those that happen to meet the lines of the first (0.771, 1.542). */
  function ownTicks(layout) {
    Object.keys(layout || {}).forEach(function (k) {
      var ax = layout[k];
      if (/^yaxis\d+$/.test(k) && ax && ax.overlaying && !ax.showgrid && !ax.tickmode && !ax.tickvals && ax.dtick == null) { ax.tickmode = "auto"; if (!ax.nticks) ax.nticks = 5; }
    });
  }
  T.ownTicks = ownTicks;
  T.plot = function (node, data, layout) {
    if (!window.Plotly) { node.textContent = "Chart library failed to load."; return; }
    ownTicks(layout);
    T.followBox(node);
    spareTicks(layout, node);
    return window.Plotly.react(node, data, layout, { displaylogo: false, modeBarButtonsToRemove: ["lasso2d", "select2d"] });
  };

  /**
   * The sizes of a backend figure. A chart drawn by the data service itself (it has a template) comes for a full window: big
   * type, a white frame and wide margins; the views of this terminal are drawn for a card already.
   */
  function skin(layout, fig) {
    var lg = layout.legend, own = !layout.template, cap = function (font, max) { return Object.assign({}, font, { size: Math.min((font || {}).size || max, max) }); };
    if (lg && lg.orientation === "h") layout.legend = Object.assign({ tracegroupgap: 0 }, lg);         // a series drawn in two parts takes no gap of its own
    if (own || layout.scene) return;
    layout.font = Object.assign({}, cap(layout.font, 11), { family: 'system-ui, -apple-system, "Segoe UI", sans-serif' });
    var title = typeof layout.title === "string" ? { text: layout.title } : layout.title;
    // room above the plot for every line of the title (Plotly lifts one of several lines: the pad brings it back), and for a source line the figure writes there
    var lines = title && title.text ? String(title.text).split(/<br\s*\/?>/i).length : 0;
    if (lines) layout.title = { text: title.text, font: { size: 12, color: INK.text2 }, x: 0.01, xanchor: "left", y: 0.98, yanchor: "top", yref: "container", pad: { t: 8 * (lines - 1) } };
    var above = (layout.annotations || []).some(function (a) { return a && a.yref === "paper" && a.y >= 1 && a.text; });
    layout.margin = { l: 44, r: 14, t: (lines ? 15 + 15 * lines : 12) + (above ? 16 : 0), b: 30 };
    // labels in white boxes (break-even and spot of a payoff): the card's own ground, so their text can be read
    if (layout.annotations) layout.annotations = layout.annotations.map(function (a) { return a && a.bgcolor ? Object.assign({}, a, { bgcolor: INK.surface, opacity: 1 }) : a; });
    if (layout.legend) layout.legend = Object.assign({}, layout.legend, { font: cap(layout.legend.font, 11) });
    Object.keys(layout).filter(function (k) { return /^[xy]axis\d*$/.test(k); }).concat(["xaxis", "yaxis"]).forEach(function (k) {
      var a = layout[k] || {}, t = typeof a.title === "string" ? { text: a.title } : a.title;
      layout[k] = Object.assign({}, a, { mirror: false, linecolor: INK.axis, gridcolor: INK.grid, zerolinecolor: INK.axis, automargin: true, tickfont: cap(a.tickfont, 11) },
        t && t.text ? { title: Object.assign({}, t, { font: cap(t.font, 11) }) } : {});
    });
    fig.data.forEach(function (t) {
      if (t.line && t.line.width > 2) t.line = Object.assign({}, t.line, { width: 2 });
      if (/markers/.test(t.mode || "") && t.marker && t.marker.size > 6) t.marker = Object.assign({}, t.marker, { size: 6 });
      // the volume under a price chart: its scale is squeezed into a few pixels; the hover has the figures
      if (t.type === "bar" && /volume/i.test(t.name || "") && t.yaxis && t.yaxis !== "y") { var v = "yaxis" + t.yaxis.slice(1); layout[v] = Object.assign({}, layout[v], { showticklabels: false }); }
    });
  }

  /** The lines of a figure's captions (annotations a view names "caption", placed on the plot and not on a date) as plain text. */
  T.figureCaption = function (layout) {
    var out = [], chars = document.createElement("textarea");        // reads &#39; and the like as characters, never as markup
    ((layout && layout.annotations) || []).filter(isCaption).forEach(function (a) {
      String(a.text || "").split(/<br\s*\/?>/i).forEach(function (l) {
        chars.innerHTML = l.replace(/<\/?[a-z][^>]*>/gi, "");
        l = chars.value.replace(/\u00a0/g, " ").trim();
        if (l) out.push(l);
      });
    });
    return out;
  };
  function isCaption(a) { return !!a && a.name === "caption" && a.xref === "paper" && a.yref === "paper"; }
  /** Print the caption as wrapping lines under the plot, where it can never cover the latest point. */
  function printCaption(node, lines) {
    node._caption = lines;
    var old = node.nextElementSibling;
    if (old && old.classList.contains("plot-cap")) old.remove();
    if (lines.length && node.parentNode) node.parentNode.insertBefore(el("div", { class: "plot-cap" }, lines.map(function (l) { return el("div", {}, l); })), node.nextSibling);
  }
  /** Text broken into lines that fit w pixels in the export's caption type. */
  function wrapText(text, w) {
    var cx = document.createElement("canvas").getContext("2d");
    if (cx) cx.font = '11px system-ui, -apple-system, "Segoe UI", sans-serif';
    var wide = function (s) { return cx ? cx.measureText(s).width : s.length * 6; }, out = [], line = "";
    String(text).trim().split(/\s+/).forEach(function (word) {
      var next = line ? line + " " + word : word;
      if (line && wide(next) > w) { out.push(line); line = word; } else line = next;
    });
    if (line) out.push(line);
    return out;
  }

  /** Render a Plotly figure produced by the backend, re-skinned for this surface. */
  T.plotFigure = function (node, fig, about) {     // about: what the figure answers; drawn again for the same, zoom and hidden lines stay
    printCaption(node, []);
    if (typeof fig === "string") { try { fig = JSON.parse(fig); } catch (e) { node.textContent = "Invalid chart payload."; return; } }
    if (!fig || !Array.isArray(fig.data) || !fig.data.length) { node.textContent = "No chart data returned for these settings."; return; }
    var layout = Object.assign({}, fig.layout || {});
    printCaption(node, T.figureCaption(layout));
    if (node._caption.length) layout.annotations = layout.annotations.filter(function (a) { return !isCaption(a); });
    layout.paper_bgcolor = "rgba(0,0,0,0)";
    layout.plot_bgcolor = "rgba(0,0,0,0)";
    layout.font = Object.assign({}, layout.font, { color: INK.text2 });
    layout.autosize = true;
    delete layout.width; delete layout.height;
    skin(layout, fig);
    // 3D figures (implied-volatility surfaces) came with the light template's white scene walls (review G1)
    if (layout.scene || fig.data.some(function (t) { return /3d|surface|mesh|cone|isosurface|volume/.test(String(t.type || "")); })) {
      var ax3 = function (a) {
        return Object.assign({}, a, { backgroundcolor: INK.surface, showbackground: true, gridcolor: INK.axis, zerolinecolor: INK.axis, linecolor: INK.axis,
          color: INK.text2, tickfont: Object.assign({}, (a || {}).tickfont, { color: INK.text2 }) });
      };
      var sc = layout.scene || {};
      layout.scene = Object.assign({}, sc, { bgcolor: "rgba(0,0,0,0)", xaxis: ax3(sc.xaxis), yaxis: ax3(sc.yaxis), zaxis: ax3(sc.zaxis) });
      fig.data.forEach(function (t) { if (t.colorbar) t.colorbar = Object.assign({}, t.colorbar, { tickfont: { color: INK.text2 }, outlinecolor: INK.axis }); });
    }
    // one hover for all series, with a crosshair, on every time-series chart (legend clicks toggle series: Plotly's default)
    var xs = (fig.data[0] && fig.data[0].x) || [];
    if (xs.length && DATE_RE.test(String(xs[0])) && fig.data[0].type !== "bar") {
      layout.xaxis = Object.assign({}, layout.xaxis, { showspikes: true, spikemode: "across", spikesnap: "cursor", spikethickness: 1, spikedash: "dot", spikecolor: INK.muted });
      layout.yaxis = Object.assign({}, layout.yaxis, { showspikes: true, spikemode: "across", spikesnap: "cursor", spikethickness: 1, spikedash: "dot", spikecolor: INK.axis });
      if (!layout.hovermode || layout.hovermode === "closest") layout.hovermode = layout.hovermode || "x unified";
      layout.spikedistance = -1;
    }
    if (about) {
      layout.uirevision = about;
      var named = {};
      fig.data.forEach(function (t) {              // a line is known by its name, so one more line does not hide another
        var id = [t.type, t.name].join("|");
        named[id] = (named[id] || 0) + 1;
        // letters and digits only: Plotly puts it in CSS selectors (a colour bar), where any other character breaks the chart
        if (!t.uid) t.uid = (id + "|" + named[id]).replace(/[^A-Za-z0-9]/g, function (c) { return "_" + c.charCodeAt(0).toString(36); });
      });
    }
    return T.plot(node, fig.data, layout);
  };

  /** Zoom and hidden lines of a drawn chart, and the same on a chart drawn anew (null: nothing was changed by hand). */
  T.chartView = function (gd) {
    var full = gd && gd._fullLayout, out = { axes: {}, off: [] };
    if (!full) return null;
    Object.keys(full).forEach(function (k) {
      if (/^[xy]axis\d*$/.test(k) && full[k].autorange === false && Array.isArray(full[k].range)) { out.axes[k + ".range"] = full[k].range.slice(); out.axes[k + ".autorange"] = false; }
    });
    (gd._fullData || []).forEach(function (t) { if (t.visible === "legendonly") out.off.push(t.name); });
    return Object.keys(out.axes).length || out.off.length ? out : null;
  };
  T.setChartView = function (gd, was) {
    if (!was || !gd || !gd.data || !window.Plotly) return;
    var off = [];
    gd.data.forEach(function (t, i) { if (was.off.indexOf(t.name) >= 0) off.push(i); });
    if (off.length) window.Plotly.restyle(gd, { visible: "legendonly" }, off);
    if (Object.keys(was.axes).length) window.Plotly.relayout(gd, was.axes);
  };

  /** The data behind a rendered Plotly chart as CSV: one row per x value, one column per series. */
  T.figureCSV = function (gd, sep) {
    sep = sep || ",";
    var cols = [], rows = {}, order = [];
    function put(key, col, v) {
      if (!(key in rows)) { rows[key] = {}; order.push(key); }
      if (cols.indexOf(col) < 0) cols.push(col);
      rows[key][col] = v;
    }
    (gd && gd.data || []).forEach(function (t, i) {
      var name = String(t.name || "Series " + (i + 1)).replace(/\s{2,}.*$/, "");      // legends carry the last value after two spaces
      if (t.labels && t.values) { t.labels.forEach(function (l, j) { put(l, name, t.values[j]); }); return; }
      var horiz = t.orientation === "h", keys = horiz ? t.y : t.x;
      var fields = t.type === "candlestick" || t.type === "ohlc" ? ["open", "high", "low", "close"] : [horiz ? "x" : "y"];
      fields.forEach(function (f) {
        var vals = t[f] || [];
        for (var j = 0; j < vals.length; j++) put(keys ? keys[j] : j, fields.length > 1 ? name + " " + f : name, vals[j]);
      });
    });
    var q = function (v) { return T.csvCell(v, sep); };
    var dated = order.length && order.every(function (k) { return DATE_RE.test(String(k)); });
    if (dated) order.sort();
    var lines = [[dated ? "date" : "x"].concat(cols).map(q).join(sep)];
    order.forEach(function (k) { lines.push([k].concat(cols.map(function (c) { return rows[k][c]; })).map(q).join(sep)); });
    return lines.join("\r\n");
  };
  /**
   * The layout and size of a chart PNG: the card title on top; under the chart its caption, then the source (left) and,
   * unless opts.attribution is false, a small product footer (right).
   */
  T.pngExportLayout = function (gd, title, sourceLine, opts) {
    var showAttr = !(opts && opts.attribution === false);
    var brand = (opts && opts.brand) || T.product || "Libre Terminal";
    var lay = JSON.parse(JSON.stringify(gd.layout || {}));
    lay.paper_bgcolor = INK.surface; lay.plot_bgcolor = INK.surface;
    lay.margin = Object.assign({ l: 52, r: 16, b: 34, t: 10 }, lay.margin);
    lay.margin.t = (lay.margin.t || 10) + 36;
    lay.title = { text: T.esc(title || ""), x: 0.01, xanchor: "left", y: 0.985, yanchor: "top", font: { color: INK.text, size: 15 } };
    var foot = !!sourceLine || showAttr, w = Math.max(gd.offsetWidth || 0, 900), cap = [];
    (gd._caption || []).forEach(function (l) { cap = cap.concat(wrapText(l, w - (lay.margin.l || 0) - (lay.margin.r || 0) - 8)); });
    var capH = cap.length ? cap.length * 15 + 4 : 0, footH = foot ? 26 : 0;
    if (foot || cap.length) {
      // the footer goes under the chart, below whatever the tick labels took (the drawn bottom margin), so it is never cut off
      var drawnB = (gd._fullLayout && gd._fullLayout._size && gd._fullLayout._size.b) || lay.margin.b || 34;
      lay.margin.b = drawnB + capH + footH;
      lay.xaxis = Object.assign({}, lay.xaxis, { automargin: false });
      var notes = [];
      if (cap.length) notes.push({ text: cap.map(T.esc).join("<br>"), xref: "paper", yref: "paper", x: 0, y: 0, xanchor: "left", yanchor: "top", yshift: -(drawnB + 4),
        showarrow: false, align: "left", font: { color: INK.text2, size: 11 } });
      if (sourceLine) notes.push({ text: T.esc(sourceLine), xref: "paper", yref: "paper", x: 0, y: 0, xanchor: "left", yanchor: "top", yshift: -(drawnB + capH + 4),
        showarrow: false, align: "left", font: { color: INK.muted, size: 11 } });
      if (showAttr) notes.push({ text: T.esc(brand), xref: "paper", yref: "paper", x: 1, y: 0, xanchor: "right", yanchor: "top", yshift: -(drawnB + capH + 4),
        showarrow: false, align: "right", font: { color: "#6f6d68", size: 10 } });
      lay.annotations = (lay.annotations || []).concat(notes);
    }
    var h = Math.max((gd.offsetHeight || 0) + 36 + footH + capH, 480);
    lay.width = w; lay.height = h;
    return { layout: lay, width: w, height: h };
  };
  /** Save a rendered chart as a PNG on the dark card background (see pngExportLayout). */
  T.exportPNG = function (gd, title, file, sourceLine, opts) {
    if (!window.Plotly || !gd || !gd.data) return;
    var p = T.pngExportLayout(gd, title, sourceLine, opts), lay = p.layout, w = p.width, h = p.height;
    window.Plotly.toImage({ data: JSON.parse(JSON.stringify(gd.data)), layout: lay }, { format: "png", width: w, height: h, scale: 2 })
      .then(function (url) { T.downloadURL(file, url); T.toast("Chart saved as " + file); })
      .catch(function (e) { T.toast("Could not save the chart: " + T.userText(e, { source: "The browser" })); });
  };

  function uniq(rows, f, cap) {
    var s = {}, out = [];
    for (var i = 0; i < rows.length; i++) { var v = rows[i][f]; if (v != null && !s[v]) { s[v] = 1; out.push(v); if (out.length > cap) break; } }
    return out;
  }

  T.guessChart = function (cols, rows) {
    var vis = cols.filter(function (c) { return !c.hide; });
    var dates = vis.filter(function (c) { return c.type === "date"; });
    var texts = vis.filter(function (c) { return c.type === "text"; });
    var nums = vis.filter(function (c) { return c.type === "number" && !NO_GROUP.test(c.field) && !/index$/.test(c.field); });
    var x = dates[0] || texts[0] || null;
    var pref = ["close", "value", "rate", "last_price", "price", "yield", "total"];
    var y = null;
    pref.some(function (p) { y = nums.filter(function (c) { return c.field === p; })[0]; return !!y; });
    y = y || nums[0] || null;
    var split = null;
    ["symbol", "country", "series_id", "maturity", "name", "title", "label"].some(function (k) {
      var c = texts.filter(function (t) { return t.field === k && (!x || t.field !== x.field); })[0];
      if (!c) return false;
      var n = uniq(rows, k, 40).length;
      if (n >= 2 && n <= 40 && n < rows.length) { split = c; return true; }
      return false;
    });
    return { x: x ? x.field : "", ys: y ? [y.field] : [], split: split ? split.field : "", type: x && x.type === "date" ? "line" : "bar" };
  };

  /**
   * The chart to draw for this answer: the reader's choice, or a guess when the answer lacks what was chosen (another
   * series ID, another company). `cfg` itself is never changed, so the choice is back when its columns are.
   * `cfg.missing` names the chosen columns that are not in the answer.
   */
  T.chartFor = function (cfg, cols, rows) {
    var guess = T.guessChart(cols, rows);
    if (!cfg) return guess;
    function has(f) { return cols.some(function (c) { return c.field === f; }) && rows.some(function (r) { return r[f] !== undefined; }); }
    var picked = cfg.ys || [], ys = picked.filter(has), x = cfg.x && !has(cfg.x) ? guess.x : cfg.x;
    var out = { x: x, ys: ys, split: cfg.split && !has(cfg.split) ? "" : cfg.split, type: cfg.type };
    if (picked.length && !ys.length) { out.ys = guess.ys; if (!out.split) out.split = guess.split === x ? "" : guess.split; }
    if (x !== cfg.x && !ys.length) out.type = guess.type;
    var missing = picked.filter(function (f) { return !has(f); });
    if (missing.length) out.missing = missing;
    return out;
  };

  /**
   * What a quick chart draws: {series: [{name, x, y, yaxis}], units, msg}. Every value is in the unit it is shown in
   * (fraction columns × 100, so a fraction and a percent column share one percent axis). A row that carries its own
   * unit for a column (a yield's bp on a board of returns) is left out of that line and counted in the note. The first
   * unit gets the left axis, a second the right one; a column in a third unit is left out, named in the note.
   */
  T.chartPlan = function (cols, rows, cfg) {
    var xc = cols.filter(function (c) { return c.field === cfg.x; })[0];
    if (xc) rows = rows.slice().sort(function (a, b) { return cmp(a[cfg.x], b[cfg.x]); });
    var series = [], units = [], notes = [], dropped = {}, clock = !!xc && T.hasClock(rows, cfg.x);
    function colOf(f) { return cols.filter(function (c) { return c.field === f; })[0]; }
    function trace(name, rs, yf, tagUnit) {
      var c = colOf(yf), cdef = (c && c.def) || {}, cu = { key: colUnit(cdef, yf, rows) }, ax = units.indexOf(cu.key);
      if (ax < 0) {
        if (units.length >= 2) { notes.push((c ? c.name : yf) + " left out: a third unit on one chart"); return; }
        units.push(cu.key); ax = units.length - 1;
      }
      var y = rs.map(function (r) {
        var v = r[yf];
        if (typeof v !== "number" || !isFinite(v)) return null;
        var u = unitOf(rowDef(r, yf, cdef));
        if (u.key !== cu.key) { (dropped[yf] = dropped[yf] || { n: 0, units: {} }).n++; dropped[yf].units[u.key || "another unit"] = 1; return null; }
        return v * u.factor;
      });
      series.push({ name: tagUnit ? name + unitTag(name, cu.key) : name, x: rs.map(function (r, i) { return xc ? T.toMtl(r[cfg.x], clock) : i + 1; }), y: y, yaxis: ax ? "y2" : "y" });
    }
    if (cfg.split) {
      var keys = uniq(rows, cfg.split, 400);
      if (keys.length > 8) {
        // the 8 largest series (sum of |Y|), not the first 8 met: generation by fuel kept storage types and lost wind and solar
        var size = {};
        rows.forEach(function (r) { var v = r[cfg.ys[0]]; if (typeof v === "number" && isFinite(v)) size[r[cfg.split]] = (size[r[cfg.split]] || 0) + Math.abs(v); });
        var big = keys.slice().sort(function (a, b) { return (size[b] || 0) - (size[a] || 0); }).slice(0, 8);
        notes.push("Showing the 8 largest of " + keys.length + " series (filter the table to choose others).");
        keys = keys.filter(function (k) { return big.indexOf(k) >= 0; });
      }
      if (cfg.ys.length > 1) notes.push("Split uses the first Y column only.");
      keys.forEach(function (k) { trace(String(k), rows.filter(function (r) { return r[cfg.split] === k; }), cfg.ys[0], false); });
    } else {
      cfg.ys.forEach(function (yf) { var c = colOf(yf); trace(c ? c.name : yf, rows, yf, true); });
    }
    Object.keys(dropped).forEach(function (f) {
      var c = colOf(f), n = dropped[f].n;
      notes.push(n + (n === 1 ? " row" : " rows") + " left out of " + (c ? c.name : f) + ": in " + Object.keys(dropped[f].units).join(", ") + ", not " + (colUnit((c && c.def) || {}, f, rows) || "the column's unit") + ".");
    });
    return { series: series, units: units, msg: notes.join(" ") };
  };

  /** Quick chart built from table rows. cfg = {x, ys[], split, type}. Returns {redraw, note}. */
  T.quickChart = function (host, tv, cfg, onChange) {
    var cols = tv.cols.filter(function (c) { return !c.hide; });
    var bar = el("div", { class: "chart-cfg" });
    var plot = el("div", { class: "plot" });
    var note = el("span", { class: "muted small" }), open = !cfg.ys.length;
    host.appendChild(bar); host.appendChild(plot);

    function sel(label, value, options, fn) {
      var s = el("select", { onchange: function () { fn(s.value); } });
      options.forEach(function (o) { var op = el("option", { value: o[0] }, o[1]); if (o[0] === value) op.selected = true; s.appendChild(op); });
      bar.appendChild(el("label", null, label)); bar.appendChild(s);
    }
    /** What is drawn, in one line; a press opens the choices. */
    function named(f) { var c = cols.filter(function (x) { return x.field === f; })[0]; return c ? c.name : f; }
    function fold() {
      var said = cfg.ys.map(named).join(", ") + (cfg.x ? " by " + named(cfg.x) : "") + (cfg.split ? ", split by " + named(cfg.split) : "");
      return el("button", { type: "button", class: "chart-cfg-fold", "aria-expanded": String(open), title: "Choose the columns, the split and the type of the chart",
        onclick: function () { open = !open; build(); draw(); bar.firstChild.focus(); }, icon: open ? "down" : "right" }, open ? "Chart" : said);
    }
    function build() {
      bar.textContent = "";
      bar.appendChild(fold());
      if (!open) { bar.appendChild(note); return; }
      sel("X", cfg.x, [["", "(row)"]].concat(cols.map(function (c) { return [c.field, c.name]; })), function (v) { cfg.x = v; changed(); });
      var numOpts = cols.filter(function (c) { return c.type === "number"; }).map(function (c) { return { value: c.field, label: c.name }; });
      bar.appendChild(el("label", null, "Y"));
      bar.appendChild(T.dropdown({
        value: cfg.ys, options: numOpts, multi: true, placeholder: "choose…",
        onChange: function (v) { cfg.ys = (v || []).slice(0, 8); delete cfg.missing; changed(); }
      }));
      sel("Split by", cfg.split, [["", "(none)"]].concat(cols.filter(function (c) { return c.type === "text"; }).map(function (c) { return [c.field, c.name]; })), function (v) { cfg.split = v; changed(); });
      sel("Type", cfg.type, [["line", "Line"], ["step", "Step"], ["bar", "Bar"], ["area", "Area"], ["scatter", "Dots"]], function (v) { cfg.type = v; changed(); });
      bar.appendChild(note);
    }
    function changed() { if (onChange) onChange(cfg); draw(); }

    function draw() {
      var xc = cols.filter(function (c) { return c.field === cfg.x; })[0];
      if (!cfg.ys.length) { note.textContent = "Pick at least one numeric column for Y."; window.Plotly && window.Plotly.purge(plot); return; }
      var plan = T.chartPlan(cols, tv.filteredRows(), cfg), msg = plan.msg;
      var series = plan.series.map(function (p) {
        var t = { name: p.name, x: p.x, y: p.y };
        if (p.yaxis === "y2") t.yaxis = "y2";
        if (cfg.type === "bar") { t.type = "bar"; }
        else if (cfg.type === "scatter") { t.type = "scatter"; t.mode = "markers"; t.marker = { size: 8 }; }
        else { t.type = "scatter"; t.mode = "lines"; t.line = { width: 2 }; if (cfg.type === "area") { t.fill = "tozeroy"; t.fillcolor = undefined; } t.connectgaps = true; }
        if (cfg.type === "step") { t.line.shape = "hv"; t.mode = "lines+markers"; t.marker = { size: 5 }; }   // a policy path holds between meetings
        return t;
      });
      series.forEach(function (s, i) {
        var col = T.PALETTE[i % T.PALETTE.length];
        if (s.type === "bar") { s.marker = { color: col, line: { color: INK.surface, width: 1 } }; if (plan.units.length > 1) s.offsetgroup = String(i); }   // side by side across both axes
        else if (s.mode === "markers") s.marker = { size: 8, color: col, line: { color: INK.surface, width: 2 } };
        else { s.line.color = col; if (s.fill) s.fillcolor = col + "22"; }
      });
      var layout = baseLayout(series.length > 1);
      // one axis per unit (plan.units: left, then right); values are already in the unit shown. SI suffixes only for
      // big plain numbers; percent axes read "%", other units carry their suffix ("bp")
      plan.units.forEach(function (u, i) {
        var peak = 0;
        series.forEach(function (s) { if ((s.yaxis === "y2") === (i === 1)) s.y.forEach(function (v) { if (typeof v === "number" && isFinite(v)) peak = Math.max(peak, Math.abs(v)); }); });
        var ax = i ? (layout.yaxis2 = Object.assign({}, layout.yaxis, { overlaying: "y", side: "right", showgrid: false, zeroline: false })) : layout.yaxis;
        if (u === "%") { ax.tickformat = ",.2~f"; ax.ticksuffix = "%"; }
        else { ax.tickformat = peak >= 100 && peak < 1e5 ? ",.0f" : ""; ax.exponentformat = "B"; if (u) ax.ticksuffix = " " + u; }
      });
      // yearly figures dated 31 December stand at their own year, not at the mark of the next one
      if (xc && xc.type === "date" && series.length && series.every(function (s) { return s.x.length > 2 && s.x.every(function (d) { return /^\d{4}-12-31/.test(d); }); })) {
        series.forEach(function (s) { s.x = s.x.map(function (d) { return String(d).slice(0, 4) + "-01-01"; }); });
        layout.xaxis.hoverformat = "%Y";
      }
      // a numeric x (tenor in years, unemployment rate) keeps its spacing; text x is a category in row order
      if (xc && xc.type !== "date") {
        layout.xaxis.type = xc.type === "number" ? "linear" : "category";
        layout.hovermode = "closest";
        // months as text ("2027-03": the expiries of a futures curve) stand at their distance in time, not one step each
        if (xc.type !== "number" && series.every(function (s) { return s.x.length && s.x.every(function (m) { return /^\d{4}-\d{2}$/.test(m); }); })) {
          layout.xaxis.type = "date"; layout.xaxis.hoverformat = "%b %Y"; layout.hovermode = "x unified";
        }
        if (xc.type === "number" && xc.name) layout.xaxis.title = { text: xc.name, font: { size: 11, color: INK.muted }, standoff: 6 };
      }
      if (cfg.type === "bar") { layout.bargap = 0.25; layout.barmode = "group"; }
      if (cfg.type === "scatter") layout.hovermode = "closest";
      var blank = !series.some(function (s) { return s.y.some(function (v) { return v !== null; }); });
      if (blank) msg = ["No figures to draw in " + cfg.ys.map(named).join(", ") + ".", msg].filter(Boolean).join(" ");
      if (cfg.missing) msg = [cfg.missing.join(", ") + (cfg.missing.length > 1 ? " are" : " is") + " not in this answer.", msg].filter(Boolean).join(" ");
      note.textContent = msg;
      T.plot(plot, series, layout);
    }

    build(); draw();
    return { redraw: draw, plot: plot };
  };
})(window.T);
