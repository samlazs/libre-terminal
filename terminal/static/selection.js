// Selection rules shared by group changes, drill-downs and card controls.
(function (T) {
  "use strict";
  var parents = {
    price: ["cusip"], ytm: ["cusip"], target_price: ["symbol"],
    expiry: ["symbol", "underlying"], expiration: ["symbol", "underlying"],
    expiration_date: ["symbol", "underlying"],
    strike: ["symbol", "underlying", "expiry", "expiration", "expiration_date"],
    rssd_id: ["bank", "symbol"], cert: ["bank", "symbol", "rssd_id"],
    contract: ["crop", "commodity", "symbol"], contract_id: ["crop", "commodity", "symbol"],
    sovereign: ["country"], curve: ["country"], central_bank: ["country"],
    spillover: ["eventid", "event_id"], portid: ["eventid", "event_id"], port_id: ["eventid", "event_id"]
  };
  function anchors(name, options, accepts) {
    var out = (Object.prototype.hasOwnProperty.call(parents, name) ? parents[name] : []).filter(accepts);
    Object.keys(options || {}).forEach(function (k) {
      var ref = options[k];
      if (typeof ref === "string" && ref.charAt(0) === "$" && ref.slice(1) !== name && out.indexOf(ref.slice(1)) < 0) out.push(ref.slice(1));
    });
    return out;
  }
  function entity(name) {
    return /^(symbol|company|cusip|rssd_id|cert|crd|bill_id|bioguide_id|committee|vote_id|law_id|amendment_id|recipient_id|award_id|country|bank|underlying|commodity|crop|contract|contract_id|eventid|event_id)$/.test(name);
  }
  // Expand resets transitively before changing any controls. Explicit siblings
  // supplied together (issuer + bond, bank + RSSD) win over implicit resets.
  function changes(groups, picks) {
    var result = new Map();
    groups.forEach(function (g) {
      if (Object.prototype.hasOwnProperty.call(picks, g.name) && g.value !== picks[g.name]) result.set(g, picks[g.name]);
    });
    result.forEach(function (_, parent) {
      groups.forEach(function (g) {
        if (g === parent || g.value == null || Object.prototype.hasOwnProperty.call(picks, g.name)) return;
        if (g.resetWith === parent.name || g.syncFrom === parent.name ||
            anchors(g.paramName, g.optionsParams, function (n) { return n === parent.paramName; }).indexOf(parent.paramName) >= 0) result.set(g, null);
      });
    });
    return result;
  }
  // A country's crop balance sheet uses exports plus domestic consumption (the world's would count exports twice).
  // Work only with one exporter's exact PSD observations and units, keyed by marketing year.
  T.psdCrops = { corn: "Corn", wheat: "Wheat", oilseed_soybean: "Oilseed, Soybean" };
  T.psdCountries = { US: "United States", BR: "Brazil", AR: "Argentina" };
  T.psdBalance = function (rows, crop, code) {
    var name = T.psdCrops[crop], country = T.psdCountries[code];
    if (!Array.isArray(rows) || !name || !country || rows.length !== 3 || rows.some(function (r) {
      return r.country !== country || r.commodity !== name || r.unit !== "1000 MT";
    })) return rows;
    var inputs = ["Ending Stocks", "Domestic Consumption", "Exports"].map(function (a) {
      return rows.find(function (r) { return r.attribute === a; });
    });
    if (inputs.some(function (r) { return !r; })) return rows;
    var ratio = { country: country, commodity: name, attribute: "Stocks / (domestic use + exports)", unit: "%" };
    Object.keys(inputs[0]).forEach(function (year) {
      var m = /^(\d{4})\/(\d{4})$/.exec(year);
      if (!m || +m[2] !== +m[1] + 1) return;
      var v = inputs.map(function (r) { return r[year]; });
      if (v.every(function (x) { return Number.isFinite(x) && x >= 0; }) && v[1] + v[2] > 0)
        ratio[year] = Math.round(10000 * v[0] / (v[1] + v[2])) / 100;
    });
    return rows.concat([ratio]);
  };

  // A bill number as people write it ("H.R. 1", "s 5", "118-hr-2") as the id the cards use; a number alone is of the sitting Congress.
  var billTypes = { hr: "H.R.", s: "S.", hjres: "H.J.Res.", sjres: "S.J.Res.", hconres: "H.Con.Res.", sconres: "S.Con.Res.", hres: "H.Res.", sres: "S.Res." };
  function sitting() {
    var d = new Date(), year = d.getUTCFullYear();
    if (year % 2 && d.getUTCMonth() === 0 && d.getUTCDate() < 3) year--;
    return Math.floor((year - 1789) / 2) + 1;
  }
  T.billId = function (text) {
    var m = /^(?:(\d{2,3})(?:th|st|nd|rd)?(?:congress)?-?)?(hjres|sjres|hconres|sconres|hres|sres|hr|s)-?([1-9]\d{0,5})$/.exec(String(text == null ? "" : text).toLowerCase().replace(/[\s.,]+/g, ""));
    return m ? (m[1] || sitting()) + "-" + m[2] + "-" + m[3] : null;
  };
  T.billLabel = function (id) {
    var m = /^(\d{2,3})-([a-z]+)-(\d+)$/i.exec(String(id == null ? "" : id)), type = m && billTypes[m[2].toLowerCase()];
    return type ? type + " " + m[3] + (Number(m[1]) === sitting() ? "" : " (" + m[1] + "th)") : null;
  };

  // A law or an amendment as people write it ("Public Law 119-21", "S.Amdt. 12") as its id; null when it is neither.
  T.paperId = function (param, text) {
    var s = String(text).toLowerCase().replace(/[\s.]+/g, ""), m;
    if (param === "law_id") return (m = /^(?:p(?:ublic)?l(?:aw)?(?:no:?)?)?(\d{2,3}-\d{1,4})$/.exec(s)) ? m[1] : null;
    if (param === "amendment_id") return (m = /^(?:(\d{2,3})-)?([hs])amdt-?(\d+)$/.exec(s)) ? (m[1] || sitting()) + "-" + m[2] + "amdt-" + m[3] : null;
    return String(text);
  };

  // What an id is called on the screen. "" for ids that say nothing to a reader (a member, a committee, an award): the picker or the card's own text names those.
  T.idLabel = function (param, value) {
    var v = String(value == null ? "" : value), m;
    if (param === "bill_id") return T.billLabel(v) || v;
    if (param === "law_id") return "Public Law " + v;
    if (param === "amendment_id" && (m = /^\d+-([hs])amdt-(\d+)$/i.exec(v))) return m[1].toUpperCase() + ".Amdt. " + m[2];
    if (param === "vote_id" && (m = /^\d+-([hs])-\d-(\d+)$/i.exec(v))) return (m[1].toLowerCase() === "h" ? "House" : "Senate") + " vote " + m[2];
    return /^(bioguide_id|committee|recipient_id|award_id)$/.test(param) ? "" : v;
  };

  T.billDocument = function (id, url) {
    var parts = /^([1-9]\d{0,2})-(hr|s|hjres|sjres|hconres|sconres|hres|sres)-([1-9]\d{0,6})$/i.exec(id);
    if (!parts || typeof url !== "string") return false;
    var key = parts[1] + parts[2] + parts[3], pkg = "BILLS-" + key + "[a-z]+[0-9]*";
    return new RegExp("^https://www\\.govinfo\\.gov/content/pkg/(" + pkg + ")/pdf/\\1\\.pdf$", "i").test(url) ||
      new RegExp("^https://www\\.congress\\.gov/" + parts[1] + "/bills/" + parts[2] + parts[3] + "/" + pkg + "\\.pdf$", "i").test(url);
  };
  T.selection = { anchors: anchors, entity: entity, changes: changes };
})(window.T = window.T || {});
