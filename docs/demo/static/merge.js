/* Two windows, one saved file: what each one changed is kept, and only the same thing changed twice is a question. */
(function (T) {
  "use strict";
  var el = T.el;
  var record = function (x) { return !!x && typeof x === "object" && !Array.isArray(x); };
  var same = function (a, b) { return a === b || JSON.stringify(a) === JSON.stringify(b); };
  var quote = function (s) { return "“" + s + "”"; };
  T.quote = quote;

  // ---------- names, never an id ----------
  function deskOf(id) {
    return T.S && (T.S.generated || []).concat(T.S.sourceApps || []).find(function (d) { return d.id === id; });
  }
  /** What people call things. `docs` are the saved documents to look in, the preferred one first. */
  T.names = {
    desk: function (id, docs) {
      var d = (docs || []).map(function (x) { return x && x.dashboards && x.dashboards[id]; }).find(function (x) { return x && x.name; });
      return (d || deskOf(id) || {}).name || "a dashboard";
    },
    tab: function (id, tid, docs) {
      var found;
      (docs || []).concat({ dashboards: { [id]: deskOf(id) } }).some(function (x) {
        var d = x && x.dashboards && x.dashboards[id], ov = d && d.overrides && d.overrides[tid];
        found = (ov && ov.name) || ((d && d.tabs || []).find(function (t) { return t.id === tid; }) || {}).name;
        return found;
      });
      return found || "a tab";
    },
    item: function (it) {
      var def = it && T.resolveDef && T.resolveDef(it.backend, it.widgetId);
      if (it && it.title) return it.title;
      if (!def) return "a card";
      var by = def.titleParam && (def.params || []).find(function (p) { return p.paramName === def.titleParam; });
      var set = by && (it.params && it.params[def.titleParam] || by.value), pick = by && (by.options || []).find(function (o) { return String(o.value) === String(set); });
      if (pick && pick.label) return (def.titlePrefix || "") + pick.label.replace(/^[^·]+ · /, "");     // as on the card: "Currencies", not "Market Board"
      return T.titleOf && T.titleOf(def.widgetId) || def.name || "a card";
    },
    /** The card row itself, from a saved copy, a tab of ours or the shipped dashboard. */
    card: function (id, uid, docs) {
      var rows = [];
      (docs || []).concat({ dashboards: { [id]: deskOf(id) } }).forEach(function (x) {
        var d = x && x.dashboards && x.dashboards[id];
        if (!d) return;
        (d.tabs || []).forEach(function (t) { rows = rows.concat(t.items || []); });
        Object.keys(d.overrides || {}).forEach(function (t) { rows = rows.concat((d.overrides[t] || {}).added || []); });
      });
      return rows.find(function (it) { return it.uid === uid; });
    }
  };
  function shown(v) {
    if (v === undefined || v === null || v === "" || (Array.isArray(v) && !v.length)) return "empty";
    var s = Array.isArray(v) ? v.join(", ") : typeof v === "object" ? "other settings" : String(v);
    return quote(s.length > 60 ? s.slice(0, 57) + "…" : s);
  }

  // ---------- one question, two named answers ----------
  /** Resolves to "mine", "other", or null when the dialog is closed without an answer. open: gets the way to answer from outside. */
  T.choose = function (text, mine, other, open) {
    return new Promise(function (resolve) {
      var done = false, m;
      function finish(v) { if (done) return; done = true; resolve(v); m.close(); }
      function button(label, v, cls) { return el("button", { class: "btn" + cls, type: "button", onclick: function () { finish(v); } }, label); }
      m = T.modal(el("div", { class: "modal", style: { width: "min(520px, 92vw)" } }, [
        el("div", { class: "modal-head" }, el("span", { style: { overflowWrap: "anywhere", whiteSpace: "pre-line" } }, text)),
        el("div", { style: { display: "flex", flexWrap: "wrap", gap: "8px", justifyContent: "flex-end", padding: "10px 14px" } }, [button(mine, "mine", " primary"), button(other, "other", "")])
      ]), function () { finish(null); }, text);
      if (open) open(finish);
    });
  };
  /** The card whose look or choice both windows set, for a word after the merge. Its place on the board is no matter. */
  function lookOf(p, b, c, docs) {
    var bag = /^(cardview|srcsel|viewsel|colsel|libsel)$/.test(p[0]) && p.length > 2, row = p[0] === "dashboards" && p.length > 6 && !PLACE[p[6]] && p[6] !== "sig";
    if (!bag && !row) return null;
    var plain = [b, c].every(function (v) { return typeof v === "string" && v.length < 25; });
    return { card: quote(T.names.item(T.names.card(p[1], p[bag ? 2 : 5], docs))), both: plain ? ": " + shown(b) + " here, " + shown(c) + " in the other window" : "" };
  }
  /** One sentence for what a rule settled without a question. */
  function settledWords(looks) {
    if (!looks.length) return "";
    var cards = Array.from(new Set(looks.map(function (x) { return x.card; })));
    return "Both windows changed the settings of the card" + (cards.length > 1 ? "s " : " ") + cards.join(", ") + (looks.length === 1 ? looks[0].both : "") + ". The choice from this window stays.";
  }
  /** What to ask about one clash. Null: no words of its own, so a fixed rule settles it. */
  function question(p, a, b, c, docs) {
    var here = " here, ", there = " in the other window.", id = p[1], leaf = p[p.length - 1];
    var desk = p[0] === "dashboards" ? quote(T.names.desk(id, docs)) : "";
    function keep(text, x, y) { return { text: text, mine: x, other: y }; }
    function gone(name, what) {
      return b === undefined || b.hidden ? keep(what + " was deleted here and changed" + there, "Delete " + name, "Keep " + name)
        : keep(what + " was changed here and deleted" + there, "Keep " + name, "Delete " + name);
    }
    function renamed(what) {
      return keep("Both windows renamed this " + what + ": " + shown(b) + here + shown(c) + there, "Keep " + shown(b), "Keep " + shown(c));
    }
    if (p[0] === "private" && p[1] === "watchlists" && p.length === 3) {
      var list = quote((b || c).name);
      return gone(list, "The list " + list);
    }
    if (p[0] === "private" && p[1] === "watchlists" && leaf === "name") return renamed("list");
    if (p[0] === "private" && p[1] === "notes" && p.length > 2) {
      var on = "the note on " + p.slice(2).join(".");
      if (b === undefined || c === undefined) return gone(on, on.charAt(0).toUpperCase() + on.slice(1));
      var part = function (s) { s = String(s).trim(); return s.length > 240 ? s.slice(0, 237) + "…" : s; };
      return keep("Both windows changed " + on + ".\n\nHere: " + part(b) + "\n\nIn the other window: " + part(c),
        "Keep the note from here", "Keep the note from the other window");
    }
    if (p[0] !== "dashboards") return null;
    if (p.length === 2) return gone(desk, "The dashboard " + desk);
    if (p.length === 3 && leaf === "name") return renamed("dashboard");
    var tid = p[3], uid = p[5], tab = quote(T.names.tab(id, tid, docs));
    if (p[2] === "tabs" && p.length === 4) return gone(tab, "The tab " + tab + " on " + desk);
    if (p.length === 5 && leaf === "name") return renamed("tab on " + desk);
    if (p.length < 6 || uid === undefined) return null;
    var item = T.names.card(id, uid, docs), card = quote(T.names.item(item));
    if (p.length === 6) return gone(card, "The card " + card + " on " + desk);
    if (leaf === "title") return renamed("card on " + desk);
    if (p[6] === "params" && p.length === 8) {
      var def = item && T.resolveDef && T.resolveDef(item.backend, item.widgetId);
      var par = ((def && def.params) || []).find(function (x) { return x.paramName === leaf; });
      return keep("Both windows changed " + quote(par && par.label || leaf.replace(/_/g, " ")) + " of the card " + card + " on " + desk + ": " +
        shown(b) + here + shown(c) + there, "Keep " + shown(b), "Keep " + shown(c));
    }
    return null;
  }
  /** Words for a field that is only asked about after a restore, an import or a deletion in the other window. */
  function label(p, docs) {
    if (p[0] === "groups") return "the " + (p[2] || "choice").replace(/[_-]/g, " ") + " on " + quote(T.names.desk(p[1], docs));
    if (p[0] === "dashboards") return "the layout of " + quote(T.names.desk(p[1], docs));
    if (/^(cardview|srcsel|viewsel|colsel|libsel)$/.test(p[0])) return "card settings on " + quote(T.names.desk(p[1], docs));
    if (p[0] === "private") {
      return { watchlists: "the order of your lists", watchlist: "the active list", wlsel: "the list a card shows", peers: "the peers of " + p.slice(2).join("."),
        checkpoints: "a filing review", checkpoint: "a filing review" }[p[1]] || "your lists and notes";
    }
    return "display settings";
  }

  // ---------- merge ----------
  var PLACE = { x: 1, y: 1, w: 1, h: 1 };
  /** The content without the place on the board: moving a card is no reason to bring a deleted one back. */
  function content(v) {
    var s = JSON.stringify(v, function (k, x) { return k === "sig" || (PLACE[k] && typeof x === "number") ? undefined : x; });
    return s === "{}" ? undefined : s;
  }
  /** Rows that are recognised by an id instead of their position. */
  function rowId(p) {
    if (p[0] === "private") return p[1] === "watchlists" && p.length === 2 ? "id" : null;
    if (p[0] !== "dashboards") return null;
    if (p.length === 3) return p[2] === "tabs" ? "id" : p[2] === "groups" ? "name" : null;
    return p.length === 5 && ((p[2] === "tabs" && p[4] === "items") || (p[2] === "overrides" && p[4] === "added")) ? "uid" : null;
  }
  /** Plain sets of names: each side's additions and removals count. */
  function isSet(p) {
    return (p.length === 1 && p[0] === "order") || (p[0] === "private" && ((p[1] === "watchlists" && p[3] === "symbols") || p[1] === "peers") && p.length > 2) ||
      (p[0] === "dashboards" && /^hidden(Tabs)?$/.test(p[p.length - 1]) && p.length > 2);
  }
  function entity(p) {
    return (p[0] === "dashboards" && (p.length === 2 || (p.length === 4 && p[2] === "tabs") || (p.length === 6 && p[4] !== "params"))) ||
      (p[0] === "private" && p[1] === "watchlists" && p.length === 3);
  }
  /** One order for both sides' rows: the side that moved something leads, and a row only the other one has keeps its neighbour. */
  function ordered(a, b, c) {
    var inA = new Set(a), inB = new Set(b), inC = new Set(c);
    var all = function (k) { return inA.has(k) && inB.has(k) && inC.has(k); };
    var moved = !same(a.filter(all), b.filter(all)), lead = moved ? b : c, rest = moved ? c : b, inRest = moved ? inC : inB;
    var out = lead.slice(), has = new Set(out);
    rest.forEach(function (k, i) {
      if (has.has(k)) return;
      has.add(k);
      for (var j = i - 1; j >= 0 && !has.has(rest[j]); j--);
      var at = j < 0 ? 0 : out.indexOf(rest[j]) + 1;
      while (at < out.length && !inRest.has(out[at]) && !inA.has(out[at])) at++;      // both added something here: the leading side first
      out.splice(at, 0, k);
    });
    return out;
  }
  function histories(p, a, b, c) {
    var recent = p[0] === "private";
    if (!Array.isArray(b) || !Array.isArray(c)) return b;
    var keyOf = function (r) { return recent ? r.s : JSON.stringify(r); };
    var prior = new Set((Array.isArray(a) ? a : []).map(keyOf)), seen = new Set();
    var newest = b.filter(function (r, i) { return !i || !prior.has(keyOf(r)); });
    return newest.concat(c, b).filter(function (r) {
      var k = keyOf(r);
      return !seen.has(k) && !!seen.add(k);
    }).slice(0, recent ? 12 : undefined);
  }
  /** Two values for one field that has no words: the newest review, a mark that is set, else the edit made here. */
  function rule(p, b, c) {
    var leaf = p[p.length - 1];
    if (/^checkpoints?$/.test(p[1]) && p[0] === "private") {
      var at = function (x) { return Date.parse(x && x.reviewed_at_utc) || 0; };
      return at(c) > at(b) ? c : b;
    }
    return leaf === "edited" ? b || c : b;
  }

  /**
   * base: what both windows started from. mine, saved: this window and the file. answers: {path: "mine" | "other"} for the
   * questions already settled. touched: paths a restore, an import or a deletion set on purpose, with their revision.
   * Every open question is returned in conflicts; until it is answered the state holds the edit made here.
   */
  T.mergeEdits = function (base, mine, saved, answers, touched) {
    var conflicts = [], looks = [], docs = [mine, saved, base];
    var paths = Object.keys(touched || {}).filter(function (k) { return touched[k] > (base._rev || 0); });
    function onPurpose(p) {
      var path = p.join(".");
      return paths.some(function (k) { return !path || k === path || k.startsWith(path + ".") || path.startsWith(k + "."); });
    }
    function clash(p, a, b, c) {
      var path = p.join("."), q = question(p, a, b, c, docs), asks = !!q || onPurpose(p);
      if (!asks) {
        var look = lookOf(p, b, c, docs);
        if (look) looks.push(look);
        return rule(p, b, c);
      }
      if (answers && answers[path]) return answers[path] === "other" ? c : b;
      var name = label(p, docs);
      if (!q && !record(b) && !record(c) && !Array.isArray(b) && !Array.isArray(c) && p[0] === "groups") {
        q = { text: "The other window went back to an older copy. " + name.charAt(0).toUpperCase() + name.slice(1) + ": " + shown(b) + " here, " + shown(c) + " in the other window.",
          mine: "Keep " + shown(b), other: "Keep " + shown(c) };
      }
      conflicts.push(Object.assign({ path: path, label: name }, q));
      return b;
    }
    function rows(p, key, a, b, c) {
      var ids = function (list) { return (list || []).map(function (r) { return r[key]; }); };
      var index = function (list) { return new Map((list || []).map(function (r) { return [r[key], r]; })); };
      var ia = index(a), ib = index(b), ic = index(c);
      if ([[a, ia], [b, ib], [c, ic]].some(function (x) { return x[1].size !== (x[0] || []).length || x[1].has(undefined); })) return clash(p, a, b, c);
      return ordered(ids(a), ids(b), ids(c)).map(function (k) {
        return join(ia.get(k), ib.get(k), ic.get(k), p.concat(k));
      }).filter(function (r) { return r !== undefined; });
    }
    function names(a, b, c) {
      var was = new Set(a || []), inB = new Set(b), inC = new Set(c);
      return ordered(a || [], b, c).filter(function (k) { return was.has(k) ? inB.has(k) && inC.has(k) : true; });
    }
    function fields(p, a, b, c) {
      var out = Object.create(null);
      new Set(Object.keys(b).concat(Object.keys(c))).forEach(function (k) {
        var v = join(a && a[k], b[k], c[k], p.concat(k));
        if (v !== undefined) out[k] = v;
      });
      return out;
    }
    function join(a, b, c, p) {
      if (same(a, b)) return c;
      if (same(b, c)) return b;
      if (p.length === 2 && (p[1] === "recent" && p[0] === "private" || p[1] === "history" && p[0] === "ui")) return histories(p, a, b, c);
      if (same(a, c) && !onPurpose(p)) return b;
      if (p.length === 1 && p[0] === "last") return b;
      if (p.length === 1 && (p[0] === "_rev" || p[0] === "_op")) return c;
      var key = rowId(p), lists = [b, c].every(function (x) { return x === undefined || Array.isArray(x); }) && (a === undefined || Array.isArray(a));
      if (key && lists) {
        var merged = rows(p, key, a, b || [], c || []);
        return !Array.isArray(merged) || merged.length || (b && c) ? merged : undefined;
      }
      if (isSet(p) && lists) {
        if (p[1] === "peers" && (!b || !c)) return clash(p, a, b, c);
        return names(a, b || [], c || []);
      }
      if (entity(p)) {
        var out = !b || b.hidden, lost = !c || c.hidden;
        // A shipped dashboard without a record is simply unchanged, unless it was reset on purpose.
        if (p.length === 2 && String(p[1]).slice(0, 2) === "d:" && (out || lost) && !onPurpose(p)) {
          var kept = fields(p, a, b || {}, c || {}), src = b || c || {};
          if (!kept.overrides && !kept.tabs && !kept.hiddenTabs) return undefined;
          return Object.assign(kept, { id: src.id, mode: src.mode });
        }
        if (out !== lost) {
          if (!onPurpose(p) && content(a) === content(out ? c : b)) return out ? b : c;
          return clash(p, a, b, c);
        }
        if (out) return c;
      }
      if (/^checkpoints?$/.test(p[1]) && p[0] === "private" && (p.length > 2 || p[1] === "checkpoint")) return clash(p, a, b, c);
      var rb = b === undefined ? {} : b, rc = c === undefined ? {} : c;
      if (record(rb) && record(rc) && (a === undefined || record(a))) {
        var all = fields(p, a, rb, rc);
        return Object.keys(all).length || (b && c) ? all : undefined;
      }
      return clash(p, a, b, c);
    }
    return { state: join(base, mine, saved, []), conflicts: conflicts, said: settledWords(looks) };
  };

  /**
   * Merge, asking once per thing both windows changed. current() is read again after each answer, so work done meanwhile
   * is part of the result. Resolves to {state, answers, said}, or null when a question was closed without an answer.
   */
  T.decideEdits = async function (base, current, saved, touched) {
    var answers = Object.create(null);
    for (;;) {
      var r = T.mergeEdits(base, current(), saved, answers, touched);
      if (!r.conflicts.length) return { state: r.state, answers: answers, said: r.said };
      var one = r.conflicts.find(function (x) { return x.text; }), set = one ? [one] : r.conflicts, pick;
      if (one) pick = await T.choose(one.text, one.mine, one.other);
      else {
        var what = Array.from(new Set(set.map(function (x) { return x.label; }))).join(", ");
        pick = await T.choose("The other window went back to an older copy or deleted something. This window changed the same: " + what + ".",
          "Keep the changes from here", "Keep what the other window has");
      }
      if (!pick) return null;
      set.forEach(function (x) { answers[x.path] = pick; });
    }
  };
})(window.T);
