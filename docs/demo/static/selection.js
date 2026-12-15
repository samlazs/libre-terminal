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
    return /^(symbol|company|cusip|rssd_id|cert|crd|bill_id|country|bank|underlying|commodity|crop|contract|contract_id|eventid|event_id)$/.test(name);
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
  T.selection = { anchors: anchors, entity: entity, changes: changes };
})(window.T = window.T || {});
