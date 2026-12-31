/* Keys: which are saved, what a card says that lacks one, and the pane in Settings where they are added, checked and cleared.
   A key is only ever in the field it is pasted into and in the one request that saves or checks it. */
(function (T) {
  "use strict";
  var el = T.el, list = null, asking = null, K = T.keys = {};
  /** What a key adds, in the words of the page; the others say what the server says of them. */
  var ADDS = { EIA_API_KEY: "Oil, gas, power and outlooks on Energy", FRED_API_KEY: "Search in all of FRED, release tables, U.S. regions",
    BLS_API_KEY: "Any BLS series by its number", CONGRESS_GOV_API_KEY: "Bills and votes before 2003", CFTC_APP_TOKEN: "Optional: more requests an hour" };
  var MAIN = ["EIA_API_KEY", "FRED_API_KEY", "BLS_API_KEY", "CONGRESS_GOV_API_KEY", "CFTC_APP_TOKEN"];
  var UNTIL = "The data service has to restart to use it, usually about a minute.";

  // ---------- what is known about the keys ----------
  function find(rows, name) { return (rows || []).find(function (r) { return r.env_name === name || r.id === name; }); }
  function take(j) { if (j && Array.isArray(j.keys)) { list = j; document.dispatchEvent(new CustomEvent("keys")); } return j; }
  function post(body, ms) {
    return T.requestJSON("/api/keys", { method: "POST", timeout: ms || 30000, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  }
  K.list = function () { return list; };
  K.load = function () {
    if (T.DEMO) return Promise.resolve(null);
    return asking = asking || T.requestJSON("/api/keys", { timeout: 15000 }).then(take).finally(function () { asking = null; });
  };
  /** id: as in "Missing credential 'eia_api_key'". Null when the terminal does not know that key: then nobody is sent anywhere. */
  K.need = function (id) { return find(list && list.needs, id) || null; };
  K.waits = function () { return list && list.pending || []; };
  /** "none" · "saved", from the next restart on · "on" · "" as long as it is not known. */
  K.state = function (id) {
    var need = K.need(id), row = need && find(list.keys, need.env_name), waits = need && find(K.waits(), need.env_name);
    return !row ? "" : waits && waits.change === "saved" ? "saved" : row.configured || waits ? "on" : "none";
  };
  K.lacks = function (id) { return !!id && K.state(id) !== "on"; };
  function article(name) { return /^([AEIO]|F(RED|MP))/.test(name) ? "an" : "a"; }
  function names(rows) { return rows.map(function (r) { return r.label; }).join(", ").replace(/, ([^,]*)$/, " and $1"); }

  /** What a card says that did not get its figures for want of a key: {text, hint, act: {label, run} or null}. */
  K.say = function (id, name, card, more) {
    var need = K.need(id), state = K.state(id), label = need ? need.label : name, extra = more || "";
    function open(what) { return { label: what, run: function () { T.settings.open("keys", { key: need ? need.env_name : id.toUpperCase(), card: card && Object.assign({ id: id, key: need && need.env_name }, card()) }); } }; }
    if (T.S && T.S.restarting) return { text: "The data service is restarting.", hint: "This card loads by itself when it is back." };
    if (state === "saved") return { text: "The " + label + " key is saved.", hint: "It is used after the data service restarts.", act: { label: "Restart now", run: function () { T.restartServices(); } } };
    if (state === "on") return { text: "The " + label + " key is saved, but the data service answered without it.", hint: "A restart usually helps.", act: { label: "Restart now", run: function () { T.restartServices(); } } };
    if (list && !need || T.DEMO) return { text: "Needs " + (label ? article(label) + " " + label : "a") + " key.", hint: extra };
    if (need && need.tier === "paid") return { text: "Needs a paid " + label + " subscription.", hint: extra, act: open("Add " + article(label) + " " + label + " key") };
    return { text: "Needs the free " + label + " key.", hint: extra, act: open("Add the " + label + " key") };
  };
  // saved in another window: a card that waits for a key hears of it when this one is looked at
  document.addEventListener("visibilitychange", function () {
    if (!document.hidden && document.querySelector('.msg[data-empty="key"]')) K.load().catch(function () { /* asked again the next time */ });      // lt-allow: the card already says what it needs
  });

  // ---------- the pane ----------
  function said(e) {                                      // "EIA_API_KEY: too short; …" is written for a file, not for a person
    var t = String(e && e.message || e || "").replace(/^[A-Za-z_]+: (.)/, function (_, c) { return c.toUpperCase(); });
    return e && e.status ? t.replace(/([^.])$/, "$1.") : "The terminal did not answer. Nothing was changed.";
  }
  function host(url) { try { return new URL(url).hostname.replace(/^(www|site|data|api|developer|publicreporting|fredaccount)\./, ""); } catch (e) { return ""; } }
  function bare(label) { return String(label).replace(/\s*\(.*\)$/, "").replace(/ \/ .*$/, ""); }

  /**
   * into: where the pane goes. opts: {key, card, done(card)}. A row is built once and only repainted, so a key half typed stays
   * where it is while another one is saved or the data service restarts.
   */
  K.pane = function (into, opts) {
    var rows = {}, open = null, card = opts.card || null, wants = opts.key || null, restart = null, built = null, told = null;
    var bar = el("div", { class: "key-wait", role: "status" }), body = el("div", null, el("div", { class: "muted" }, "Reading which keys are saved…"));
    into.append(bar, body);
    function here() { return into.isConnected; }
    function changed() { if (here()) paint(); else document.removeEventListener("keys", changed); }
    document.addEventListener("keys", changed);

    function line(name) { return find(list.keys, name) || find((list.ai_keys || []).map(function (k) { return Object.assign({ env_name: "ai:" + k.provider, ai: true, is_secret: true }, k); }), name); }
    function stateOf(k) {
      var w = find(K.waits(), k.env_name);
      if (w) return [w.change === "saved" ? "Saved, waits for a restart" : "Cleared, used until a restart", "warn"];
      if (!k.is_secret) return [k.value || "Default", k.value ? "on" : ""];
      return k.configured ? [(k.source === "environment" ? "Set outside" : "Saved") + (k.last4 ? " ••••" + k.last4 : ""), "on"] : ["Not set", "off"];
    }

    function makeRow(name) {
      var k = line(name), label = bare(k.label || k.provider), state = el("span", { class: "key-badge" });
      var btn = el("button", { class: "btn", type: "button", onclick: function () { show(open === name ? null : name); } });
      var row = { node: el("div", { class: "key-row", "data-key": name }, el("div", { class: "key-line" }, [el("b", null, label),
        el("span", { class: "key-does" }, k.ai ? "For AI with your own key" : ADDS[name] || k.description || ""), state, btn])), label: label, edit: null, btn: btn };
      row.paint = function () {
        var now = line(name);
        var s = stateOf(now), on = open === name;
        state.textContent = s[0]; state.className = "key-badge " + s[1];
        row.node.classList.toggle("open", on);
        btn.textContent = on ? "Close" : now.configured || now.value ? "Change" : "Add";
        btn.setAttribute("aria-expanded", String(on)); btn.setAttribute("aria-label", btn.textContent + ": " + label);
        if (on && !row.edit) { row.edit = editor(name, row); row.node.append(row.edit.node); }
        if (!on && row.edit) { row.edit.node.remove(); row.edit = null; }                     // what was typed goes with it
        if (row.edit) row.edit.paint();
      };
      return row;
    }

    function editor(name, row) {
      var k = line(name), need = K.need(name), label = row.label, busy = false, held = null, offer = null, copies = null;
      var secret = k.is_secret !== false, mine = card && card.key === name;
      var field = secret ? el("input", { type: "password", class: "key-input", autocomplete: "off", spellcheck: "false", "aria-label": label + " key" })
        : el("select", { class: "key-input", "aria-label": k.label }, [["", "Default"], ["sandbox", "Sandbox"], ["live", "Live"]].map(function (o) { return el("option", { value: o[0] }, o[1]); }));
      if (!secret) field.value = k.value || "";
      var msg = el("div", { class: "key-msg", role: "status" }), left = el("div", { class: "key-acts" }), right = el("div", { class: "key-acts" });
      var now = button("", function () { save(true); }, "primary"), later = button("Save, restart later", function () { save(false); });
      var clear = button("Clear", wipe, "danger"), check = button("Check the saved key", test);
      field.addEventListener("keydown", function (e) { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); save(true); } });
      field.addEventListener("input", function () { offer = null; tell(""); paintRow(); });
      function button(text, fn, kind) { return el("button", { class: "btn" + (kind ? " " + kind : ""), type: "button", onclick: fn }, text); }
      function tell(text, kind) { msg.textContent = text; msg.className = "key-msg" + (kind ? " " + kind : ""); }
      function paintRow() {
        var r = line(name), restarts = !k.ai && (r.services || []).length;
        now.textContent = offer ? "Save it anyway" : mine ? "Save and show the card" : restarts ? "Save and restart" : "Save";
        field.placeholder = r.configured ? "Paste a new key to replace the saved one" : "Paste the key";
        later.classList.toggle("hidden", !restarts || !!offer); clear.classList.toggle("hidden", !(r.configured && r.source !== "environment") || !!offer);
        check.classList.toggle("hidden", !r.testable || !r.configured || !!offer);
        [now, later, clear, check, field].forEach(function (b) { b.disabled = busy; });
      }
      /** While something is under way the row takes no input; the cursor is where it was afterwards. */
      function work(on, text) {
        if (on && !busy) held = document.activeElement;
        busy = on; if (text != null) tell(text); paintRow();
        if (!on && held && held.isConnected && (document.activeElement === document.body || !document.activeElement)) held.focus({ preventScroll: true });
      }
      /** The key goes to its own provider first where that can be asked, then into the file. Only a key that works is saved without a second look. */
      async function save(restarts) {
        var v = secret ? field.value.trim() : field.value, sure = offer, r = line(name);
        if (busy) return;
        if (!v && secret) { tell("Paste the key first.", "err"); return field.focus(); }
        try {
          if (r.testable && !sure) {
            work(true, "Asking " + label + " whether the key works…");
            var t = (await post({ test: { name: name, value: v } }, 60000)).test;
            if (!here()) return;
            if (t.outcome !== "works" && t.outcome !== "unsupported") { offer = { restarts: restarts }; work(false, [t.message, "It is not saved."].join(" ")); msg.classList.add(t.outcome === "refused" ? "err" : "warn"); return now.focus(); }
          }
          if (sure) restarts = sure.restarts;
          work(true, "Saving…");
          var body = k.ai ? { ai_updates: {} } : { updates: {} };
          (body.updates || body.ai_updates)[k.ai ? k.provider : name] = v;
          var j = await post(body);
          if (secret) field.value = "";
          offer = null; busy = false;
          take(j);
          if (!here()) return;
          show(null);
          if (find(K.waits(), name) && restarts) again();
          else if (mine && !find(K.waits(), name)) { bring(); if (card.show) card.show(); }
          else T.toast(label + " key saved");
        } catch (e) { offer = null; if (here()) { work(false); tell(said(e), "err"); field.focus(); } }
      }
      async function test() {
        if (busy) return;
        work(true, "Asking " + label + "…");
        try { var t = (await post({ test: { name: name } }, 60000)).test; work(false); tell(t.message, t.outcome === "works" ? "ok" : t.outcome === "refused" ? "err" : "warn"); }
        catch (e) { work(false); tell(said(e), "err"); }
      }
      async function wipe() {
        var r = line(name);
        if (busy || !await T.confirm("Clear the " + label + " key? It cannot be shown again; to use it later you paste it again." + (r.in_environment ? " It is also set in " + r.source_text + "." : ""), "Clear")) return;
        work(true, "Clearing…");
        try {
          var j = await post(k.ai ? { ai_updates: Object.fromEntries([[k.provider, ""]]) } : { updates: Object.fromEntries([[name, ""]]) });
          busy = false; take(j);
          var on = (j.still_active || [])[0], held = need && (j.copies || []).filter(function (c) { return c.keys.indexOf(need.id) >= 0; }) || [];
          tell(on ? on.message : find(K.waits(), name) ? "Cleared. Still used until the data service restarts." : "Cleared.", on ? "warn" : "");
          if (held.length) older(held);
          paintRow();
        } catch (e) { work(false); tell(said(e), "err"); }
      }
      /** Older files that still hold the key: named, and emptied of this one key only when asked. */
      function older(held) {
        if (copies) copies.remove();
        var go = button("Remove it there too", async function () {
          if (busy) return;
          work(true, "Removing it…");
          try {
            var j = await post({ remove_copies: { name: name, ids: held.map(function (c) { return c.id; }) } }), out = j.removal || {};
            take(j); copies.remove(); copies = null; work(false); field.focus();
            if ((out.failed || []).length) { older((j.copies || []).filter(function (c) { return out.failed.some(function (f) { return f.id === c.id; }); })); copies.prepend(el("div", { class: "key-msg err" }, out.failed.map(function (f) { return f.file + ": " + f.reason; }).join(" · "))); }
            else tell("Cleared, also in the older files.");
          } catch (e) { work(false); tell(said(e), "err"); }
        });
        copies = el("div", { class: "key-copies" }, [el("span", null, "Older copies still hold it: " + held.map(function (c) { return c.file; }).join(", ") + ". Everything else in them stays."), go]);
        msg.after(copies);
      }
      var host1 = k.signup_url && host(k.signup_url), where = k.ai ? "Windows seals it to your user account; on macOS and Linux it is in a file only your account can read."
        : (k.testable ? label + " is asked whether the key works, then it" : "It") + " is saved on this computer only." + ((k.services || []).length ? " " + UNTIL : " The data service here does not read it.");
      left.append(clear, check); right.append(later, now);
      paintRow();
      return { node: el("div", { class: "key-edit" }, [
        mine && card.title ? el("div", null, ["For ", el("b", null, card.title), " on " + card.page + "."]) : null,
        need && need.without ? el("div", { class: "muted" }, need.without) : null,
        host1 && secret ? el("div", { class: "key-step" }, [el("span", { class: "n" }, "1"), el("a", { class: "help-link", href: k.signup_url, target: "_blank", rel: "noopener noreferrer" }, "Get the " + (k.tier === "free" ? "free " : "") + "key at " + host1 + " ↗")]) : null,
        el("div", { class: "key-step" }, [host1 && secret ? el("span", { class: "n" }, "2") : null, field]),
        msg, el("div", { class: "key-where muted" }, where), el("div", { class: "key-foot" }, [left, right])]), paint: paintRow, focus: function () { field.focus(); } };
    }

    /** The row that is open; one at a time. */
    function show(name) {
      var was = open;
      open = name;
      [was, name].forEach(function (n) { if (n && rows[n]) rows[n].paint(); });
      if (name && rows[name]) {
        var fold = rows[name].node.closest("details"); if (fold) fold.open = true;
        rows[name].node.scrollIntoView({ block: "nearest" }); rows[name].edit.focus();
      } else if (was && rows[was]) rows[was].btn.focus({ preventScroll: true });
    }

    // ---------- the restart, and back to the card ----------
    async function again() {
      restart = "on"; paint();
      var ok = await T.restartServices();
      restart = ok ? null : "failed";
      if (!here()) return;                                     // closed meanwhile: the cards load where the reader is now
      paint();
      if (ok && card && !K.lacks(card.id)) bring();
    }
    function bring() { opts.done(card); }

    function paint() {
      if (!list) return;
      var known = list.keys.map(function (k) { return k.env_name; }).concat((list.ai_keys || []).map(function (k) { return k.provider; })).join();
      if (known !== built) { built = known; open = null; rows = {}; build(); }        // the same keys: the rows stay, with what is typed
      Object.keys(rows).forEach(function (n) { rows[n].paint(); });
      var waits = K.waits(), svc = (waits[0] && waits[0].services || []).map(function (s) { return (list.service_names || {})[s] || s; }).join(" and ").toLowerCase() || "data service";
      var tells = JSON.stringify([restart, !!T.S.restarting, names(waits), svc, card && K.state(card.id)]);
      if (tells === told) return;                              // the same words: a button someone is pressing is not replaced under the pointer
      told = tells;
      bar.textContent = ""; bar.classList.toggle("hidden", !waits.length && !restart);
      if (restart === "on" || T.S.restarting) bar.append(el("div", { class: "spin" }), el("span", null, "The data service is restarting, usually about a minute." + (card && !K.lacks(card.id) || card && K.state(card.id) === "saved" ? " You go back to the card when it is there." : "")));
      else if (restart === "failed") bar.append(el("span", null, "The key is saved, but the data service did not come back. Details are in local/logs."), el("button", { class: "btn", type: "button", onclick: again }, "Try again"));
      else if (waits.length) bar.append(el("span", null, names(waits) + (waits.length > 1 ? " wait" : " waits") + " for a restart of the " + svc + "."), el("button", { class: "btn", type: "button", onclick: again }, "Restart now"));
    }
    function build() {
      body.textContent = "";
      var all = list.keys.map(function (k) { return k.env_name; }), main = MAIN.filter(function (n) { return all.indexOf(n) >= 0; });
      var rest = all.filter(function (n) { return main.indexOf(n) < 0; }), ai = (list.ai_keys || []).map(function (k) { return "ai:" + k.provider; });
      function put(into, some) { some.forEach(function (n) { rows[n] = makeRow(n); into.append(rows[n].node); }); return into; }
      function fold(title, note, some) { if (some.length) body.append(put(el("details", { class: "key-fold" }, el("summary", null, [el("b", null, title), el("span", { class: "muted" }, note)])), some)); }
      put(body, main);
      fold("Legacy data service", rest.length + " keys" + (rest.some(function (n) { return (line(n).services || []).length; }) ? "" : ", not in use here"), rest);
      fold("AI providers", ai.length + " keys, only for AI with your own key", ai);
      body.append(el("div", { class: "key-note muted" }, "Everything else works without a key. A key is kept on this computer and goes to its own provider, nobody else."));
      if (wants && !rows[wants]) wants = null;
      if (wants) { var w = wants; wants = null; setTimeout(function () { if (here()) show(w); }, 0); }
    }
    if (list) paint();
    K.load().then(function () { if (here()) paint(); }, function (e) { if (here() && !list) { body.textContent = ""; body.append(el("div", { class: "key-msg err" }, "The keys could not be read. " + said(e))); } });
    return { open: function (key, for_) { card = for_ || card; if (rows[key]) show(key); else wants = key; } };
  };
})(window.T);
