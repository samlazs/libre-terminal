// EntityRef is session context. Never merge a provider row into its identifiers.
(function (T) {
  "use strict";
  var venues = {
    TO: ["TSX", "TOR", "XTSE", "TORONTO"], V: ["TSXV", "TSX-V", "XTSX", "VAN"],
    NE: ["NEO", "AQL", "NEOE"], CN: ["CSE", "CNQ", "XCNQ"],
    ST: ["XSTO", "STO", "STOCKHOLM"], CO: ["XCSE", "CPH", "COPENHAGEN"],
    HE: ["XHEL", "HEL", "HELSINKI"], IC: ["XICE", "ICE", "ICELAND"]
  };
  var kinds = { cusip: "security", rssd_id: "institution", cert: "bank", crd: "adviser",
    bill_id: "bill", eventid: "shipping_event", event_id: "shipping_event", country: "country" };
  function upper(v) { return String(v == null ? "" : v).trim().toUpperCase(); }
  function suffix(venue) {
    return Object.keys(venues).find(function (k) { return venues[k].includes(venue.replace(/^NASDAQ /, "")); });
  }
  // US/Canadian ISINs embed the CUSIP. Verify both check digits before joining.
  function embedded(isin) {
    if (!/^(US|CA)[A-Z0-9]{9}\d$/.test(isin) || !T.cusipOk(isin.slice(2, 11))) return null;
    var digits = isin.replace(/[A-Z]/g, function (c) { return c.charCodeAt(0) - 55; }), sum = 0;
    for (var i = digits.length - 1, double = false; i >= 0; i--, double = !double) {
      var n = Number(digits[i]) * (double ? 2 : 1);
      sum += n > 9 ? n - 9 : n;
    }
    return sum % 10 ? null : isin.slice(2, 11);
  }
  function resolve(param, value, row, card) {
    if (typeof value !== "string" && typeof value !== "number") return null;
    row = row || {};
    var id = String(value).trim(), kind = Object.prototype.hasOwnProperty.call(kinds, param) && kinds[param];
    if (!id || id.length > 100) return null;
    var venue = upper(row.venue || row.exchange || row.mic), currency = upper(row.currency), market;
    var widget = card && card.widgetId || "", ns = param, ids = {}, edges = [];
    if (param === "symbol" || param === "__open") {
      id = upper(id);
      var listed = /\.(TO|V|NE|CN|ST|CO|HE|IC)$/.exec(id), code = listed ? listed[1] : suffix(venue);
      if (/:US$/.test(id)) { id = id.slice(0, -3); code = null; venue = "US"; }
      else if (!code && !listed && (widget === "etf_search_tmx_obb" ||
          (widget === "etf_holdings_tmx_obb" && (upper(row.country) === "CA" || !Object.keys(row).length)))) code = "TO";
      if (code && !listed && /^[A-Z0-9][A-Z0-9. -]*$/.test(id)) id = id.replace(/[. ]/g, "-") + "." + code;
      if (!/^(?:FRED:[A-Z0-9_.]+|\^?[A-Z0-9][A-Z0-9.= &_-]{0,31})$/.test(id)) return null;
      if (code && (!venue || suffix(venue) !== code)) venue = venues[code][0];
      market = T.marketOf(id);
      kind = /^FRED:/.test(id) ? "series" : /=F$/.test(id) ? "future" : /=X$/.test(id) ? "fx" :
        /^\^/.test(id) ? "index" : /-PERP(ETUAL)?$/.test(id) ? "perpetual" : market === "crypto" ? "spot" : "listing";
      ns = kind === "series" ? "fred" : "symbol";
    } else if (!kind) return null;
    if (param === "cusip") {
      id = upper(id);
      if (!T.cusipOk(id)) return null;
      if (embedded(upper(row.isin)) === id) ids.isin = upper(row.isin);
    }
    ids[ns] = id;
    function edge(field, relation, type, namespace) {
      if (typeof row[field] !== "string" && typeof row[field] !== "number") return;
      var other = String(row[field]).trim();
      if (other) edges.push({ relation: relation, target: { kind: type, namespace: namespace, id: other } });
    }
    if (param === "cusip") edge("issuer_cik", "issued_by", "issuer", "cik");
    if (param === "rssd_id") edge("parent_rssd_id", "subsidiary_of", "holding_company", "rssd_id");
    if (kind === "listing") { edge("adr_symbol", "adr", "listing", "symbol"); edge("local_symbol", "local_listing", "listing", "symbol"); }
    if (kind === "spot") edge("perp_symbol", "perpetual", "perpetual", "symbol");
    if (kind === "perpetual") edge("spot_symbol", "spot", "spot", "symbol");
    return { kind: kind, namespace: ns, id: id, label: String(row.name || id), ids: ids, edges: edges,
      market: market, venue: venue || undefined, currency: /^[A-Z]{3}$/.test(currency) ? currency : undefined,
      sourceCard: card && (card.uid || card.widgetId) || null };
  }
  function detail(ref) { return [ref.venue, ref.currency].filter(Boolean).join(" · "); }
  function point(param, data, select) {
    if (Array.isArray(data)) data = data[0];
    var row = data && typeof data === "object" ? data : null;
    var value = row ? row[param === "__open" ? "symbol" : param] : data;
    if (value != null && value !== "") select(param, value, row);
  }
  function bond(ref) {
    return { label: "Bond", dash: "d:credit", tab: "bond-lookup-trace", group: "Issuer", value: ref.id, groups: { Bond: ref.id } };
  }
  function lookup(query) {
    var q = upper(query), parts = /^([A-Z]+):(.+)$/.exec(q), id = parts ? parts[2] : q, ref;
    if (parts && parts[1] === "ISIN") id = embedded(id);
    if ((!parts || /^(CUSIP|ISIN)$/.test(parts[1])) && id && T.cusipOk(id)) {
      ref = resolve("cusip", id, { isin: parts && parts[1] === "ISIN" ? parts[2] : null });
      return { kind: "CUSIP", label: id, name: "FINRA TRACE lookup", where: "→ Credit › Bond Lookup", jump: bond(ref), entity: ref };
    }
    if (!parts) return null;
    if (/^FRED:[A-Z0-9_.]+$/.test(q)) ref = resolve("symbol", q);
    else if (suffix(parts[1]) && /^[A-Z0-9][A-Z0-9. -]{0,15}$/.test(id)) ref = resolve("symbol", id, { venue: parts[1] });
    if (ref) return { kind: ref.namespace === "fred" ? "FRED" : "Listing", label: ref.id, name: detail(ref),
      where: "→ " + T.sec.where(ref.id), ticker: ref.id, entity: ref };
    return null;
  }
  function actions(ref) {
    if (!ref) return [];
    if (ref.namespace === "cusip") return [{ label: "Look up " + ref.id + " in TRACE", onClick: function () { T.jumpTo(bond(ref)); } }];
    if (ref.namespace !== "symbol" && ref.namespace !== "fred") return [];
    var out = [], label = [ref.id, detail(ref)].filter(Boolean).join(" · ");
    if (ref.kind === "listing") out.push({ label: "Open " + label, onClick: function () { T.openSecurity(ref.id, null, ref.label, ref); } });
    out.push({ label: "Chart " + label, onClick: function () {
      T.jumpTo({ dash: "d:markets", tab: "chart", group: "Symbol", value: ref.id, entity: ref });
    } });
    return out;
  }
  T.entities = { resolve: resolve, detail: detail, lookup: lookup, actions: actions, bond: bond, point: point };
})(window.T = window.T || {});
