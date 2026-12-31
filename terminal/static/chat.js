/* Libre Chat (opt-in, over Nostr): a drawer docked on the right (width adjustable) or a floating window the user moves
   and resizes; mode and size stay in this browser (localStorage), never in the saved state. It talks only to /api/chat/* through T.request, never touches
   the dashboard state (no S.state writes, no saves, no edited tabs), builds every node with createElement/textContent
   (message text, names and relay notices are untrusted) and never renders a remote image. */
window.T = window.T || {};
(function (T) {
  "use strict";
  var NOTICE = "Experimental · Messages are public and permanent (deletion is only a request). Not for business communications at regulated firms.";
  var ROOM_NOTE = "Room messages are hidden from other Nostr apps and indexers. The global room and named rooms are open to any Libre Terminal user who knows the name; a private room only to holders of its invite code.";
  var NOTIFY_NOTE = "Notifications for a closed chat still download its messages.";
  var NAME_NOTE = "Shown only to Libre Terminal users, inside your messages. Nothing is published as a profile.";
  var LAYOUT_KEY = "lt-chat-layout", NAME_ASKED_KEY = "lt-chat-name-asked";
  var MIN_W = 320, MIN_H = 360, SMALL_W = 700, DOCK_W = 400;
  var INVITE_NOTE = "Anyone holding this code can read and post in the room. Share it privately; to remove someone, create a new room.";
  var NOTIFY_OPTS = [["none", "None"], ["mentions", "Mentions"], ["all", "All"]];
  var REQ_NOTE = "Messages from people who are not in your contacts wait here: no badge, no sound, and nothing is sent back until you accept. Links and cards stay inactive.";
  var CARD_NOTE = "Your card holds your public key, your name and your inbox relays. Whoever adds it lands straight in your inbox with their hello. Reset it to send the hellos of cards you gave out before to Requests.";
  var EDIT_NOTE = "Best effort: an edit or unsend changes the Libre Terminal copies that receive it; the first version may already have been read.";
  var STRANGER_OPTS = [["requests", "Message requests (recommended)"], ["drop", "Drop them silently"], ["allow", "Let them straight in"]];
  var HELLO_TEXT = "Hi! I added you as a contact from your contact card.";
  var MSG_KINDS = { 14: 1, 42: 1, 1059: 1 };
  var MAX_EVENTS = 3000, MAX_SHOWN = 300, PAGE = 200, MAX_PAGES = 15;
  var C = {
    status: null, open: false, tab: "list", roomId: "", peer: "", events: {}, order: [], profiles: {}, cursor: 0,
    polling: false, gen: 0, ctl: null, stateGen: 0, replyTo: "", publish: {}, dms: [], draft: "",
    mode: "", note: "", card: null, picking: false, dmDecryptFailed: 0, histCursor: {}, rowsSig: "", mutes: [], sect: {},
    contacts: {}, contactDraft: null, mentions: {}, searchResults: null, searchQuery: "", searchKey: "",
    requests: [], reqView: false, editing: "", myCard: null, quick: "", cardPeek: null, nameEdit: false, meSig: "", nameAsked: ""
  };
  var MAX_MENTION_ITEMS = 8, HANDLE_TAIL = "(?![A-Za-z0-9._-])";
  var IMPERSONATION_TIP = "Not a saved contact. The name this sender gives itself matches one of your saved contacts or your own name, but the key is different: it may be an impersonation.";
  var TICKER_RE = /^[A-Za-z0-9^][A-Za-z0-9.^=_-]{0,23}$/, CARD_ID_RE = /^[A-Za-z0-9:_.-]{1,128}$/, MAX_CARDS = 4;
  var root = null, refs = { sectMeta: {} };

  // ---------------------------------------------------------------- small helpers
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = String(text);
    return n;
  }
  function btn(text, cls, onclick, title) {
    var b = el("button", cls || "btn", text);
    b.type = "button";
    if (title) b.title = title;
    if (onclick) b.addEventListener("click", onclick);
    return b;
  }
  function input(type, placeholder, cls) {
    var i = el("input", cls || "");
    i.type = type; i.placeholder = placeholder || ""; i.autocomplete = "off"; i.spellcheck = false;
    return i;
  }
  /** This browser's chat conveniences (window layout, "name asked"); private mode or blocked storage just forgets them. */
  function lsGet(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* kept in memory only */ } }
  function api(method, url, body, opts) {
    var o = Object.assign({ method: method }, opts || {});
    if (body !== undefined) { o.body = JSON.stringify(body); o.headers = { "Content-Type": "application/json" }; }
    return T.requestJSON(url, o);
  }
  /** What a failed chat request reads as: the server's own short sentence for a 4xx, else a fixed one. */
  function errText(e, fallback) {
    var s = e && e.status;
    if (s === 401) return "Wrong passphrase.";
    if (s === 429) return "Too many requests; try again in a moment.";
    if (s === 503 && e.errorKind !== "all_relays_down") return "Not available right now: unlock your key or wait for the relays.";
    if (s >= 400 && s < 500 && e && typeof e.message === "string" && e.message) return String(e.message).slice(0, 200);
    return fallback;
  }
  function sleep(ms, signal) {
    return new Promise(function (res) {
      var t = setTimeout(res, ms);
      if (signal) signal.addEventListener("abort", function () { clearTimeout(t); res(); });
    });
  }
  function host(u) { try { return new URL(u).host || String(u); } catch (e) { return String(u || ""); } }
  function shortKey(pk) { pk = String(pk || ""); return pk ? pk.slice(0, 8) + "…" : "unknown"; }
  /** The untrusted name a key gives itself inside its messages (may be anything, including someone else's name). */
  function profileName(pk) {
    var p = C.profiles[pk];
    var nm = p && (p.display_name || p.name);
    return nm ? String(nm).slice(0, 64) : "";
  }
  /** What a key is called here: the owner's local nickname always wins over the key's own name. */
  function nameOf(pk) {
    var c = C.contacts[pk];
    if (c && c.nickname) return String(c.nickname).slice(0, 64);
    return profileName(pk) || shortKey(pk);
  }
  function norm(s) { return String(s == null ? "" : s).trim().toLowerCase(); }
  function myName() {
    var i = identity();
    return (i && i.name) || (i && i.pubkey ? profileName(i.pubkey) : "") || "";
  }
  /** True when an unsaved key's public name copies a saved contact's nickname or the owner's own name. */
  function impersonates(pk) {
    var i = identity(), me = i && i.pubkey;
    if (!pk || pk === me || C.contacts[pk]) return false;
    var n = norm(profileName(pk));
    if (!n) return false;
    if (n === norm(myName())) return true;
    return Object.keys(C.contacts).some(function (k) { return norm(C.contacts[k] && C.contacts[k].nickname) === n; });
  }
  /** The author label of a key: contact styling for saved keys, a warning badge for look-alikes. */
  function authorNodes(parent, pk, label, cls) {
    var who = el("span", cls, label);
    if (C.contacts[pk]) { who.classList.add("contact"); who.title = "Saved contact · " + shortKey(pk); }
    else who.title = String(pk || "");
    parent.appendChild(who);
    if (impersonates(pk)) {
      var w = el("span", "chat-impersonation", "unverified · " + shortKey(pk));
      w.title = IMPERSONATION_TIP;
      parent.appendChild(w);
    }
    return who;
  }
  /** A name as an @handle: letters, digits, dot, underscore and hyphen, starting with a letter or digit. */
  function handleOf(name) {
    return String(name || "").trim().replace(/\s+/g, "_").replace(/[^A-Za-z0-9._-]/g, "").replace(/^[._-]+/, "").slice(0, 32).replace(/[._-]+$/, "");
  }
  function handleRe(h) { return new RegExp("(?<![\\w@])@" + h.replace(/[.\-]/g, "\\$&") + HANDLE_TAIL, "i"); }
  function mentionsMe(ev) {
    var i = identity(), me = i && i.pubkey;
    if (!me || !ev || ev.pubkey === me || ev.deleted) return false;
    if ((Array.isArray(ev.tags) ? ev.tags : []).some(function (t) { return Array.isArray(t) && t[0] === "p" && t[1] === me; })) return true;
    var h = handleOf(myName());
    return !!h && handleRe(h).test(String(ev.content || ""));
  }
  function when(ts) {
    var d = new Date((+ts || 0) * 1000), now = new Date();
    if (isNaN(d.getTime())) return "";
    var hm = d.toTimeString().slice(0, 5);
    return d.toDateString() === now.toDateString() ? hm : d.toISOString().slice(0, 10) + " " + hm;
  }
  function enabled() { return !!(C.status && C.status.enabled); }
  function identity() { return C.status && C.status.identity ? C.status.identity : null; }
  function unlocked() { var i = identity(); return !!(i && !i.locked); }
  function relayCounts() {
    var rs = (C.status && Array.isArray(C.status.relays)) ? C.status.relays : [];
    var up = rs.filter(function (r) { return r && (r.connected || r.state === "connected"); }).length;
    return { up: up, total: rs.length, list: rs };
  }
  function allDown() { var c = relayCounts(); return c.up === 0; }
  function composeEnabled() { return enabled() && unlocked() && !allDown(); }

  // ---------------------------------------------------------------- the chat list (rooms + direct messages)
  var HEX64 = /^[0-9a-f]{64}$/;
  /** The listed rooms (global first, as the server orders them); a room carries no secret, only its public view. */
  function rooms() {
    var rs = C.status && Array.isArray(C.status.rooms) ? C.status.rooms : [];
    return rs.filter(function (r) { return r && typeof r === "object" && HEX64.test(String(r.id || "")); });
  }
  function roomOf(id) { return rooms().filter(function (r) { return r.id === id; })[0] || null; }
  function isGlobal(r) { return !!r && r.kind === "global"; }
  function removable(r) { return !!r && !isGlobal(r) && r.removable !== false; }
  function roomLabel(r) {
    if (!r) return "Room";
    if (isGlobal(r)) return "Global room";
    var n = String(r.name || "").replace(/[\u0000-\u001f\u007f]/g, "").slice(0, 64);
    return n || "Room " + shortKey(r.id);
  }
  function dmsOpen() { return !!(C.status && C.status.dms_open); }
  function notifyValue(v) { return v === "mentions" || v === "all" ? v : "none"; }
  /** True when the chat an event belongs to is open here (events of closed chats are never kept or shown). */
  function chatOpenFor(ev) {
    if (ev.scope === "dm") return dmsOpen();
    if (ev.scope === "dmreq") return dmsOpen() && C.reqView && C.peer === ev.peer;   // a request only while it is open
    if (ev.scope === "room") { var r = roomOf(ev.peer); return !!(r && r.open); }
    return false;
  }
  /** The chat on screen, if any, and whether a message may be posted to it. */
  function viewRoom() { return C.tab === "room" ? roomOf(C.roomId) : null; }
  function viewCanPost() {
    if (C.tab === "room") { var r = viewRoom(); return !!(r && r.open && !r.locked && !r.read_only); }
    if (C.tab === "dms") return !!C.peer && dmsOpen() && !C.reqView;
    return false;
  }
  /** Saved contact whose key came from their own card (or their hello carrying your card's code). */
  function verified(pk) { var c = C.contacts[pk]; return !!(c && (c.origin === "card" || c.origin === "hello")); }
  function verifiedMark(pk) {
    var c = C.contacts[pk], v = el("span", "chat-verified", "✓ card");
    v.title = c && c.origin === "hello" ? "Added you from your contact card: the key is the one your card was given to" : "Added from their contact card: the key is the one they handed out";
    return v;
  }
  function lockMark() {
    var l = el("span", "chat-lock", "🔒");
    l.title = "Locked: unlock your key to read and post in this private room";
    l.setAttribute("aria-label", "locked");
    return l;
  }
  /** Room answers carry the whole list: keep it and recount the room totals the same way the server does. */
  function applyRooms(j) {
    if (!C.status || !j || !Array.isArray(j.rooms)) return;
    C.status.rooms = j.rooms;
    var u = 0, m = 0;
    rooms().forEach(function (r) { u += Math.max(0, +r.unread || 0); m += Math.max(0, +r.mentions || 0); });
    C.status.unread = { room: u, dm: C.status.unread ? +C.status.unread.dm || 0 : 0 };
    C.status.unread_mentions = m;
  }
  function stopKeys(x) { x.addEventListener("keydown", function (e) { if (e.key !== "Escape") e.stopPropagation(); }); return x; }
  function copyText(text) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) return navigator.clipboard.writeText(text).then(function () { return true; }, function () { return false; });
    } catch (e) { /* fall through */ }
    return Promise.resolve(false);
  }

  // ---------------------------------------------------------------- npub / hex
  var B32 = "qpzry9x8gf2tvdw0s3jn54khce6mua7l";
  function polymod(values) {
    var GEN = [0x3b6a57b2, 0x26508e6d, 0x1ea119fa, 0x3d4233dd, 0x2a1462b3], chk = 1;
    values.forEach(function (v) {
      var b = chk >>> 25;
      chk = ((chk & 0x1ffffff) << 5) ^ v;
      for (var i = 0; i < 5; i++) if ((b >>> i) & 1) chk ^= GEN[i];
    });
    return chk >>> 0;
  }
  /** npub1… or 64 hex -> 64 lowercase hex, else "". */
  function peerHex(s) {
    s = String(s || "").trim().toLowerCase();
    if (/^[0-9a-f]{64}$/.test(s)) return s;
    var m = /^npub1([qpzry9x8gf2tvdw0s3jn54khce6mua7l]{6,})$/.exec(s);
    if (!m) return "";
    var data = m[1].split("").map(function (c) { return B32.indexOf(c); });
    var hrp = "npub", ex = [];
    for (var i = 0; i < hrp.length; i++) ex.push(hrp.charCodeAt(i) >> 5);
    ex.push(0);
    for (i = 0; i < hrp.length; i++) ex.push(hrp.charCodeAt(i) & 31);
    if (polymod(ex.concat(data)) !== 1) return "";
    var acc = 0, bits = 0, out = [];
    data.slice(0, -6).forEach(function (v) {
      acc = ((acc << 5) | v) & 0xfff; bits += 5;
      while (bits >= 8) { bits -= 8; out.push((acc >> bits) & 255); }
    });
    if (out.length !== 32) return "";
    return out.map(function (b) { return (b < 16 ? "0" : "") + b.toString(16); }).join("");
  }

  // ---------------------------------------------------------------- message text -> nodes
  var TOKEN = /(https?:\/\/[^\s<>"'`]+)|(?<![\w$])\$([A-Za-z0-9]{1,10}(?:[.\-][A-Za-z0-9]{1,4})?)(?![A-Za-z0-9])|(?<![\w@])@([A-Za-z0-9][A-Za-z0-9._-]{0,31})(?![A-Za-z0-9._-])/g;
  /** Plain text -> fragment of text nodes, <a> links (never <img>), $TICKER buttons and @mention spans. */
  function formatMessageNodes(text) {
    var frag = document.createDocumentFragment(), s = String(text == null ? "" : text), last = 0, m;
    TOKEN.lastIndex = 0;
    while ((m = TOKEN.exec(s))) {
      var tok = m[0], start = m.index;
      if (m[1]) {
        var url = m[1].replace(/[.,;:!?)\]}]+$/, "");
        if (start > last) frag.appendChild(document.createTextNode(s.slice(last, start)));
        var a = el("a", "chat-link", url);
        a.href = url; a.target = "_blank"; a.rel = "noopener noreferrer";
        frag.appendChild(a);
        last = start + url.length;
        TOKEN.lastIndex = last;
      } else if (m[2] && /[A-Za-z]/.test(m[2])) {
        if (start > last) frag.appendChild(document.createTextNode(s.slice(last, start)));
        var sym = m[2].toUpperCase();
        var b = btn("$" + sym, "chat-ticker", null, "Open " + sym);
        b.addEventListener("click", (function (x) { return function () { if (window.T && T.openSecurity) T.openSecurity(x); }; })(sym));
        frag.appendChild(b);
        last = start + tok.length;
      } else if (m[3]) {
        var handle = m[3].replace(/[._-]+$/, "");
        if (start > last) frag.appendChild(document.createTextNode(s.slice(last, start)));
        frag.appendChild(el("span", "chat-mention", "@" + handle));
        last = start + 1 + handle.length;
        TOKEN.lastIndex = last;
      }
    }
    if (last < s.length) frag.appendChild(document.createTextNode(s.slice(last)));
    return frag;
  }

  // ---------------------------------------------------------------- event store
  function isDecryptFailed(ev) {
    if (ev.decrypt_failed) return true;
    return ev.kind === 1059 && (ev.tags || []).some(function (t) { return Array.isArray(t) && t.indexOf("decrypt-failed") >= 0; });
  }
  /** Store the events of open chats (unread and @ counts come from the server's status, per chat). Never moves the
      long-poll cursor: a chat's history is fetched apart from it. */
  function ingest(events, profiles) {
    Object.keys(profiles || {}).forEach(function (pk) { if (profiles[pk] && typeof profiles[pk] === "object") C.profiles[pk] = profiles[pk]; });
    var fresh = 0, me = identity() && identity().pubkey;
    (events || []).forEach(function (ev) {
      if (!ev || typeof ev !== "object" || !ev.id) return;
      if (ev.kind === 5) {
        (ev.tags || []).forEach(function (t) {
          var tgt = Array.isArray(t) && t[0] === "e" && C.events[t[1]];
          if (tgt && tgt.pubkey === ev.pubkey) { tgt.deleted = true; tgt.content = ""; tgt.tags = []; }
        });
        return;
      }
      if (ev.scope === "dmctl") { applyControl(ev); return; }
      if (!MSG_KINDS[ev.kind] && !ev.decrypt_failed) return;
      if (!chatOpenFor(ev)) return;
      if (!C.events[ev.id]) {
        C.order.push(ev.id);
        if (ev.pubkey !== me) fresh++;
      }
      C.events[ev.id] = ev;
    });
    if (C.order.length > MAX_EVENTS) C.order.splice(0, C.order.length - MAX_EVENTS).forEach(function (id) { delete C.events[id]; });
    return fresh;
  }
  /** An edit or unsend of a DM (the server already applied it to its row): only the author's own, same thread. */
  function applyControl(ev) {
    var t = (Array.isArray(ev.tags) ? ev.tags : []).filter(function (x) { return Array.isArray(x) && (x[0] === "lt-edit" || x[0] === "lt-unsend") && HEX64.test(String(x[1] || "")); })[0];
    var tgt = t && C.events[t[1]];
    if (!tgt || tgt.pubkey !== ev.pubkey || tgt.peer !== ev.peer || (tgt.scope !== "dm" && tgt.scope !== "dmreq") || tgt.deleted) return;
    if (t[0] === "lt-unsend") { tgt.deleted = true; tgt.content = ""; tgt.tags = []; return; }
    if ((+ev.created_at || 0) > (+tgt.edited_at || 0)) { tgt.content = String(ev.content || ""); tgt.edited_at = +ev.created_at || 0; }
  }
  /** Forget the stored events of one room (after "Leave and delete history"). */
  function dropRoomEvents(id) {
    C.order = C.order.filter(function (k) {
      var x = C.events[k], drop = x && x.scope === "room" && x.peer === id;
      if (drop) delete C.events[k];
      return !drop;
    });
  }
  function shown() {
    var out = C.order.map(function (id) { return C.events[id]; }).filter(function (ev) {
      if (!ev) return false;
      if (C.tab === "dms") return ev.scope === (C.reqView ? "dmreq" : "dm") && ev.peer === C.peer;
      return C.tab === "room" && ev.scope === "room" && ev.peer === C.roomId;
    });
    out.sort(function (a, b) { return (a.created_at - b.created_at) || ((a.seq || 0) - (b.seq || 0)); });
    return out.slice(-MAX_SHOWN);
  }

  // ---------------------------------------------------------------- drawer shell
  function build() {
    if (root) return root;
    root = el("aside", "chat-drawer");
    root.id = "chat-drawer";
    root.setAttribute("aria-label", "Libre Chat");
    root.setAttribute("aria-hidden", "true");
    root.inert = true;
    var head = el("div", "chat-head");
    refs.head = head;
    head.appendChild(el("span", "chat-title", "Libre Chat"));
    head.appendChild(el("span", "chat-exp", "experimental"));
    var rel = el("span", "chat-relays");
    refs.dot = el("span", "chat-dot");
    refs.relText = el("span", "chat-rel-text", "");
    rel.appendChild(refs.dot); rel.appendChild(refs.relText);
    refs.rel = rel;
    head.appendChild(rel);
    refs.modeBtn = btn("", "icon-btn chat-mode", function () { setMode(L.mode === "float" ? "dock" : "float"); });
    head.appendChild(refs.modeBtn);
    head.appendChild(T.setIcon(btn("", "icon-btn chat-close", close, "Close (Esc)"), "close"));
    root.appendChild(head);
    refs.me = el("div", "chat-me hidden");
    root.appendChild(refs.me);
    refs.banner = el("div", "chat-banner hidden", "Disconnected from all relays — retrying…");
    root.appendChild(refs.banner);
    refs.notice = el("div", "chat-notice", NOTICE);
    root.appendChild(refs.notice);
    refs.body = el("div", "chat-body");
    root.appendChild(refs.body);
    root.addEventListener("keydown", function (e) { if (e.key === "Escape") { e.stopPropagation(); close(); } });
    layoutHandles(head);
    document.body.appendChild(root);
    applyLayout();
    return root;
  }

  function modeKey() {
    if (!C.status) return "loading";
    if (!enabled()) return "disabled";
    var i = identity();
    if (!i) return "onboard";
    if (i.locked) return "locked";
    return "main:" + C.tab + ":" + (C.tab === "dms" ? C.peer + (C.reqView ? ":req" : "") : C.tab === "room" ? C.roomId : "");
  }

  function render(force) {
    build();
    renderRelays();
    var key = modeKey();
    if (force || key !== C.mode) {
      C.mode = key;
      var b = refs.body;
      while (b.firstChild) b.removeChild(b.firstChild);
      refs.list = refs.compose = refs.input = refs.send = refs.composeNote = refs.replyBar = refs.cardBtn = refs.attach = null;
      refs.chatsTab = refs.mentionMenu = refs.search = refs.chats = refs.invite = refs.mutes = null;
      refs.quick = refs.cardSlot = refs.peek = refs.reqList = null;
      refs.sectMeta = {};
      refs.chatsKind = "";
      C.rowsSig = "";
      if (key === "loading") b.appendChild(el("div", "chat-empty muted", "Loading chat…"));
      else if (key === "disabled") renderDisabled(b);
      else if (key === "onboard") renderOnboard(b);
      else if (key === "locked") renderUnlock(b);
      else renderMain(b);
      refs.notice.classList.toggle("hidden", key.indexOf("main:") !== 0);   // the other views carry it in full
    }
    renderMe();
    if (refs.list) renderList();
    if (refs.chats) renderChatRows();
    updateCompose();
    updateBadge();
  }

  // ---------------------------------------------------------------- your name (bar under the header)
  function myOwnName() { var i = identity(); return String((i && i.name) || ""); }
  function editName() {
    if (!unlocked()) return;
    C.nameEdit = true; C.meSig = ""; renderMe();
    if (refs.nameInput) { refs.nameInput.focus(); refs.nameInput.select(); }
  }
  /** Always visible once the key is unlocked: who others see you as, one click to change it. Unnamed, it opens its
      editor by itself until the owner saves a name or says "Not now" (remembered in this browser). */
  function renderMe() {
    var bar = refs.me;
    if (!bar) return;
    var on = enabled() && unlocked(), name = myOwnName(), me = (identity() || {}).pubkey;
    if (on && !name && !C.nameEdit && C.nameAsked !== me && lsGet(NAME_ASKED_KEY) !== me) C.nameEdit = true;   // once per key
    if (!on) C.nameEdit = false;
    var sig = [on, name, C.nameEdit, me].join("|");
    if (sig === C.meSig) return;
    C.meSig = sig;
    while (bar.firstChild) bar.removeChild(bar.firstChild);
    refs.nameInput = null;
    bar.classList.toggle("hidden", !on);
    bar.classList.toggle("unnamed", on && !name);
    bar.classList.toggle("editing", on && C.nameEdit);
    if (!on) return;
    if (!C.nameEdit) {
      var who = el("span", "chat-me-text");
      if (name) { who.appendChild(document.createTextNode("You are ")); who.appendChild(el("strong", "chat-me-name", name)); }
      else who.appendChild(document.createTextNode("No name yet: others see you as " + shortKey(me)));
      bar.appendChild(who);
      bar.appendChild(btn(name ? "Change name" : "Set your name", name ? "chat-act chat-me-edit" : "btn primary chat-me-edit", editName, NAME_NOTE));
      return;
    }
    var f = el("form", "chat-name-form");
    f.appendChild(el("label", "chat-label", name ? "Your name" : "Pick a name others will see"));
    var row = el("div", "chat-name-row");
    var nm = stopKeys(input("text", "Your name", "chat-name-input"));
    nm.value = name; nm.maxLength = 64;
    f.addEventListener("keydown", function (e) { if (e.key === "Escape") { e.stopPropagation(); e.preventDefault(); stopEdit(); } });
    refs.nameInput = nm;
    row.appendChild(nm);
    var save = btn("Save", "btn primary chat-name-save");
    save.type = "submit";
    row.appendChild(save);
    row.appendChild(btn(name ? "Cancel" : "Not now", "btn chat-name-cancel", function () { stopEdit(); }));
    f.appendChild(row);
    var err = el("div", "small chat-name-err hidden");
    f.appendChild(err);
    f.appendChild(el("div", "muted small chat-name-note", NAME_NOTE));
    f.addEventListener("submit", function (e) {
      e.preventDefault();
      var v = nm.value.trim();
      if (!v || v.length > 64 || /[\u0000-\u001f\u007f]/.test(v)) { err.textContent = "Choose a name of 1 to 64 characters."; err.classList.remove("hidden"); nm.focus(); return; }
      err.classList.add("hidden");
      save.disabled = true;
      saveName(v).then(function (okn) { save.disabled = false; if (okn) say("Name saved."); });
    });
    bar.appendChild(f);
    function stopEdit() {
      markAsked();
      var had = bar.contains(document.activeElement);
      C.nameEdit = false; C.meSig = ""; renderMe();
      if (had) { var b = bar.querySelector(".chat-me-edit"); if (b) b.focus(); }
    }
  }
  function markAsked() { var pk = String((identity() || {}).pubkey || ""); C.nameAsked = pk; lsSet(NAME_ASKED_KEY, pk); }
  /** Save the owner's display name; resolves true when saved (the status then carries it). */
  function saveName(name) {
    return api("POST", "/api/chat/identity", { action: "profile", name: name }).then(function () {
      markAsked();
      C.nameEdit = false; C.meSig = "";
      return refreshStatus().then(function () { renderMe(); return true; });
    }).catch(function (err) { say(errText(err, "Could not save the name."), true); return false; });
  }

  function renderRelays() {
    if (!root) return;
    var c = relayCounts(), on = enabled();
    refs.rel.classList.toggle("hidden", !on);
    refs.dot.className = "chat-dot " + (c.total > 0 && c.up === c.total ? "ok" : c.up > 0 ? "warn" : "bad");
    refs.relText.textContent = c.up + "/" + c.total + " relays";
    refs.rel.title = c.list.map(function (r) {
      var line = String(r.url || "") + " · " + String(r.state || (r.connected ? "connected" : "down"));
      if (r.last_error) line += " · " + String(r.last_error).slice(0, 160);
      return line;
    }).join("\n") || "No relays configured";
    if (on && c.total === 0) refs.relText.textContent = "No relay connection (all chats closed)";
    refs.banner.classList.toggle("hidden", !(on && c.total > 0 && c.up === 0));
  }

  function updateCompose() {
    if (!refs.input) return;
    var okc = composeEnabled() && viewCanPost(), r = viewRoom();
    refs.input.disabled = !okc;
    refs.send.disabled = !okc;
    if (refs.cardBtn) refs.cardBtn.disabled = !okc;
    refs.compose.classList.toggle("off", !okc);
    refs.input.placeholder = !unlocked() ? "Create or unlock a key to post" : allDown() ? "Waiting for a relay…"
      : C.tab === "dms" ? "Message " + nameOf(C.peer) + " (end-to-end encrypted)"
      : r && r.read_only ? "Read-only: the owner moved this room to a new one" : r && r.locked ? "Unlock your key to use this room"
      : r && isGlobal(r) ? "Message the lobby (a short proof of work runs before each post)"
      : r ? "Message " + roomLabel(r) : "Open a chat to post";
    if (refs.replyBar) {
      refs.replyBar.classList.toggle("hidden", !C.replyTo && !C.editing);
      refs.replyBar.classList.toggle("editing", !!C.editing);
      if (C.editing) { refs.replyLabel.textContent = "Editing your message"; refs.replyLabel.title = EDIT_NOTE; }
      else if (C.replyTo) {
        var ev = C.events[C.replyTo];
        refs.replyLabel.textContent = "Replying to " + (ev ? nameOf(ev.pubkey) : "a message");
        refs.replyLabel.title = "";
      }
    }
  }

  function updateBadge() {
    var b = document.getElementById("chat-badge");
    if (!b) return;
    var st = C.status || {};
    var u = st.unread ? Math.max(0, +st.unread.room || 0) + Math.max(0, +st.unread.dm || 0) : 0;
    var n = enabled() ? u : 0;
    b.textContent = n > 99 ? "99+" : n ? String(n) : "";
    b.classList.toggle("hidden", !n);
    var m = enabled() ? Math.max(0, +st.unread_mentions || 0) : 0;
    b.classList.toggle("has-mention", m > 0);
    var btnc = document.getElementById("btn-chat"), live = document.getElementById("chat-live");
    var up = enabled() && relayCounts().up > 0;
    if (live) live.classList.toggle("hidden", !up || !!n);          // the unread badge already says it is live
    if (btnc) btnc.title = "Libre Chat (experimental)" + (!enabled() ? " · off" : up ? " · connected" : " · not connected")
      + (n ? " · " + n + " unread" : "") + (m ? " · " + m + " mention" + (m === 1 ? "" : "s") : "");
    var tab = refs.chatsTab;
    if (tab) {
      var mb = tab.querySelector(".chat-mention-badge");
      if (m > 0) {
        if (!mb) { mb = el("span", "chat-mention-badge"); tab.appendChild(mb); }
        mb.textContent = "@" + (m > 99 ? "99+" : String(m));
        mb.title = m + " unread mention" + (m === 1 ? "" : "s");
      } else if (mb) tab.removeChild(mb);
    }
  }

  function noteLine(parent) {
    var n = el("div", "chat-note muted small", C.note || "");
    if (!C.note) n.classList.add("hidden");
    refs.noteEl = n;
    parent.appendChild(n);
    return n;
  }
  function say(text, bad) {
    C.note = text || "";
    if (refs.noteEl) {
      refs.noteEl.textContent = C.note;
      refs.noteEl.classList.toggle("hidden", !C.note);
      refs.noteEl.classList.toggle("bad", !!bad);
    }
  }

  // ---------------------------------------------------------------- views
  function standing(parent) { parent.appendChild(el("p", "chat-notice-block", NOTICE)); }

  function renderDisabled(b) {
    var v = el("div", "chat-view chat-disabled");
    v.appendChild(el("h3", "", "Chat is off"));
    v.appendChild(el("p", "muted", "Libre Chat is market talk among Libre Terminal users, carried over the open Nostr network: a global room, rooms you add, and direct messages. It is off every time Libre Terminal starts: nothing connects to any relay, and no key is created, until you turn it on. You then choose which chats to open."));
    standing(v);
    v.appendChild(btn("Enable Chat", "btn primary chat-enable", function (e) {
      e.currentTarget.disabled = true;
      api("POST", "/api/chat/enable", { enabled: true }).then(function (st) { applyState(st); })
        .catch(function (err) { say(errText(err, "Could not turn the chat on."), true); refreshStatus(); });
    }));
    noteLine(v);
    b.appendChild(v);
  }

  function renderOnboard(b) {
    var v = el("div", "chat-view chat-onboard");
    v.appendChild(el("h3", "", "Your chat key"));
    v.appendChild(el("p", "muted", "Posting needs a Nostr key. It stays on this computer; a passphrase encrypts it at rest (NIP-49)."));
    standing(v);
    if (C.status && C.status.foreign_identity === "windows") v.appendChild(el("p", "chat-foreign", FOREIGN_WINDOWS));
    var g = el("div", "chat-form");
    g.appendChild(el("div", "chat-label", "Generate a new key"));
    var gn = stopKeys(input("text", "Your name, as others will see it (optional)", "chat-onboard-name"));
    gn.maxLength = 64;
    g.appendChild(gn);
    var gp = input("password", "Passphrase (optional, recommended)");
    g.appendChild(gp);
    g.appendChild(btn("Generate Key", "btn primary chat-generate", function () {
      if (!okName(gn.value)) return;
      api("POST", "/api/chat/identity", { action: "generate", passphrase: gp.value || null })
        .then(function () { gp.value = ""; say(""); return nameAfterKey(gn.value); })
        .catch(function (err) { gp.value = ""; return keyRefused(err, "Could not create a key."); });
    }));
    v.appendChild(g);
    var im = el("div", "chat-form");
    im.appendChild(el("div", "chat-label", "Import a key"));
    var sec = input("password", "ncryptsec1… or nsec1…");
    var ip = input("password", "Passphrase (for ncryptsec, or to protect an nsec)");
    var iname = stopKeys(input("text", "Your name, as others will see it (optional)", "chat-onboard-name"));
    iname.maxLength = 64;
    im.appendChild(sec); im.appendChild(ip); im.appendChild(iname);
    im.appendChild(el("div", "muted small", "An nsec is read once and stored encrypted when you give a passphrase; it is never shown again."));
    im.appendChild(btn("Import Key", "btn chat-import", function () {
      var s = sec.value.trim();
      if (!/^(ncryptsec1|nsec1)/i.test(s)) { say("Paste an ncryptsec1… or nsec1… key.", true); return; }
      if (!okName(iname.value)) return;
      api("POST", "/api/chat/identity", { action: "import", secret: s, passphrase: ip.value || null })
        .then(function () { sec.value = ""; ip.value = ""; say(""); return nameAfterKey(iname.value); })
        .catch(function (err) { return keyRefused(err, "Could not import this key."); });
    }));
    v.appendChild(im);
    noteLine(v);
    b.appendChild(v);
    composeBox(b);
  }

  var FOREIGN_WINDOWS = "This folder holds a key made on Windows. It opens only there and is kept unchanged. To use it here: on that Windows computer choose Export ncryptsec in the chat settings, move identity.dpapi out of local/chat on this computer, then import the exported key.";

  /** A key was not created or imported. When another window made one meanwhile, leave this form and show that key. */
  function keyRefused(err, fallback) {
    say(errText(err, fallback), true);
    if (!err || err.status !== 409) return null;
    return api("GET", "/api/chat/status").then(function (st) {
      if (!st || !st.identity) return;
      applyState(st);
      say("A key was already saved on this computer, so no new one was made. This is the saved key.");
    }).catch(function () { return null; /* the message above stays */ });
  }

  function okName(v) {
    v = String(v || "").trim();
    if (v.length > 64 || /[\u0000-\u001f\u007f]/.test(v)) { say("Choose a name of up to 64 characters.", true); return false; }
    return true;
  }
  /** After a key is created or imported: save the optional name, then show the chat either way. */
  function nameAfterKey(v) {
    v = String(v || "").trim();
    if (!v) return refreshStatus();
    return api("POST", "/api/chat/identity", { action: "profile", name: v })
      .then(null, function (err) { say(errText(err, "Your key is ready, but the name was not saved."), true); })
      .then(function () { return refreshStatus(); });
  }

  function renderUnlock(b) {
    var v = el("div", "chat-view chat-unlock");
    v.appendChild(el("h3", "", "Unlock your key"));
    v.appendChild(el("p", "muted", "Your chat key is encrypted. Enter its passphrase to read direct messages and post."));
    if (C.status && C.status.foreign_identity === "mac_linux") v.appendChild(el("p", "chat-foreign", "This key was made on a Mac or Linux computer. Its passphrase opens it here too."));
    var f = el("form", "chat-form");
    var pp = input("password", "Passphrase");
    f.appendChild(pp);
    var go = btn("Unlock", "btn primary chat-unlock-btn");
    go.type = "submit";
    f.appendChild(go);
    f.addEventListener("submit", function (e) {
      e.preventDefault();
      api("POST", "/api/chat/identity", { action: "unlock", passphrase: pp.value })
        .then(function () { pp.value = ""; say(""); refreshStatus(); })
        .catch(function (err) { say(errText(err, "Could not unlock the key."), true); });
    });
    v.appendChild(f);
    standing(v);
    noteLine(v);
    b.appendChild(v);
    composeBox(b);
  }

  function renderMain(b) {
    var tabs = el("div", "chat-tabs");
    [["list", "Chats"], ["contacts", "Contacts"], ["settings", "Settings"]].forEach(function (t) {
      var on = t[0] === "list" ? (C.tab === "list" || C.tab === "room" || C.tab === "dms" || C.tab === "requests") : C.tab === t[0];
      var x = btn(t[1], "chat-tab" + (on ? " on" : ""), function () { setTab(t[0]); });
      x.dataset.tab = t[0];
      if (t[0] === "list") refs.chatsTab = x;
      tabs.appendChild(x);
    });
    b.appendChild(tabs);
    if (C.tab === "settings") return renderSettings(b);
    if (C.tab === "contacts") return renderContacts(b);
    if (C.tab === "room" && !(viewRoom() && viewRoom().open)) { C.tab = "list"; C.roomId = ""; C.mode = modeKey(); }
    if (C.tab === "list") return renderChats(b);
    if (C.tab === "requests") return renderRequests(b);
    if (C.tab === "dms" && !C.peer) return renderThreads(b);
    if (C.tab === "dms") {
      var bar = el("div", "chat-thread-bar");
      bar.appendChild(T.setIcon(btn(C.reqView ? "Requests" : "Chats", "icon-btn chat-back", C.reqView ? openRequests : showList, C.reqView ? "Back to the message requests" : "Back to the chat list"), "back"));
      authorNodes(bar, C.peer, nameOf(C.peer), "chat-thread-name");
      if (verified(C.peer)) bar.appendChild(verifiedMark(C.peer));
      var peer = C.peer;
      if (!C.reqView) bar.appendChild(btn(C.contacts[peer] ? "Edit contact" : "Save contact", "chat-act chat-thread-contact", function () { openContactForm(peer); }));
      b.appendChild(bar);
      if (C.reqView) {
        requestBanner(b, peer);
        refs.list = el("div", "chat-list chat-request-list");
        refs.list.setAttribute("role", "log");
        b.appendChild(refs.list);
        noteLine(b);
        return;
      }
    } else roomBar(b);
    toolbar(b);
    refs.list = el("div", "chat-list");
    refs.list.setAttribute("role", "log");
    b.appendChild(refs.list);
    noteLine(b);
    composeBox(b);
  }

  // ---------------------------------------------------------------- chat list view
  function renderChats(b) {
    var v = el("div", "chat-view chat-chats");
    quickBox(v);
    refs.chats = el("div", "chat-rows chat-switch");
    refs.chats.setAttribute("role", "list");
    refs.chatsKind = "switch";
    v.appendChild(refs.chats);
    var more = el("div", "muted small chat-manage-hint");
    more.appendChild(document.createTextNode("Share your card from Contacts. Add rooms, open or close chats and set notifications in "));
    more.appendChild(btn("Settings", "chat-inline-link chat-to-settings", function () { setTab("settings"); }));
    more.appendChild(document.createTextNode("."));
    v.appendChild(more);
    noteLine(v);
    b.appendChild(v);
    loadThreads();
  }
  /** The quick box: type a name to filter, Enter opens the first match; paste a contact card, an npub, a room invite or
      #room-name and Enter does the right thing. */
  function quickBox(v) {
    var f = el("form", "chat-form chat-quick-form");
    var qi = stopKeys(input("text", "Message someone… name, npub, contact card, room code or #room", "chat-quick"));
    qi.maxLength = 1000; qi.value = C.quick || "";
    qi.setAttribute("aria-label", "Find or start a chat");
    qi.addEventListener("input", function () { C.quick = qi.value; C.rowsSig = ""; renderChatRows(); });
    f.appendChild(qi);
    var go = btn("Go", "btn chat-quick-go");
    go.type = "submit";
    f.appendChild(go);
    f.addEventListener("submit", function (e) { e.preventDefault(); quickGo(qi.value.trim()); });
    refs.quick = qi;
    v.appendChild(f);
    refs.peek = el("div", "chat-card-peek-slot");
    v.appendChild(refs.peek);
    if (C.cardPeek) paintPeek(refs.peek, C.cardPeek);
  }
  function clearQuick() { C.quick = ""; if (refs.quick) refs.quick.value = ""; C.rowsSig = ""; }
  function matches(text) { var f = norm(C.quick); return !f || /^(ltcontact1|ltroom1|npub1)/.test(f) || norm(text).indexOf(f.replace(/^#/, "")) >= 0; }
  function quickGo(s) {
    s = String(s || "").trim();
    if (!s) return;
    if (/^ltcontact1/i.test(s)) return peekCard(s, refs.peek);
    if (/^ltroom1/i.test(s)) {
      clearQuick();
      return api("POST", "/api/chat/rooms", { action: "join_invite", code: s }).then(function (j) {
        applyRooms(j);
        if (j && j.room && HEX64.test(String(j.room.id || ""))) enterRoom(j.room.id, true);
        say("Joined " + roomLabel(j && j.room) + ".");
      }).catch(function (err) { say(errText(err, "Could not join with this invite code."), true); });
    }
    var hex = peerHex(s);
    if (hex) { clearQuick(); return openThread(hex); }
    if (/^#\S/.test(s)) {
      clearQuick();
      return api("POST", "/api/chat/rooms", { action: "join_name", name: s.slice(1) }).then(function (j) {
        applyRooms(j);
        if (j && j.room && HEX64.test(String(j.room.id || ""))) enterRoom(j.room.id, true);
      }).catch(function (err) { say(errText(err, "Could not join this room."), true); });
    }
    var first = refs.chats && refs.chats.querySelector(".chat-row:not(.hidden) .chat-row-name");
    if (first) { clearQuick(); first.click(); return; }
    say("No chat matches. Paste a contact card or an npub to start a conversation.", true);
  }
  /** People: DM threads newest first, then saved contacts without a thread (A-Z). */
  function people() {
    var seen = {}, out = [];
    (Array.isArray(C.dms) ? C.dms : []).forEach(function (t) {
      if (!t || !HEX64.test(String(t.peer || "")) || seen[t.peer]) return;
      seen[t.peer] = 1;
      if (t.name) C.profiles[t.peer] = C.profiles[t.peer] || { name: t.name };
      out.push({ peer: t.peer, ts: +t.last_ts || 0, unread: +t.unread || 0, preview: String(t.preview || "").slice(0, 120), mine: !!t.last_mine });
    });
    Object.keys(C.contacts).sort(function (a, x) { return norm(C.contacts[a].nickname) < norm(C.contacts[x].nickname) ? -1 : 1; }).forEach(function (pk) {
      if (!seen[pk]) out.push({ peer: pk, ts: 0, unread: 0, preview: "", mine: false });
    });
    return out;
  }
  function personRow(p) {
    var row = el("div", "chat-row chat-person" + (p.unread ? " unread" : ""));
    row.setAttribute("role", "listitem");
    row.dataset.peer = p.peer;
    var top = el("div", "chat-row-top");
    var name = btn("", "chat-row-name", function () { openThread(p.peer); }, "Open the conversation");
    authorNodes(name, p.peer, nameOf(p.peer), "chat-row-label");
    if (verified(p.peer)) name.appendChild(verifiedMark(p.peer));
    top.appendChild(name);
    if (p.ts) top.appendChild(el("span", "chat-row-time muted small", when(p.ts)));
    if (p.unread > 0) {
      var ub = el("span", "chat-badge chat-row-unread", p.unread > 99 ? "99+" : String(p.unread));
      ub.title = p.unread + " unread";
      top.appendChild(ub);
    }
    row.appendChild(top);
    row.appendChild(el("div", "chat-row-preview muted small", p.preview ? (p.mine ? "You: " : "") + p.preview : C.contacts[p.peer] ? "No messages yet" : ""));
    return row;
  }
  function paintSwitch(list, rs, st) {
    var ppl = people().filter(function (p) { return matches(nameOf(p.peer)) || matches(profileName(p.peer)); });
    list.appendChild(el("div", "chat-group", "People"));
    if (!dmsOpen()) {
      var off = el("div", "chat-row chat-person closed");
      off.dataset.chat = "dms";
      var t = el("div", "chat-row-top");
      t.appendChild(el("span", "chat-row-label muted", "Direct messages are closed"));
      t.appendChild(btn("Open", "btn chat-dms-open", function () { setDmsOpen(true); }, "Receive and send direct messages again"));
      off.appendChild(t);
      list.appendChild(off);
    } else {
      ppl.forEach(function (p) { list.appendChild(personRow(p)); });
      if (!ppl.length) list.appendChild(el("div", "chat-empty muted small", C.quick ? "No one matches." : "No conversations yet. Paste a contact card or an npub above, or hand out your card from Contacts."));
      var nreq = Math.max(0, +st.requests || 0);
      if (nreq) {
        var rq = btn("", "chat-row chat-requests-row", openRequests, "Messages from people who are not in your contacts");
        rq.appendChild(el("span", "chat-row-label", "Message requests"));
        rq.appendChild(el("span", "chat-requests-count muted", String(nreq)));
        list.appendChild(rq);
      }
    }
    list.appendChild(el("div", "chat-group", "Rooms"));
    rs.forEach(function (r) {
      var row = chatRow({
        key: r.id, label: roomLabel(r), tag: isGlobal(r) ? "lobby" : r.kind === "private" ? "private" : "named room",
        room: r, open: !!r.open, locked: !!r.locked, readOnly: !!r.read_only, unread: +r.unread || 0, mentions: +r.mentions || 0,
        enter: function () { enterRoom(r.id, true); }
      });
      if (!matches(roomLabel(r))) row.classList.add("hidden");
      list.appendChild(row);
    });
  }
  /** Settings section: the owner's local mutes (users, hidden messages, words), each with Unmute; add a muted word. */
  function mutedSection(v) {
    var m = el("div", "chat-manage chat-muted");
    m.appendChild(el("p", "muted small", "Mutes stay on this computer and are never published. A muted word hides room messages that contain it."));
    refs.mutes = el("div", "chat-mute-list");
    refs.mutes.setAttribute("role", "list");
    m.appendChild(refs.mutes);
    var f = el("form", "chat-form chat-add-form chat-mute-word-form");
    var w = stopKeys(input("text", "Word or phrase to mute", "chat-mute-word"));
    w.maxLength = 64;
    f.appendChild(w);
    var go = btn("Mute word", "btn");
    go.type = "submit";
    f.appendChild(go);
    f.addEventListener("submit", function (e) {
      e.preventDefault();
      var word = w.value.trim().toLowerCase();
      if (!word || word.length > 64) { say("Type a word or phrase of up to 64 characters.", true); return; }
      api("POST", "/api/chat/mute", { action: "mute", word: word }).then(function () {
        w.value = "";
        C.order = C.order.filter(function (id) {         // hide what is already on screen too
          var x = C.events[id];
          var drop = x && x.scope === "room" && String(x.content || "").toLowerCase().indexOf(word) >= 0;
          if (drop) delete C.events[id];
          return !drop;
        });
        say("Muted “" + word + "”.");
        loadMutes();
      }).catch(function (err) { say(errText(err, "Could not mute this word."), true); });
    });
    m.appendChild(f);
    v.appendChild(m);
    renderMutes();
    loadMutes();
  }
  function loadMutes() {
    return api("GET", "/api/chat/mutes", undefined, { cache: "no-store" }).then(function (j) {
      C.mutes = j && Array.isArray(j.mutes) ? j.mutes : [];
      renderMutes();
      return C.mutes;
    }).catch(function () { return null; });
  }
  function renderMutes() {
    var list = refs.mutes;
    if (!list) return;
    while (list.firstChild) list.removeChild(list.firstChild);
    var ms = Array.isArray(C.mutes) ? C.mutes : [];
    if (refs.sectMeta.muted) refs.sectMeta.muted.textContent = ms.length ? String(ms.length) : "";
    if (!ms.length) { list.appendChild(el("div", "chat-empty muted small", "Nothing muted.")); return; }
    ms.forEach(function (m) {
      var type = String(m.type || ""), target = String(m.target || "");
      if (!/^(pubkey|event|word)$/.test(type) || !target) return;
      var row = el("div", "chat-mute");
      row.setAttribute("role", "listitem");
      row.dataset.type = type;
      row.dataset.target = target;
      var who = function (pk) {
        var c = C.contacts[pk];
        return (c && c.nickname ? String(c.nickname) : String(m.name || "") || shortKey(pk)).slice(0, 64);
      };
      row.appendChild(el("span", "chat-mute-kind", type === "pubkey" ? "user" : type === "event" ? "message" : "word"));
      var txt = type === "pubkey" ? who(target) : type === "word" ? "“" + target + "”"
        : (m.pubkey ? who(String(m.pubkey)) + ": " : "") + (m.preview ? String(m.preview) : "(no longer stored)");
      var t = el("span", "chat-mute-text", txt);
      t.title = type === "word" ? target : type === "pubkey" ? target : String(m.preview || "");
      row.appendChild(t);
      var body = { action: "unmute" };
      body[type === "pubkey" ? "pubkey" : type === "event" ? "event_id" : "word"] = target;
      row.appendChild(btn(type === "event" ? "Unhide" : "Unmute", "chat-act chat-unmute", function (e) {
        e.currentTarget.disabled = true;
        api("POST", "/api/chat/mute", body).then(function () {
          C.histCursor = {};                               // the next time a chat is entered its history comes back in full
          say(type === "event" ? "Message shown again." : "Unmuted.");
          loadMutes();
        }).catch(function (err) { say(errText(err, "Could not unmute."), true); loadMutes(); });
      }, type === "event" ? "Show this message again" : "Stop muting"));
      list.appendChild(row);
    });
  }
  /** Settings section: every chat with its open/closed state and notify-while-closed, plus the add-room forms. */
  function manageChats(v) {
    var m = el("div", "chat-manage");
    var hd = el("div", "chat-mhead");
    hd.appendChild(el("span", "", "Chat"));
    var hn = el("span", "chat-mhead-notify", "Notify when closed");
    hn.title = NOTIFY_NOTE;
    hd.appendChild(hn);
    hd.appendChild(el("span", "chat-mhead-state", "State"));
    m.appendChild(hd);
    refs.chats = el("div", "chat-rows chat-manage-rows");
    refs.chats.setAttribute("role", "list");
    refs.chatsKind = "manage";
    m.appendChild(refs.chats);
    m.appendChild(el("div", "muted small chat-notify-note", NOTIFY_NOTE));
    v.appendChild(m);
  }
  /** A collapsible Settings section; whether it is open is remembered while the page lives. Returns its body. */
  function section(v, key, title, openByDefault) {
    var d = el("details", "chat-sect chat-sect-" + key);
    d.open = key in C.sect ? !!C.sect[key] : !!openByDefault;
    var s = el("summary", "");
    s.appendChild(el("span", "chat-sect-title", title));
    var meta = el("span", "chat-sect-meta", "");
    s.appendChild(meta);
    refs.sectMeta[key] = meta;
    d.appendChild(s);
    d.addEventListener("toggle", function () { C.sect[key] = d.open; });
    var body = el("div", "chat-sect-body");
    d.appendChild(body);
    v.appendChild(d);
    return body;
  }
  /** One row per chat; redrawn only when what it shows changes (a poll never resets a select in use). */
  function renderChatRows() {
    var list = refs.chats;
    if (!list) return;
    var st = C.status || {}, rs = rooms();
    var dmUnread = st.unread ? Math.max(0, +st.unread.dm || 0) : 0;
    var kind = refs.chatsKind === "manage" ? "manage" : "switch";
    var sig = JSON.stringify(kind === "switch" ? [kind, rs, dmsOpen(), dmUnread, C.dms, C.contacts, +st.requests || 0, C.quick]
      : [kind, rs, dmsOpen(), notifyValue(st.dms_notify_closed), dmUnread]);
    if (sig === C.rowsSig) return;
    C.rowsSig = sig;
    while (list.firstChild) list.removeChild(list.firstChild);
    if (kind === "switch") return paintSwitch(list, rs, st);
    var make = kind === "manage" ? manageRow : chatRow;
    rs.forEach(function (r) {
      list.appendChild(make({
        key: r.id, label: roomLabel(r), tag: r.kind === "private" ? "private" : r.kind === "named" ? "named room" : "",
        room: r, open: !!r.open, locked: !!r.locked, readOnly: !!r.read_only, notify: notifyValue(r.notify_closed), unread: +r.unread || 0, mentions: +r.mentions || 0,
        enter: function () { enterRoom(r.id, true); },
        toggle: function (on) { setRoomOpen(r.id, on); },
        setNotify: function (v) { return api("POST", "/api/chat/rooms", { action: "notify", room_id: r.id, notify_closed: v }).then(function (j) { applyRooms(j); }); }
      }));
    });
    list.appendChild(make({
      key: "dms", label: "Direct messages", tag: "", open: dmsOpen(), locked: false, notify: notifyValue(st.dms_notify_closed),
      unread: dmUnread, mentions: 0,
      enter: function () { openDms(true); },
      toggle: function (on) { setDmsOpen(on); },
      setNotify: function (v) { return api("POST", "/api/chat/settings", { dms_notify_closed: v }).then(function (s) { applyState(s); }); }
    }));
  }
  /** Chats tab row: the whole row enters the chat; a closed chat is opened first. */
  function chatRow(o) {
    var row = el("div", "chat-row" + (o.open ? "" : " closed") + (o.readOnly ? " read-only" : ""));
    row.setAttribute("role", "listitem");
    row.dataset.chat = o.key;
    var top = el("div", "chat-row-top");
    var name = btn("", "chat-row-name", o.enter, o.open ? "Enter this chat" : "Closed: click to open it and enter");
    name.appendChild(el("span", "chat-row-label", o.label));
    if (o.locked) name.appendChild(lockMark());
    if (o.tag) name.appendChild(el("span", "chat-row-kind", o.tag));
    if (o.readOnly) name.appendChild(el("span", "chat-row-readonly", "read-only"));
    if (!o.open) name.appendChild(el("span", "chat-row-state", "closed"));
    top.appendChild(name);
    if (o.unread > 0) {
      var ub = el("span", "chat-badge chat-row-unread", o.unread > 99 ? "99+" : String(o.unread));
      ub.title = o.unread + " unread";
      top.appendChild(ub);
    }
    if (o.mentions > 0) {
      var mb = el("span", "chat-mention-badge", "@" + (o.mentions > 99 ? "99+" : String(o.mentions)));
      mb.title = o.mentions + " unread mention" + (o.mentions === 1 ? "" : "s");
      top.appendChild(mb);
    }
    row.appendChild(top);
    return row;
  }
  /** Settings row: open/closed state switch and notify-while-closed. */
  function manageRow(o) {
    var row = el("div", "chat-row chat-mrow" + (o.open ? "" : " closed") + (o.readOnly ? " read-only" : ""));
    row.setAttribute("role", "listitem");
    row.dataset.chat = o.key;
    var top = el("div", "chat-row-top");
    var name = el("span", "chat-row-name");
    name.appendChild(el("span", "chat-row-label", o.label));
    if (o.locked) name.appendChild(lockMark());
    if (o.tag) name.appendChild(el("span", "chat-row-kind", o.tag));
    if (o.readOnly) name.appendChild(el("span", "chat-row-readonly", "read-only"));
    top.appendChild(name);
    var nl = el("span", "chat-row-notify");
    var sel = el("select", "chat-notify");
    sel.title = "Notify while closed. " + NOTIFY_NOTE;
    sel.setAttribute("aria-label", "Notify while closed: " + o.label);
    NOTIFY_OPTS.forEach(function (p) { var op = el("option", "", p[1]); op.value = p[0]; sel.appendChild(op); });
    sel.value = o.notify;
    sel.addEventListener("keydown", function (e) { if (e.key !== "Escape") e.stopPropagation(); });
    sel.addEventListener("change", function () {
      var v = notifyValue(sel.value);
      sel.disabled = true;
      o.setNotify(v).then(function () { say(""); C.rowsSig = ""; render(); })
        .catch(function (err) { say(errText(err, "Could not change the notifications."), true); C.rowsSig = ""; render(); });
    });
    nl.appendChild(sel);
    top.appendChild(nl);
    var tg = btn(o.open ? "Open" : "Closed", "btn chat-row-toggle " + (o.open ? "is-open" : "is-closed"),
      function (e) { e.currentTarget.disabled = true; o.toggle(!o.open); },
      o.open ? "Open: click to close (stop receiving this chat)" : "Closed: click to open (receive and read this chat)");
    tg.setAttribute("aria-pressed", o.open ? "true" : "false");
    top.appendChild(tg);
    row.appendChild(top);
    if (o.room && removable(o.room)) {
      var rm = el("div", "chat-mrow-acts");
      rm.appendChild(btn("Leave", "chat-act chat-leave", function () { leaveRoom(o.room, false); }, "Remove this room from your list (history stays on this computer)"));
      rm.appendChild(btn("Delete", "chat-act chat-leave-delete", function () { leaveRoom(o.room, true); }, "Remove this room and its messages from this computer"));
      row.appendChild(rm);
    }
    return row;
  }
  function addRoomForms(v) {
    var box = el("div", "chat-add");
    box.appendChild(el("div", "chat-label", "Add a room"));
    function form(cls, inp, label, onsubmit) {
      var f = el("form", "chat-form chat-add-form " + cls);
      stopKeys(inp);
      f.appendChild(inp);
      var go = btn(label, "btn");
      go.type = "submit";
      f.appendChild(go);
      f.addEventListener("submit", function (e) { e.preventDefault(); onsubmit(); });
      box.appendChild(f);
      return f;
    }
    var byName = input("text", "Room name, e.g. options-desk", "chat-join-name");
    byName.maxLength = 64;
    form("chat-join-name-form", byName, "Join by name", function () {
      var nm = byName.value.trim();
      if (!nm) { say("Type a room name.", true); return; }
      api("POST", "/api/chat/rooms", { action: "join_name", name: nm }).then(function (j) {
        byName.value = "";
        applyRooms(j);
        say("Joined " + roomLabel(j && j.room) + ".");
        render();
      }).catch(function (err) { say(errText(err, "Could not join this room."), true); });
    });
    var priv = input("text", "Private room name (optional)", "chat-create-name");
    priv.maxLength = 32;
    form("chat-create-form", priv, "Create private room", function () {
      api("POST", "/api/chat/rooms", { action: "create_private", name: priv.value.trim() }).then(function (j) {
        priv.value = "";
        applyRooms(j);
        render();
        var r = j && j.room;
        if (!r || !HEX64.test(String(r.id || ""))) return;
        say("Private room created. Share its invite code privately.");
        return fetchInvite(r);
      }).catch(function (err) { say(errText(err, "Could not create the room."), true); });
    });
    refs.invite = el("div", "chat-invite-slot");
    box.appendChild(refs.invite);
    var code = input("password", "Invite code (ltroom1…)", "chat-invite-input");
    code.maxLength = 512;
    form("chat-join-invite-form", code, "Join with invite code", function () {
      var c = code.value.trim();
      code.value = "";                                  // the code is key material: never left in the field
      if (!/^ltroom1/i.test(c)) { say("Paste an invite code starting with ltroom1.", true); return; }
      api("POST", "/api/chat/rooms", { action: "join_invite", code: c }).then(function (j) {
        applyRooms(j);
        say("Joined " + roomLabel(j && j.room) + ".");
        render();
      }).catch(function (err) { say(errText(err, "Could not join with this invite code."), true); });
    });
    v.appendChild(box);
  }

  // ---------------------------------------------------------------- invite code panel (fetched on demand, never kept)
  var inviteSeq = 0;                                       // bumped on every hide: a late answer is dropped
  function hideInvite() {
    inviteSeq++;
    var slot = refs.invite;
    if (slot) while (slot.firstChild) slot.removeChild(slot.firstChild);
  }
  function fetchInvite(r) {
    var seq = ++inviteSeq, slot = refs.invite;
    return api("POST", "/api/chat/rooms", { action: "invite_code", room_id: r.id }, { cache: "no-store" }).then(function (j) {
      var code = j && typeof j.code === "string" ? j.code : "";
      // only into the panel that asked, if it is still shown: never after close, Done or a view change
      if (!code || seq !== inviteSeq || !C.open || !slot || refs.invite !== slot || !slot.isConnected) return;
      showInvite(code, roomLabel(r));
    }).catch(function (err) { say(errText(err, "Could not show the invite code."), true); });
  }
  function showInvite(code, label) {
    var slot = refs.invite;
    if (!slot) return;
    hideInvite();
    var p = el("div", "chat-invite");
    p.appendChild(el("div", "chat-label", "Invite code · " + label));
    var c = el("div", "chat-invite-code", code);
    p.appendChild(c);
    p.appendChild(el("div", "muted small", INVITE_NOTE));
    var row = el("div", "chat-contact-btns");
    row.appendChild(btn("Copy", "btn chat-invite-copy", function () {
      copyText(c.textContent).then(function (okc) { say(okc ? "Invite code copied." : "Select the code and copy it."); });
    }));
    row.appendChild(btn("Done", "btn chat-invite-done", hideInvite, "Hide the code"));
    p.appendChild(row);
    slot.appendChild(p);
  }

  // ---------------------------------------------------------------- members of a private room (owner only)
  function fetchMembers(r) {
    if (refs.invite && refs.invite.querySelector(".chat-members")) { hideInvite(); return Promise.resolve(null); }
    var seq = ++inviteSeq, slot = refs.invite;
    return api("POST", "/api/chat/rooms", { action: "members", room_id: r.id }).then(function (j) {
      if (seq !== inviteSeq || !C.open || !slot || refs.invite !== slot || !slot.isConnected) return;
      showMembers(r, j && Array.isArray(j.members) ? j.members : []);
    }).catch(function (err) { say(errText(err, "Could not list the members."), true); });
  }
  function showMembers(r, members) {
    var slot = refs.invite;
    if (!slot) return;
    hideInvite();
    var p = el("div", "chat-invite chat-members");
    p.appendChild(el("div", "chat-label", "Members seen posting · " + roomLabel(r)));
    if (!members.length) p.appendChild(el("div", "muted small", "Nobody else has posted here yet."));
    members.forEach(function (m) {
      if (!HEX64.test(String(m.pubkey || ""))) return;
      var row = el("div", "chat-member");
      var info = el("div", "chat-member-info");
      info.appendChild(el("span", "chat-member-name", nameOf(m.pubkey)));
      if (m.last_ts) info.appendChild(el("span", "chat-member-seen muted small", "last posted " + when(m.last_ts)));
      row.appendChild(info);
      row.appendChild(btn("Remove", "btn chat-member-remove", function () { removeMember(r, m.pubkey); }, "Move everyone else to a new room without this member"));
      p.appendChild(row);
    });
    p.appendChild(el("div", "muted small", "Removing someone creates a new room for the others and leaves this one read-only. Members who never posted are not listed and are not moved: send them a fresh invite."));
    var done = el("div", "chat-contact-btns");
    done.appendChild(btn("Done", "btn chat-invite-done", hideInvite, "Hide the members"));
    p.appendChild(done);
    slot.appendChild(p);
  }
  function removeMember(r, pk) {
    if (!window.confirm("Remove " + nameOf(pk) + " from " + roomLabel(r) + "? Everyone else seen posting moves to a new room; this one becomes read-only.")) return Promise.resolve(null);
    var btns = refs.invite ? Array.prototype.slice.call(refs.invite.querySelectorAll(".chat-member-remove")) : [];
    btns.forEach(function (b) { b.disabled = true; });
    return api("POST", "/api/chat/rooms", { action: "remove_member", room_id: r.id, pubkey: pk }).then(function (j) {
      applyRooms(j);
      hideInvite();
      var moved = j && j.room && j.room.id;
      var failed = j && Array.isArray(j.failed) ? j.failed.length : 0;
      if (moved && roomOf(moved)) enterRoom(moved, true); else render();
      say("Moved to a new room." + (failed ? " " + failed + " member(s) could not be told." : "") + (j && j.note ? " " + j.note : ""), !!failed);
      return j;
    }).catch(function (err) {
      btns.forEach(function (b) { b.disabled = false; });
      say(errText(err, "Could not remove the member."), true);
      return null;
    });
  }

  // ---------------------------------------------------------------- room view bar
  function roomBar(b) {
    var r = viewRoom();
    var bar = el("div", "chat-thread-bar chat-room-bar");
    bar.appendChild(T.setIcon(btn("Chats", "icon-btn chat-back", showList, "Back to the chat list"), "back"));
    var nm = el("span", "chat-thread-name chat-room-name", roomLabel(r));
    bar.appendChild(nm);
    if (r.locked) bar.appendChild(lockMark());
    if (r.read_only) bar.appendChild(el("span", "chat-read-only", "read-only"));
    var acts = el("span", "chat-room-acts");
    if (r.read_only && roomOf(r.moved_to)) acts.appendChild(btn("Go to the new room", "chat-act chat-moved-btn", function () { enterRoom(r.moved_to, true); }, "The owner moved this room's members there"));
    if (r.kind === "private" && !r.read_only) acts.appendChild(btn("Invite code", "chat-act chat-invite-btn", function () { fetchInvite(r); }, "Show this private room's invite code"));
    if (r.kind === "private" && r.is_owner && !r.read_only && !r.locked) acts.appendChild(btn("Members", "chat-act chat-members-btn", function () { fetchMembers(r); }, "Members seen posting; remove one"));
    acts.appendChild(btn("Close", "chat-act chat-room-close", function () { setRoomOpen(r.id, false); }, "Close this chat: stop receiving its messages"));
    if (removable(r)) {
      acts.appendChild(btn("Leave", "chat-act chat-leave", function () { leaveRoom(r, false); }, "Remove this room from your list (history stays on this computer)"));
      acts.appendChild(btn("Leave and delete history", "chat-act chat-leave-delete", function () { leaveRoom(r, true); }, "Remove this room and its messages from this computer"));
    }
    bar.appendChild(acts);
    b.appendChild(bar);
    if (r.read_only) {
      var ro = el("div", "chat-readonly-banner");
      ro.appendChild(el("span", "", "This room is read-only — members moved to a new room."));
      if (roomOf(r.moved_to)) ro.appendChild(btn("Open new room", "btn chat-moved-inline", function () { enterRoom(r.moved_to, true); }, "Switch to the new room"));
      b.appendChild(ro);
    }
    refs.invite = el("div", "chat-invite-slot chat-invite-room");
    b.appendChild(refs.invite);
  }
  function dmsBar(v) {
    var bar = el("div", "chat-thread-bar chat-dms-bar");
    bar.appendChild(T.setIcon(btn("Chats", "icon-btn chat-back", showList, "Back to the chat list"), "back"));
    bar.appendChild(el("span", "chat-thread-name", "Direct messages"));
    var acts = el("span", "chat-room-acts");
    acts.appendChild(btn("Close", "chat-act chat-room-close", function () { setDmsOpen(false); }, "Close direct messages: stop receiving them"));
    bar.appendChild(acts);
    v.appendChild(bar);
  }

  function composeBox(b) {
    var c = el("div", "chat-compose");
    var rb = el("div", "chat-replybar hidden");
    refs.replyLabel = el("span", "", "");
    rb.appendChild(refs.replyLabel);
    rb.appendChild(T.setIcon(btn("", "icon-btn", function () {
      if (C.editing) { C.editing = ""; C.draft = ""; if (refs.input) refs.input.value = ""; }
      C.replyTo = ""; updateCompose();
    }, "Cancel"), "close"));
    c.appendChild(rb);
    var menu = el("div", "chat-mention-menu hidden");
    menu.setAttribute("role", "listbox");
    menu.setAttribute("aria-label", "Mention someone");
    c.appendChild(menu);
    var row = el("div", "chat-compose-row");
    var ta = el("textarea", "chat-input");
    ta.rows = 2; ta.maxLength = 2000; ta.value = C.draft;
    ta.addEventListener("input", function () { C.draft = ta.value; updateMentionMenu(); });
    ta.addEventListener("click", function () { updateMentionMenu(); });
    ta.addEventListener("keydown", function (e) {
      var mm = refs.mentionMenu;
      if (mm && mm.items && mm.items.length && !mm.classList.contains("hidden")) {
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          e.preventDefault();
          mm.active = (mm.active + (e.key === "ArrowDown" ? 1 : mm.items.length - 1)) % mm.items.length;
          paintMentionMenu();
          e.stopPropagation();
          return;
        }
        if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); insertMention(mm.items[mm.active]); e.stopPropagation(); return; }
        if (e.key === "Escape") { e.preventDefault(); hideMentionMenu(); e.stopPropagation(); return; }
      }
      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
      e.stopPropagation();
    });
    refs.mentionMenu = menu;
    row.appendChild(ta);
    var cb = T.setIcon(btn("Card", "btn chat-card-add", function () { startPick(); }, "Attach a card of the open dashboard tab"), "plus");
    row.appendChild(cb);
    var sb = btn("Send", "btn primary chat-send", function () { send(); });
    row.appendChild(sb);
    refs.attach = el("div", "chat-attach-row");
    c.appendChild(refs.attach);
    c.appendChild(row);
    refs.compose = c; refs.input = ta; refs.send = sb; refs.replyBar = rb; refs.cardBtn = cb;
    b.appendChild(c);
    paintAttach();
  }

  // ---------------------------------------------------------------- @mentions
  /** Keys to offer for "@prefix": saved contacts first (by nickname), then other known profiles; never the owner. */
  function mentionCandidates(prefix) {
    var p = norm(prefix), me = identity() && identity().pubkey, out = [], seen = {};
    function hit(pk, label) {
      return !p || norm(label).indexOf(p) === 0 || norm(handleOf(label)).indexOf(p) === 0 || String(pk).indexOf(p) === 0;
    }
    function add(pk, label, contact) {
      if (out.length >= MAX_MENTION_ITEMS || seen[pk] || pk === me || !/^[0-9a-f]{64}$/.test(pk)) return;
      if (!hit(pk, label)) return;
      seen[pk] = 1;
      out.push({ pubkey: pk, label: String(label || shortKey(pk)).slice(0, 64), handle: handleOf(label) || pk.slice(0, 12), contact: contact });
    }
    Object.keys(C.contacts).map(function (k) { return C.contacts[k]; })
      .sort(function (a, b) { return norm(a.nickname) < norm(b.nickname) ? -1 : norm(a.nickname) > norm(b.nickname) ? 1 : (a.pubkey < b.pubkey ? -1 : a.pubkey > b.pubkey ? 1 : 0); })
      .forEach(function (c) { add(c.pubkey, c.nickname, true); });
    Object.keys(C.profiles).sort(function (a, b) { var na = norm(profileName(a)), nb = norm(profileName(b)); return na < nb ? -1 : na > nb ? 1 : (a < b ? -1 : a > b ? 1 : 0); })
      .forEach(function (pk) { if (profileName(pk)) add(pk, profileName(pk), false); });
    return out;
  }
  function activeMention() {
    var ta = refs.input;
    if (!ta || ta.disabled) return null;
    var pos = ta.selectionStart == null ? ta.value.length : ta.selectionStart;
    var m = /(?:^|[^\w@])@([A-Za-z0-9._-]{0,32})$/.exec(ta.value.slice(0, pos));
    return m ? { prefix: m[1], start: pos - m[1].length - 1, end: pos } : null;
  }
  function hideMentionMenu() {
    var mm = refs.mentionMenu;
    if (!mm) return;
    mm.items = []; mm.active = 0;
    while (mm.firstChild) mm.removeChild(mm.firstChild);
    mm.classList.add("hidden");
  }
  function updateMentionMenu() {
    var mm = refs.mentionMenu, at = activeMention();
    if (!mm) return;
    if (!at) return hideMentionMenu();
    mm.items = mentionCandidates(at.prefix);
    mm.active = 0;
    if (!mm.items.length) return hideMentionMenu();
    paintMentionMenu();
  }
  function paintMentionMenu() {
    var mm = refs.mentionMenu;
    while (mm.firstChild) mm.removeChild(mm.firstChild);
    mm.items.forEach(function (cand, i) {
      var it = btn("", "chat-mention-item" + (i === mm.active ? " on" : "") + (cand.contact ? " contact" : ""), function () { insertMention(cand); });
      it.setAttribute("role", "option");
      it.setAttribute("aria-selected", i === mm.active ? "true" : "false");
      it.addEventListener("mousedown", function (e) { e.preventDefault(); });   // keep the caret in the message box
      it.appendChild(el("span", "chat-mention-label", cand.label));
      it.appendChild(el("span", "muted small", (cand.contact ? "contact · " : "") + shortKey(cand.pubkey)));
      mm.appendChild(it);
    });
    mm.classList.remove("hidden");
  }
  function insertMention(cand) {
    var ta = refs.input, at = activeMention();
    if (!ta || !cand) return hideMentionMenu();
    var start = at ? at.start : ta.value.length, end = at ? at.end : ta.value.length;
    var ins = "@" + cand.handle + " ";
    ta.value = ta.value.slice(0, start) + ins + ta.value.slice(end);
    var caret = start + ins.length;
    try { ta.setSelectionRange(caret, caret); } catch (e) { /* not focusable */ }
    C.mentions[cand.handle.toLowerCase()] = cand.pubkey;
    C.draft = ta.value;
    hideMentionMenu();
    ta.focus();
  }
  /** Keys of the @handles picked from the menu that are still in the text. */
  function pickedMentions(content) {
    var out = [];
    Object.keys(C.mentions).forEach(function (h) {
      var pk = C.mentions[h];
      if (/^[0-9a-f]{64}$/.test(pk) && out.indexOf(pk) < 0 && handleRe(h).test(content)) out.push(pk);
    });
    return out.slice(0, 16);
  }

  // ---------------------------------------------------------------- local contacts (this computer only)
  function setContacts(list) {
    var next = {};
    (Array.isArray(list) ? list : []).forEach(function (c) {
      if (c && /^[0-9a-f]{64}$/.test(String(c.pubkey || "")) && typeof c.nickname === "string" && c.nickname) {
        next[c.pubkey] = {
          pubkey: c.pubkey, npub: String(c.npub || ""), nickname: c.nickname.slice(0, 64), note: String(c.note || "").slice(0, 256),
          profile_name: String(c.profile_name || "").slice(0, 64), updated_at: +c.updated_at || 0,
          origin: /^(card|hello|accepted)$/.test(String(c.origin || "")) ? c.origin : ""
        };
      }
    });
    var same = JSON.stringify(next) === JSON.stringify(C.contacts);
    C.contacts = next;
    return !same;
  }
  function loadContacts() {
    if (!enabled()) return Promise.resolve(null);
    return api("GET", "/api/chat/contacts").then(function (j) {
      if (setContacts(j && j.contacts)) {
        if (C.tab === "contacts" || (C.tab === "dms" && C.peer)) render(true);
        else if (refs.list) renderList();
      }
      return C.contacts;
    }).catch(function () { return null; /* contacts are optional; names fall back to profiles */ });
  }
  function openContactForm(pk) {
    var c = C.contacts[pk];
    C.contactDraft = { pubkey: pk, nickname: c ? c.nickname : profileName(pk), note: c ? c.note : "" };
    C.tab = "contacts"; C.peer = ""; C.note = "";
    clearSearchState();
    render();
  }
  function saveContact(pk, nickname, note) {
    return api("POST", "/api/chat/contacts", { action: "set", pubkey: pk, nickname: nickname, note: note || "" }).then(function (j) {
      setContacts(j && j.contacts);
      C.contactDraft = null;
      render(true);
      say("Contact saved on this computer.");
      return j;
    }).catch(function (err) { say(errText(err, "Could not save the contact."), true); return null; });
  }
  function removeContact(pk) {
    return api("POST", "/api/chat/contacts", { action: "delete", pubkey: pk }).then(function (j) {
      setContacts(j && j.contacts);
      render(true);
      say("Contact removed.");
      return j;
    }).catch(function (err) { say(errText(err, "Could not remove the contact."), true); return null; });
  }
  // ---------------------------------------------------------------- contact cards (shown on demand, never kept)
  /** QR rows ("0"/"1") -> an inline SVG (no image, no remote request), with the 4-module quiet zone. */
  function qrSvg(rows) {
    var NS = "http://www.w3.org/2000/svg";
    if (!Array.isArray(rows) || !rows.length || rows.length > 177) return null;
    var n = rows.length, size = n + 8, d = [];
    for (var y = 0; y < n; y++) {
      var r = String(rows[y]);
      if (r.length !== n || !/^[01]+$/.test(r)) return null;
      for (var x = 0; x < n; x++) if (r.charAt(x) === "1") d.push("M" + (x + 4) + " " + (y + 4) + "h1v1h-1z");
    }
    var svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 " + size + " " + size);
    svg.setAttribute("class", "chat-qr");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", "QR code of your contact card");
    svg.setAttribute("shape-rendering", "crispEdges");
    var bg = document.createElementNS(NS, "rect");
    bg.setAttribute("width", String(size)); bg.setAttribute("height", String(size)); bg.setAttribute("fill", "#fff");
    svg.appendChild(bg);
    var path = document.createElementNS(NS, "path");
    path.setAttribute("d", d.join("")); path.setAttribute("fill", "#000");
    svg.appendChild(path);
    return svg;
  }
  function hideCard() { C.myCard = null; paintCard(); }     // back to the "Show my card" button
  function paintCard() {
    var slot = refs.cardSlot, cd = C.myCard;
    if (!slot) return;
    while (slot.firstChild) slot.removeChild(slot.firstChild);
    if (!cd || typeof cd.code !== "string" || !/^ltcontact1/.test(cd.code)) {
      slot.appendChild(btn("Show my card", "btn primary chat-card-show", function () { showCard(); }, "Your contact card: a QR code and a link to hand out"));
      return;
    }
    var box = el("div", "chat-card");
    var svg = qrSvg(cd.qr);
    if (svg) box.appendChild(svg);
    var side = el("div", "chat-card-side");
    side.appendChild(el("div", "chat-card-name", String(cd.name || "") || "(no display name set)"));
    var code = el("textarea", "chat-card-code");
    code.readOnly = true; code.rows = 3; code.value = cd.code;
    side.appendChild(code);
    var acts = el("div", "chat-contact-btns");
    acts.appendChild(btn("Copy", "btn chat-card-copy", function () {
      copyText(cd.code).then(function (okc) { if (!okc) { code.focus(); code.select(); } say(okc ? "Card copied." : "Select and copy the card."); });
    }));
    acts.appendChild(btn("Reset card", "btn chat-card-reset", function () {
      if (!window.confirm("Reset your card? Cards you handed out still add you, but their hellos will land in your Requests.")) return;
      api("POST", "/api/chat/card", { action: "reset" }).then(function (j) { C.myCard = j; paintCard(); say("New card ready."); })
        .catch(function (err) { say(errText(err, "Could not reset the card."), true); });
    }, "Make a new card"));
    acts.appendChild(btn("Hide", "btn chat-card-hide", function () { hideCard(); }));
    side.appendChild(acts);
    box.appendChild(side);
    slot.appendChild(box);
    slot.appendChild(el("div", "muted small chat-card-note", CARD_NOTE));
  }
  function showCard() {
    return api("GET", "/api/chat/card", undefined, { cache: "no-store" }).then(function (j) {
      if (!C.open || C.tab !== "contacts") return null;
      C.myCard = j && typeof j === "object" ? j : null;
      paintCard();
      return j;
    }).catch(function (err) { say(errText(err, "Could not show your card."), true); return null; });
  }
  /** Read a pasted card (nothing is added yet) and show who it is, with a nickname and the hello choice. */
  function peekCard(code, slot) {
    return api("POST", "/api/chat/card", { action: "read", code: code }).then(function (j) {
      if (!j || !HEX64.test(String(j.pubkey || ""))) return null;
      if (j.is_me) { say("That is your own card.", true); return null; }
      if (j.is_contact) { clearQuick(); C.cardPeek = null; say(""); openThread(j.pubkey); return null; }
      C.cardPeek = { code: code, info: j };
      if (slot) paintPeek(slot, C.cardPeek);
      return j;
    }).catch(function (err) { say(errText(err, "This is not a valid contact card."), true); return null; });
  }
  function paintPeek(slot, pk) {
    while (slot.firstChild) slot.removeChild(slot.firstChild);
    var info = pk.info, f = el("form", "chat-form chat-card-peek");
    f.appendChild(el("div", "chat-label", "Add from a contact card"));
    var who = el("div", "chat-card-who");
    who.appendChild(el("span", "chat-card-name", String(info.name || "") || "(no name on the card)"));
    var key = el("span", "chat-npub small", String(info.npub || "").slice(0, 24) + "…");
    key.title = info.pubkey;
    who.appendChild(key);
    f.appendChild(who);
    var nk = stopKeys(input("text", "Nickname", "chat-card-nick")); nk.maxLength = 64; nk.value = String(info.name || "").slice(0, 64);
    f.appendChild(nk);
    var hl = el("label", "chat-check chat-card-hello");
    var cb = document.createElement("input"); cb.type = "checkbox"; cb.checked = true;
    hl.appendChild(cb);
    hl.appendChild(document.createTextNode(info.has_intro ? " Say hello: you land straight in their inbox" : " Say hello (this card has no intro code: your hello reaches their Requests)"));
    f.appendChild(hl);
    var row = el("div", "chat-contact-btns");
    var add = btn("Add and message", "btn primary chat-card-add");
    add.type = "submit";
    row.appendChild(add);
    row.appendChild(btn("Cancel", "btn chat-card-cancel", function () { C.cardPeek = null; while (slot.firstChild) slot.removeChild(slot.firstChild); }));
    f.appendChild(row);
    f.addEventListener("submit", function (e) {
      e.preventDefault();
      add.disabled = true;
      api("POST", "/api/chat/card", { action: "add", code: pk.code, nickname: nk.value.trim(), hello: !!cb.checked }).then(function (j) {
        C.cardPeek = null;
        clearQuick();
        setContacts(j && j.contacts);
        var h = (j && j.hello) || {};
        loadThreads();
        openThread(info.pubkey);
        say(h.sent ? "Contact added; hello sent." : cb.checked ? "Contact added; the hello was not sent (" + String(h.error || "offline").slice(0, 80) + ")." : "Contact added.", !h.sent && cb.checked);
      }).catch(function (err) { add.disabled = false; say(errText(err, "Could not add this card."), true); });
    });
    slot.appendChild(f);
  }

  function renderContacts(b) {
    var v = el("div", "chat-view chat-contacts");
    var mine = el("div", "chat-form chat-my-card");
    mine.appendChild(el("div", "chat-label", "Your contact card"));
    refs.cardSlot = el("div", "chat-card-slot");
    mine.appendChild(refs.cardSlot);
    v.appendChild(mine);
    paintCard();
    var d = C.contactDraft || { pubkey: "", nickname: "", note: "" };
    var f = el("form", "chat-form chat-contact-form");
    f.appendChild(el("div", "chat-label", d.pubkey && C.contacts[d.pubkey] ? "Edit contact" : "Add a contact"));
    var pk = input("text", "Contact card (ltcontact1…), npub1… or 64-hex key", "chat-contact-key"); pk.value = d.pubkey || ""; pk.maxLength = 1000;
    var nk = input("text", "Nickname", "chat-contact-nick"); nk.maxLength = 64; nk.value = String(d.nickname || "").slice(0, 64);
    var nt = input("text", "Note (optional)", "chat-contact-note"); nt.maxLength = 256; nt.value = String(d.note || "");
    [pk, nk, nt].forEach(function (x) { x.addEventListener("keydown", function (e) { e.stopPropagation(); }); f.appendChild(x); });
    f.appendChild(el("div", "muted small", "Nicknames and notes stay on this computer and are never published. A saved nickname replaces the name a key gives itself."));
    var row = el("div", "chat-contact-btns");
    var save = btn("Save contact", "btn primary chat-contact-save");
    save.type = "submit";
    row.appendChild(save);
    if (C.contactDraft) row.appendChild(btn("Cancel", "btn", function () { C.contactDraft = null; say(""); render(true); }));
    f.appendChild(row);
    var peekSlot = el("div", "chat-card-peek-slot");
    f.addEventListener("submit", function (e) {
      e.preventDefault();
      if (/^ltcontact1/i.test(pk.value.trim())) { peekCard(pk.value.trim(), peekSlot); return; }
      var hex = peerHex(pk.value);
      if (!hex) { say("Not a valid npub or 64-character hex key.", true); return; }
      var name = nk.value.trim();
      if (!name || name.length > 64 || /[\u0000-\u001f\u007f]/.test(name)) { say("Choose a nickname of 1 to 64 characters.", true); return; }
      saveContact(hex, name, nt.value.trim());
    });
    v.appendChild(f);
    v.appendChild(peekSlot);
    noteLine(v);
    var list = el("div", "chat-contacts-list");
    var all = Object.keys(C.contacts).map(function (k) { return C.contacts[k]; })
      .sort(function (a, x) { return norm(a.nickname) < norm(x.nickname) ? -1 : norm(a.nickname) > norm(x.nickname) ? 1 : (a.pubkey < x.pubkey ? -1 : 1); });
    if (!all.length) list.appendChild(el("div", "chat-empty muted", "No saved contacts yet. Use Contact on a message, or add a key above."));
    all.forEach(function (c) {
      var r = el("div", "chat-contact");
      r.dataset.pubkey = c.pubkey;
      var line = el("div", "chat-contact-line");
      line.appendChild(el("span", "chat-contact-name", c.nickname));
      if (c.profile_name && norm(c.profile_name) !== norm(c.nickname)) {
        var pn = el("span", "chat-contact-profile muted small", "profile: " + c.profile_name);
        pn.title = "The name this key publishes (not verified)";
        line.appendChild(pn);
      }
      if (verified(c.pubkey)) line.appendChild(verifiedMark(c.pubkey));
      else if (c.origin === "accepted") line.appendChild(el("span", "chat-contact-origin muted small", "accepted request"));
      r.appendChild(line);
      var key = el("div", "chat-npub small", c.npub ? c.npub.slice(0, 24) + "…" : shortKey(c.pubkey));
      key.title = c.pubkey;
      r.appendChild(key);
      if (c.note) r.appendChild(el("div", "chat-contact-notes muted small", c.note));
      var acts = el("div", "chat-contact-btns");
      acts.appendChild(btn("Message", "btn chat-contact-dm", function () { openThread(c.pubkey); }, "Open the conversation"));
      acts.appendChild(btn("Edit", "btn chat-contact-edit", function () { C.contactDraft = { pubkey: c.pubkey, nickname: c.nickname, note: c.note }; say(""); render(true); }));
      acts.appendChild(btn("Remove", "btn chat-contact-remove", function () { removeContact(c.pubkey); }));
      r.appendChild(acts);
      list.appendChild(r);
    });
    v.appendChild(list);
    b.appendChild(v);
    loadContacts();
  }

  // ---------------------------------------------------------------- local search and export
  function viewScope() {
    if (C.tab === "dms" && C.peer) return { scope: "dm", peer: C.peer, room_id: "" };
    if (C.tab === "room" && C.roomId) return { scope: "room", peer: "", room_id: C.roomId };
    return { scope: "all", peer: "", room_id: "" };
  }
  function scopeQuery() {
    var v = viewScope();
    return "scope=" + v.scope + (v.room_id ? "&room_id=" + v.room_id : "") + (v.peer ? "&peer=" + v.peer : "");
  }
  function viewKey() { return C.tab + ":" + C.roomId + ":" + C.peer; }
  function clearSearchState() { C.searchResults = null; C.searchQuery = ""; C.searchKey = ""; }
  function clearSearch() {
    clearSearchState();
    if (refs.search) refs.search.value = "";
    if (refs.list) { delete refs.list.dataset.seen; renderList(); }
  }
  function runSearch(q) {
    q = String(q == null ? (refs.search ? refs.search.value : "") : q).trim().slice(0, 200);
    if (!q) { clearSearch(); return Promise.resolve(null); }
    var key = viewKey();
    if (viewScope().scope === "all") return Promise.resolve(null);
    C.searchQuery = q;
    return api("GET", "/api/chat/search?q=" + encodeURIComponent(q) + "&" + scopeQuery()).then(function (j) {
      if (C.searchQuery !== q || viewKey() !== key) return null;
      Object.keys((j && j.profiles) || {}).forEach(function (pk) { if (j.profiles[pk] && typeof j.profiles[pk] === "object") C.profiles[pk] = j.profiles[pk]; });
      C.searchResults = (j && Array.isArray(j.events) ? j.events : []).filter(function (ev) { return ev && typeof ev === "object" && ev.id; });
      C.searchKey = key;
      say("");
      if (refs.list) { refs.list.scrollTop = 0; renderList(); }
      return C.searchResults;
    }).catch(function (err) { say(errText(err, "Could not search the local history."), true); return null; });
  }
  function exportHistory(fmt) {
    fmt = fmt === "json" ? "json" : "csv";
    var v = viewScope(), slug = v.peer ? "dm-" + v.peer.slice(0, 12) : v.room_id ? "room-" + v.room_id.slice(0, 12) : v.scope;
    var fallback = "libre-terminal-chat-" + slug + "." + fmt;
    return T.request("/api/chat/export?format=" + fmt + "&" + scopeQuery(), { timeout: 60000 }).then(function (resp) {
      if (!resp.ok) return resp.text().then(function (txt) { throw T.httpError(resp.status, txt); });
      var cd = resp.headers.get("content-disposition") || "";
      var m = /filename="(libre-terminal-chat-[A-Za-z0-9-]{1,40}\.(?:csv|json))"/.exec(cd);
      var name = m ? m[1] : fallback;
      return resp.blob().then(function (blob) {
        var url = URL.createObjectURL(blob), a = document.createElement("a");
        a.href = url; a.download = name; a.rel = "noopener"; a.className = "hidden";
        document.body.appendChild(a);
        try { a.click(); } finally {
          a.remove();
          setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
        }
        say("Exported " + name + ".");
        return name;
      });
    }).catch(function (err) { say(errText(err, "Could not export the history."), true); return null; });
  }
  function toolbar(b) {
    var bar = el("div", "chat-toolbar");
    var si = input("text", "Search local history…", "chat-search");
    si.maxLength = 200; si.value = C.searchQuery || "";
    si.setAttribute("aria-label", "Search local history");
    si.addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); runSearch(); }
      else if (e.key === "Escape") { e.preventDefault(); clearSearch(); }
      e.stopPropagation();
    });
    bar.appendChild(si);
    bar.appendChild(btn("Search", "btn chat-search-go", function () { runSearch(); }, "Search the messages stored on this computer"));
    bar.appendChild(btn("Clear", "btn chat-search-clear", function () { clearSearch(); }, "Back to the live feed"));
    bar.appendChild(btn("CSV", "btn chat-export-btn", function () { exportHistory("csv"); }, "Export this history as CSV (local copy)"));
    bar.appendChild(btn("JSON", "btn chat-export-btn", function () { exportHistory("json"); }, "Export this history as JSON (local copy)"));
    refs.search = si;
    b.appendChild(bar);
  }

  // ---------------------------------------------------------------- shared cards
  function itemTitle(it, fallback) {
    var t = it && (it.title || it.name || (typeof T.titleOf === "function" && it.widgetId ? T.titleOf(it.widgetId) : ""));
    return String(t || fallback || (it && it.uid) || "Card").slice(0, 120);
  }
  function generatedDash(id) {
    var gen = T.S && Array.isArray(T.S.generated) ? T.S.generated : [];
    return gen.filter(function (d) { return d && d.id === id; })[0] || null;
  }
  /** The open tab's shareable cards (built-in dashboards only: the receiver resolves ids against the shipped layout). */
  function shareable() {
    var cur = T.S && T.S.cur, d = cur && generatedDash(cur.id);
    var tab = d && (d.tabs || []).filter(function (t) { return t && t.id === T.S.tabId; })[0];
    if (!tab) return null;
    var g = (cur.groups || []).filter(function (x) { return x && x.paramName === "symbol"; })[0];
    var tk = g && typeof g.value === "string" ? g.value.trim().toUpperCase() : "";
    return {
      dash: d, tab: tab, items: (tab.items || []).filter(function (it) { return it && typeof it.uid === "string" && CARD_ID_RE.test(it.uid); }),
      ticker: TICKER_RE.test(tk) ? tk : "", group: g ? g.name : ""
    };
  }
  function attach(sh, it) {
    var hasGroup = sh.group && (it.groups || []).indexOf(sh.group) >= 0;
    C.card = { dashboard_id: sh.dash.id, card_id: it.uid, ticker: hasGroup ? sh.ticker : "", label: String(sh.dash.name || sh.dash.id) + " › " + itemTitle(it) };
    C.picking = false;
    paintAttach();
  }
  function startPick() {
    if (!composeEnabled()) return;
    var sh = shareable();
    if (!sh || !sh.items.length) { say("Open a tab of a built-in dashboard to share one of its cards."); return; }
    say("");
    if (sh.items.length === 1) return attach(sh, sh.items[0]);
    C.picking = !C.picking;
    paintAttach();
  }
  function paintAttach() {
    var box = refs.attach;
    if (!box) return;
    while (box.firstChild) box.removeChild(box.firstChild);
    if (C.card) {
      var pill = el("span", "chat-attach");
      pill.appendChild(el("span", "chat-attach-label", C.card.label + (C.card.ticker ? " ($" + C.card.ticker + ")" : "")));
      pill.appendChild(T.setIcon(btn("", "icon-btn chat-attach-x", function () { C.card = null; paintAttach(); }, "Remove the card"), "close"));
      box.appendChild(pill);
    }
    var sh = C.picking ? shareable() : null;
    if (sh && sh.items.length) {
      var sel = el("select", "chat-card-pick");
      sel.setAttribute("aria-label", "Card to attach");
      sel.appendChild(el("option", "", "Choose a card of “" + String(sh.tab.name || sh.tab.id) + "”…")).value = "";
      sh.items.forEach(function (it) { sel.appendChild(el("option", "", itemTitle(it))).value = it.uid; });
      sel.addEventListener("change", function () {
        var it = sh.items.filter(function (x) { return x.uid === sel.value; })[0];
        if (it) attach(sh, it);
      });
      sel.addEventListener("keydown", function (e) { if (e.key === "Escape") { C.picking = false; paintAttach(); } e.stopPropagation(); });
      box.appendChild(sel);
    } else C.picking = false;
    box.classList.toggle("hidden", !C.card && !C.picking);
  }
  /**
   * The card an ["lt-card", dashboard, card, ticker?] tag opens, or null. It must be confirmed by the server (ev.cards,
   * resolved against the shipped layout) and found again in this page's own layout, with a plain ticker.
   */
  function resolveCard(tag, ev) {
    if (!Array.isArray(tag) || (tag.length !== 3 && tag.length !== 4) || tag[0] !== "lt-card") return null;
    var dash = tag[1], cid = tag[2], ticker = tag.length === 4 && tag[3] != null ? tag[3] : "";
    if (typeof dash !== "string" || typeof cid !== "string" || !dash || !cid || typeof ticker !== "string") return null;
    if (ticker && !TICKER_RE.test(ticker)) return null;
    var srv = (ev && Array.isArray(ev.cards) ? ev.cards : []).filter(function (c) {
      return c && c.valid === true && c.dashboard_id === dash && c.card_id === cid && (c.ticker || "") === ticker;
    })[0];
    if (!srv) return null;
    var d = generatedDash(dash);
    if (!d) return null;
    var hit = null;
    (d.tabs || []).some(function (t) {
      var it = t && (t.items || []).filter(function (x) { return x && x.uid === cid; })[0];
      if (it) hit = { tab: t, item: it };
      return !!it;
    });
    if (!hit) return null;
    return {
      dashboard_id: dash, dashboard_name: String(d.name || dash), tab_id: String(hit.tab.id || ""), card_id: cid,
      title: itemTitle(hit.item, srv.title), ticker: ticker, symbol_group: typeof srv.symbol_group === "string" ? srv.symbol_group : ""
    };
  }
  /** Open a resolved card's dashboard tab; a ticker goes to its Symbol group. Never edits the layout. */
  function openCard(card) {
    if (!card || typeof T.openDashboard !== "function" || !T.openDashboard(card.dashboard_id, card.tab_id)) return false;
    var cur = T.S && T.S.cur;
    if (card.ticker && TICKER_RE.test(card.ticker) && cur && cur.id === card.dashboard_id && Array.isArray(cur.groups)) {
      var g = (card.symbol_group && cur.groups.filter(function (x) { return x && x.name === card.symbol_group; })[0])
        || cur.groups.filter(function (x) { return x && x.paramName === "symbol"; })[0];
      if (g && g.value !== card.ticker.toUpperCase() && typeof T.setGroup === "function") T.setGroup(g, card.ticker);
    }
    return true;
  }
  function cardNode(tag, ev) {
    var card = resolveCard(tag, ev);
    if (!card) {
      var plain = [tag[1], tag[2], tag[3]].filter(function (x) { return typeof x === "string" && x; })
        .map(function (x) { return x.replace(/[\u0000-\u001f\u007f]/g, "").slice(0, 48); }).join(" / ");
      return el("div", "chat-card muted small", ("Card: " + plain).slice(0, 160));
    }
    var b = btn("Open: " + card.dashboard_name + " › " + card.title + (card.ticker ? " ($" + card.ticker + ")" : ""), "chat-card-btn",
      function () { openCard(card); }, card.ticker ? "Open this card for " + card.ticker : "Open this card");
    b.dataset.dash = card.dashboard_id; b.dataset.tab = card.tab_id;
    return b;
  }

  function renderThreads(b) {
    dmsBar(b);
    var v = el("div", "chat-view chat-dms");
    var f = el("form", "chat-form chat-start");
    var pi = stopKeys(input("text", "npub1… or 64-hex public key"));
    f.appendChild(pi);
    var go = btn("Open", "btn");
    go.type = "submit";
    f.appendChild(go);
    f.addEventListener("submit", function (e) {
      e.preventDefault();
      var hex = peerHex(pi.value);
      if (!hex) { say("Not a valid npub or 64-character hex key.", true); return; }
      openThread(hex);
    });
    v.appendChild(f);
    noteLine(v);
    var list = el("div", "chat-threads");
    if (!C.dms.length) list.appendChild(el("div", "chat-empty muted", "No direct messages yet."));
    C.dms.forEach(function (t) {
      if (!t || !/^[0-9a-f]{64}$/.test(String(t.peer || ""))) return;
      if (t.name) C.profiles[t.peer] = C.profiles[t.peer] || { name: t.name };
      var row = btn("", "chat-thread", function () { openThread(t.peer); });
      var nick = C.contacts[t.peer] ? C.contacts[t.peer].nickname : (typeof t.nickname === "string" ? t.nickname : "");
      authorNodes(row, t.peer, nick ? String(nick).slice(0, 64) : t.name ? String(t.name).slice(0, 64) : String(t.npub || shortKey(t.peer)).slice(0, 20) + "…", "chat-thread-name");
      row.appendChild(el("span", "muted small", when(t.last_ts)));
      if (+t.unread) row.appendChild(el("span", "chat-badge", String(+t.unread)));
      list.appendChild(row);
    });
    var badDmRows = C.order.map(function (id) { return C.events[id]; }).filter(function (ev) {
      return ev && ev.scope === "dm" && !ev.peer && isDecryptFailed(ev);
    }).length;
    var badDm = Math.max(badDmRows, +C.dmDecryptFailed || 0);   // failures are counted by the server, not stored
    if (badDm > 0) list.appendChild(el("div", "chat-empty muted small", "Unable to decrypt " + badDm + " incoming message" + (badDm === 1 ? "" : "s") + "."));
    v.appendChild(list);
    b.appendChild(v);
    loadThreads();
  }

  // ---------------------------------------------------------------- message requests (no badge, no notification)
  function renderRequests(b) {
    var bar = el("div", "chat-thread-bar chat-requests-bar");
    bar.appendChild(T.setIcon(btn("Chats", "icon-btn chat-back", showList, "Back to the chat list"), "back"));
    bar.appendChild(el("span", "chat-thread-name", "Message requests"));
    b.appendChild(bar);
    var v = el("div", "chat-view chat-requests");
    v.appendChild(el("p", "muted small chat-req-note", REQ_NOTE));
    noteLine(v);
    refs.reqList = el("div", "chat-req-list");
    refs.reqList.setAttribute("role", "list");
    v.appendChild(refs.reqList);
    b.appendChild(v);
    paintRequests();
    loadThreads();
  }
  function paintRequests() {
    var list = refs.reqList;
    if (!list) return;
    while (list.firstChild) list.removeChild(list.firstChild);
    var rq = Array.isArray(C.requests) ? C.requests : [];
    if (!rq.length) { list.appendChild(el("div", "chat-empty muted", "No message requests.")); return; }
    rq.forEach(function (q) {
      if (!q || !HEX64.test(String(q.peer || ""))) return;
      if (q.name) C.profiles[q.peer] = C.profiles[q.peer] || { name: q.name };
      var row = el("div", "chat-request");
      row.setAttribute("role", "listitem");
      row.dataset.peer = q.peer;
      var top = el("div", "chat-row-top");
      var name = btn("", "chat-row-name", function () { openRequest(q.peer); }, "Read this request (nothing is sent back)");
      authorNodes(name, q.peer, nameOf(q.peer), "chat-row-label");
      top.appendChild(name);
      top.appendChild(el("span", "chat-row-time muted small", when(q.last_ts) + (+q.count > 1 ? " · " + (+q.count) + " messages" : "")));
      row.appendChild(top);
      row.appendChild(el("div", "chat-row-preview muted small", String(q.preview || "").slice(0, 120)));
      row.appendChild(requestActs(q.peer));
      list.appendChild(row);
    });
  }
  function requestActs(peer) {
    var acts = el("div", "chat-contact-btns chat-req-acts");
    acts.appendChild(btn("Accept", "btn primary chat-req-accept", function () { requestAction(peer, "accept"); }, "Add as a contact and move the conversation to your inbox"));
    acts.appendChild(btn("Ignore", "btn chat-req-ignore", function () { requestAction(peer, "ignore"); }, "Forget this request; a newer message starts a new one"));
    acts.appendChild(btn("Block", "btn danger chat-req-block", function () { requestAction(peer, "block"); }, "Mute this sender on this computer and forget the request"));
    return acts;
  }
  function requestBanner(b, peer) {
    var ban = el("div", "chat-req-banner");
    ban.appendChild(el("div", "small", "Message request · not in your contacts. Accept to reply; links and cards stay inactive until then."));
    ban.appendChild(requestActs(peer));
    b.appendChild(ban);
  }
  function requestAction(peer, action) {
    if (action === "block" && !window.confirm("Block this sender? Their messages are dropped on this computer (you can unmute them in Settings).")) return Promise.resolve(null);
    return api("POST", "/api/chat/requests", { action: action, peer: peer }).then(function (j) {
      if (j && Array.isArray(j.threads)) C.dms = j.threads;
      if (j && Array.isArray(j.requests)) C.requests = j.requests;
      if (j) setContacts(j.contacts);
      if (C.status) C.status.requests = C.requests.length;
      C.order = C.order.filter(function (id) { var x = C.events[id], drop = x && x.scope === "dmreq" && x.peer === peer; if (drop) delete C.events[id]; return !drop; });
      C.reqView = false;
      delete C.histCursor["dmreq:" + peer];
      if (action === "accept") { delete C.histCursor["dm:" + peer]; openThread(peer); say("Accepted: " + nameOf(peer) + " is now a contact."); }
      else { if (C.requests.length) openRequests(); else showList(); say(action === "block" ? "Blocked." : "Ignored."); }
      refreshStatus();
      return j;
    }).catch(function (err) { say(errText(err, "Could not update this request."), true); return null; });
  }
  function openRequests() {
    clearSearchState();
    C.tab = "requests"; C.roomId = ""; C.peer = ""; C.reqView = false; C.replyTo = ""; C.editing = ""; C.note = "";
    render();
    return true;
  }
  function openRequest(peer) {
    if (!HEX64.test(String(peer || "")) || !dmsOpen()) return false;
    clearSearchState();
    C.tab = "dms"; C.roomId = ""; C.peer = peer; C.reqView = true; C.replyTo = ""; C.editing = ""; C.note = "";
    render();
    loadHistory("dmreq", peer);
    return true;
  }
  function strangersSection(v) {
    var m = el("div", "chat-form chat-strangers-form");
    m.appendChild(el("div", "chat-label", "Messages from people not in your contacts"));
    var sel = el("select", "chat-strangers");
    sel.setAttribute("aria-label", "Messages from people not in your contacts");
    STRANGER_OPTS.forEach(function (o) { var op = el("option", "", o[1]); op.value = o[0]; sel.appendChild(op); });
    sel.value = (C.status && /^(requests|drop|allow)$/.test(String(C.status.dm_strangers))) ? C.status.dm_strangers : "requests";
    stopKeys(sel);
    sel.addEventListener("change", function () {
      sel.disabled = true;
      api("POST", "/api/chat/settings", { dm_strangers: sel.value }).then(function (s) { say("Saved."); applyState(s); })
        .catch(function (err) { say(errText(err, "Could not save this setting."), true); render(true); });
    });
    m.appendChild(sel);
    m.appendChild(el("div", "muted small", "Contacts, people you have written to and hellos from your current card always reach your inbox. Everything stays on this computer: senders cannot tell which you chose."));
    v.appendChild(m);
  }

  function renderSettings(b) {
    var v = el("div", "chat-view chat-settings");
    manageChats(section(v, "chats", "Chats", true));
    strangersSection(section(v, "strangers", "Message requests", false));
    var add = section(v, "add", "Add a room", false);
    add.appendChild(el("p", "muted small chat-room-note", ROOM_NOTE));
    addRoomForms(add);
    mutedSection(section(v, "muted", "Muted", false));
    var prof = section(v, "key", "Your key", false);
    var conn = section(v, "relays", "Relays and spam filter", false);
    var id = identity() || {};
    var kf = el("div", "chat-form chat-key-form");
    kf.appendChild(el("div", "chat-label", "Your public key"));
    var npub = el("div", "chat-npub small", String(id.npub || ""));
    kf.appendChild(npub);
    kf.appendChild(btn("Copy", "btn chat-npub-copy", function () {
      copyText(npub.textContent).then(function (okc) { say(okc ? "Public key copied." : "Select the key and copy it."); });
    }, "Copy your npub (public: safe to share)"));
    kf.appendChild(el("div", "muted small", "Your name is shown at the top of the chat; click it to change it."));
    prof.appendChild(kf);
    // other devices of this key
    var sf = el("div", "chat-form chat-sync-form");
    sf.appendChild(el("div", "chat-label", "Other devices"));
    var sl = el("label", "chat-check chat-sync");
    var scb = document.createElement("input"); scb.type = "checkbox"; scb.checked = id.sync_devices !== false;
    sl.appendChild(scb);
    sl.appendChild(document.createTextNode(" Keep my other devices in step (contacts, mutes, rooms, request setting, card)"));
    sf.appendChild(sl);
    sf.appendChild(el("div", "muted small", "Sent end-to-end encrypted to your own key, like a copy of a message to yourself; only devices holding this key can read it."));
    scb.addEventListener("change", function () {
      scb.disabled = true;
      api("POST", "/api/chat/settings", { sync_devices: scb.checked }).then(function (s2) {
        say("Saved.");
        applyState(s2);
        var cur = identity();
        scb.checked = !cur || cur.sync_devices !== false;
        scb.disabled = false;
      }).catch(function (err) { say(errText(err, "Could not save this setting."), true); render(true); });
    });
    prof.appendChild(sf);
    // export
    var ex = el("div", "chat-form");
    ex.appendChild(el("div", "chat-label", "Back up your key (encrypted)"));
    var ep = input("password", "Passphrase, at least 8 characters");
    ex.appendChild(ep);
    var out = el("textarea", "chat-export hidden");
    out.readOnly = true; out.rows = 3;
    ex.appendChild(btn("Export ncryptsec", "btn", function () {
      if (ep.value.length < 8) { say("Choose a passphrase of at least 8 characters.", true); return; }
      api("POST", "/api/chat/identity", { action: "export", passphrase: ep.value })
        .then(function (j) { ep.value = ""; out.value = String((j && j.ncryptsec) || ""); out.classList.remove("hidden"); say("Store this backup somewhere safe."); })
        .catch(function (err) { say(errText(err, "Could not export the key."), true); });
    }));
    ex.appendChild(out);
    prof.appendChild(ex);
    // relays and filters
    var st = C.status || {};
    var rf = el("div", "chat-form");
    rf.appendChild(el("div", "chat-label", "Relays (one wss:// URL per line)"));
    var rel = el("textarea", "chat-relay-list"); rel.rows = 4;
    rel.value = (Array.isArray(st.relay_urls) ? st.relay_urls : []).map(String).join("\n");   // saved, not live
    rf.appendChild(rel);
    rf.appendChild(el("div", "chat-label", "Direct-message inbox relays"));
    var dmr = el("textarea", "chat-relay-list"); dmr.rows = 2;
    dmr.value = (st.dm_relays || []).map(String).join("\n");
    rf.appendChild(dmr);
    var powl = el("label", "chat-check");
    powl.appendChild(document.createTextNode("Minimum proof-of-work (bits) "));
    var pow = input("number", "0", "chat-pow"); pow.min = "0"; pow.max = "32"; pow.value = String(+st.pow_min || 0);
    powl.appendChild(pow);
    rf.appendChild(powl);
    [rel, dmr, pow].forEach(stopKeys);
    rf.appendChild(btn("Save settings", "btn primary chat-settings-save", function () {
      var lines = function (t) { return t.value.split(/\s+/).map(function (x) { return x.trim(); }).filter(Boolean); };
      api("POST", "/api/chat/settings", { relays: lines(rel), dm_relays: lines(dmr), pow_min: Math.max(0, Math.round(+pow.value || 0)) })
        .then(function (s) { say("Settings saved."); applyState(s); })
        .catch(function (err) { say(errText(err, "Could not save the settings."), true); });
    }));
    conn.appendChild(rf);
    var off = el("div", "chat-form chat-disable-form");
    off.appendChild(btn("Disable Chat", "btn danger chat-disable", function () {
      api("POST", "/api/chat/enable", { enabled: false })
        .then(function (s) { applyState(s); })
        .catch(function (err) { say(errText(err, "Could not turn the chat off."), true); });
    }, "Disconnect from every relay and stop checking for messages"));
    v.appendChild(off);
    noteLine(v);
    b.appendChild(v);
  }

  // ---------------------------------------------------------------- messages
  function rejectionBadges(rec) {
    var wrap = el("div", "chat-rejects");
    var det = rec.details || {}, urls = Object.keys(det);
    var okN = urls.filter(function (u) { return det[u] && det[u].status === "ok"; }).length;
    var rej = urls.filter(function (u) { return det[u] && det[u].status === "rejected"; });
    var total = okN === 0;
    rej.forEach(function (u) {
      var msg = String((det[u] && det[u].message) || "rejected").slice(0, 120);
      var pre = /^([a-z-]+):/.exec(msg);
      var b = el("span", "chat-reject " + (total ? "err" : "warn"), host(u) + " · " + msg);
      b.title = (pre ? "Relay refused (" + pre[1] + ")" : "Relay refused") + " at " + u;
      wrap.appendChild(b);
    });
    if (total) {
      wrap.appendChild(el("span", "chat-reject err", "Not published"));
      wrap.appendChild(btn("Retry", "btn chat-retry", function () { retry(rec); }));
    }
    return wrap;
  }

  function messageRow(ev) {
    var me = identity() && identity().pubkey, mine = ev.pubkey === me;
    var row = el("div", "chat-msg" + (mine ? " mine" : "") + (mentionsMe(ev) ? " mentioned" : ""));
    row.dataset.id = String(ev.id);
    var head = el("div", "chat-msg-head");
    if (mine) {
      var who = btn("You", "chat-author chat-author-me", function () { editName(); },
        (myOwnName() ? "Others see \u201c" + myOwnName() + "\u201d" : "Others see " + shortKey(me)) + " · click to change your name");
      head.appendChild(who);
    } else authorNodes(head, ev.pubkey, nameOf(ev.pubkey), "chat-author");
    head.appendChild(el("span", "chat-time", when(ev.created_at)));
    if (+ev.edited_at && !ev.deleted) { var ed = el("span", "chat-edited muted small", "edited"); ed.title = EDIT_NOTE; head.appendChild(ed); }
    row.appendChild(head);
    if (ev.reply_to) {
      var parent = C.events[ev.reply_to];
      row.appendChild(el("div", "chat-replyref muted small", "↪ " + (parent ? nameOf(parent.pubkey) + ": " + String(parent.content || "").slice(0, 80) : "reply")));
    }
    if (ev.deleted) { row.appendChild(el("div", "chat-text muted chat-gone", ev.scope === "room" ? "Message deleted" : "Message unsent")); return row; }
    if (isDecryptFailed(ev)) { row.appendChild(el("div", "chat-text muted chat-gone", "Unable to decrypt message")); return row; }
    var body = el("div", "chat-text");
    if (ev.scope === "dmreq") {                         // a request: plain text only (no link, ticker or card)
      body.appendChild(document.createTextNode(String(ev.content || "")));
      row.appendChild(body);
      return row;
    }
    body.appendChild(formatMessageNodes(ev.content));
    row.appendChild(body);
    (Array.isArray(ev.tags) ? ev.tags : []).filter(function (t) { return Array.isArray(t) && t[0] === "lt-card"; })
      .slice(0, MAX_CARDS).forEach(function (t) { row.appendChild(cardNode(t, ev)); });
    if (C.publish[ev.id]) row.appendChild(rejectionBadges(C.publish[ev.id]));
    var acts = el("div", "chat-actions");
    acts.appendChild(btn("Reply", "chat-act", function () { C.replyTo = ev.id; C.editing = ""; updateCompose(); if (refs.input) refs.input.focus(); }));
    if (ev.scope === "dm" && mine && ev.content !== HELLO_TEXT) {
      acts.appendChild(btn("Edit", "chat-act chat-act-edit", function () { startEdit(ev); }, "Change this message. " + EDIT_NOTE));
      acts.appendChild(btn("Unsend", "chat-act chat-act-unsend", function () { unsend(ev); }, "Take this message back. " + EDIT_NOTE));
    }
    if (ev.scope === "room") {
      if (mine) acts.appendChild(btn("Delete", "chat-act", function () { del(ev); }, "Ask relays to delete it (they may keep it)"));
      else {
        acts.appendChild(btn("Hide", "chat-act", function () { mute(ev, "hide"); }, "Hide this message"));
        acts.appendChild(btn("Mute user", "chat-act", function () { mute(ev, "mute"); }, "Hide everything from this user"));
      }
    }
    if (!mine && /^[0-9a-f]{64}$/.test(String(ev.pubkey || ""))) {
      if (ev.scope === "room" && dmsOpen()) acts.appendChild(btn("DM", "chat-act chat-act-dm", function () { openThread(ev.pubkey); }, "Direct message this user"));
      acts.appendChild(btn("Contact", "chat-act chat-act-contact", function () { openContactForm(ev.pubkey); },
        C.contacts[ev.pubkey] ? "Edit this saved contact" : "Save this key as a contact with your own nickname"));
    }
    row.appendChild(acts);
    return row;
  }

  function renderList() {
    var list = refs.list;
    if (!list) return;
    var atBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 40;
    while (list.firstChild) list.removeChild(list.firstChild);
    if (C.searchResults !== null) {
      var n = C.searchResults.length, ban = el("div", "chat-search-banner");
      ban.appendChild(el("span", "", n + " local match" + (n === 1 ? "" : "es") + " for “" + C.searchQuery.slice(0, 60) + "”"));
      ban.appendChild(btn("Clear", "btn chat-search-clear", function () { clearSearch(); }, "Back to the live feed"));
      list.appendChild(ban);
      if (!n) list.appendChild(el("div", "chat-empty muted", "No local matches."));
      C.searchResults.forEach(function (ev) { list.appendChild(messageRow(ev)); });
      return;
    }
    var evs = shown();
    if (!evs.length) list.appendChild(el("div", "chat-empty muted", C.tab === "dms" ? (C.reqView ? "Loading the request…" : "No messages in this thread yet.") : "No messages yet. Say hello."));
    evs.forEach(function (ev) { list.appendChild(messageRow(ev)); });
    if (atBottom || !list.dataset.seen) { list.scrollTop = list.scrollHeight; list.dataset.seen = "1"; }
  }

  function renderMessages(events, profiles) {
    ingest(events, profiles);
    render();
  }

  // ---------------------------------------------------------------- actions
  function send(text) {
    var content = text != null ? String(text) : (refs.input ? refs.input.value : "");
    if (!content.trim() || !composeEnabled() || !viewCanPost()) return Promise.resolve(null);
    var v = viewScope();
    var body = { scope: v.scope, content: content };
    if (v.scope === "dm") body.peer = v.peer;
    else body.room_id = v.room_id;
    var editing = v.scope === "dm" && C.editing && C.events[C.editing] ? C.editing : "";
    if (editing) {
      body.edit = editing;
      if (refs.send) refs.send.disabled = true;
      return api("POST", "/api/chat/send", body).then(function (j) {
        var tgt = C.events[editing];
        if (tgt) { tgt.content = content; tgt.edited_at = Math.floor(Date.now() / 1000); }
        C.editing = ""; C.draft = "";
        if (refs.input && text == null) refs.input.value = "";
        say("Edited. " + EDIT_NOTE);
        render();
        return j;
      }).catch(function (err) { say(errText(err, "Could not edit the message."), true); updateCompose(); return null; });
    }
    if (C.replyTo) body.reply_to = C.replyTo;
    var card = C.card;
    if (card) body.card = card.ticker ? { dashboard_id: card.dashboard_id, card_id: card.card_id, ticker: card.ticker } : { dashboard_id: card.dashboard_id, card_id: card.card_id };
    var picked = pickedMentions(content);
    if (picked.length) body.mentions = picked;
    if (refs.send) refs.send.disabled = true;
    hideMentionMenu();
    return api("POST", "/api/chat/send", body).then(function (j) {
      C.draft = ""; C.replyTo = ""; C.mentions = {};
      if (C.card === card) C.card = null;
      if (refs.input && text == null) refs.input.value = "";
      notePublish(j, body);
      say("");
      render();
      return j;
    }).catch(function (err) {
      say(errText(err, err && err.errorKind === "all_relays_down" ? "Disconnected from all relays; not sent." : "Could not send the message."), true);
      updateCompose();
      return null;
    });
  }
  function notePublish(j, body) {
    var det = (j && j.relay_details) || {};
    var urls = Object.keys(det);
    if (j && j.id && urls.some(function (u) { return det[u] && det[u].status === "rejected"; })) C.publish[j.id] = { id: j.id, details: det, body: body };
    else if (j && j.id) delete C.publish[j.id];
  }
  function retry(rec) {
    if (!composeEnabled()) return;
    api("POST", "/api/chat/send", rec.body).then(function (j) {
      delete C.publish[rec.id];
      notePublish(j, rec.body);
      say("");
      render();
    }).catch(function (err) { say(errText(err, "Could not send the message."), true); });
  }
  function startEdit(ev) {
    if (!ev || ev.scope !== "dm" || ev.deleted) return;
    C.editing = ev.id; C.replyTo = ""; C.draft = String(ev.content || "");
    if (refs.input) { refs.input.value = C.draft; refs.input.focus(); }
    updateCompose();
  }
  function unsend(ev) {
    if (!window.confirm("Unsend this message? " + EDIT_NOTE)) return Promise.resolve(null);
    return api("POST", "/api/chat/delete", { id: ev.id }).then(function (j) {
      ev.deleted = true; ev.content = ""; ev.tags = [];
      if (C.editing === ev.id) { C.editing = ""; C.draft = ""; if (refs.input) refs.input.value = ""; }
      say("Unsent. " + EDIT_NOTE);
      render();
      return j;
    }).catch(function (err) { say(errText(err, "Could not unsend the message."), true); return null; });
  }
  function del(ev) {
    if (!window.confirm("Ask relays to delete this message? Copies may remain on relays and other clients.")) return;
    var body = { id: ev.id };
    if (ev.scope === "room" && HEX64.test(String(ev.peer || ""))) body.room_id = ev.peer;
    api("POST", "/api/chat/delete", body).then(function () {
      ev.deleted = true; ev.content = ""; ev.tags = [];
      render();
    }).catch(function (err) { say(errText(err, "Could not delete the message."), true); });
  }
  function mute(ev, action) {
    var body = action === "hide" ? { action: "hide", event_id: ev.id } : { action: "mute", pubkey: ev.pubkey };
    api("POST", "/api/chat/mute", body).then(function () {
      C.order = C.order.filter(function (id) {
        var x = C.events[id];
        var drop = x && (action === "hide" ? id === ev.id : x.pubkey === ev.pubkey);
        if (drop) delete C.events[id];
        return !drop;
      });
      render();
    }).catch(function (err) { say(errText(err, "Could not update the mute list."), true); });
  }
  /** Mark the chat on screen read; the answer carries every chat's counts, so all badges follow. */
  function markRead() {
    if (!enabled() || !C.open) return;
    var v = viewScope(), body = null;
    if (v.scope === "room") { var r = roomOf(v.room_id); if (r && r.open) body = { scope: "room", room_id: v.room_id }; }
    else if (v.scope === "dm" && dmsOpen()) body = { scope: "dm", peer: v.peer };
    if (!body) return;
    api("POST", "/api/chat/read", body).then(function (j) {
      if (!j || !C.status) return;
      if (j.unread && typeof j.unread === "object") C.status.unread = j.unread;
      if (isFinite(+j.unread_mentions)) C.status.unread_mentions = Math.max(0, +j.unread_mentions);
      if (Array.isArray(j.rooms)) C.status.rooms = j.rooms;
      render();
    }).catch(function () { /* the read marker route is optional */ });
  }
  /** Fetch an open chat's stored history in pages (never for a closed chat), resuming where the last fetch ended. */
  function loadHistory(scope, id) {
    var key = scope + ":" + id, pages = 0;
    function still() {
      if (!enabled()) return false;
      if (scope === "dmreq") return dmsOpen() && C.reqView && C.peer === id;
      return scope === "room" ? !!(roomOf(id) && roomOf(id).open) : dmsOpen();
    }
    function step() {
      if (!still()) return Promise.resolve(null);
      var cur = C.histCursor[key] || 0;
      var url = "/api/chat/feed?" + (scope === "room" ? "scope=room&room_id=" + id : "scope=" + scope + "&peer=" + id) + "&cursor=" + cur + "&wait=0&limit=" + PAGE;
      return api("GET", url).then(function (j) {
        if (!j || typeof j !== "object" || !still()) return null;
        var evs = Array.isArray(j.events) ? j.events : [];
        ingest(evs, j.profiles);
        if (+j.cursor > cur) C.histCursor[key] = +j.cursor;
        if (viewKey() === (scope === "room" ? "room:" + id + ":" : "dms::" + id)) render();
        if (evs.length >= PAGE && +j.cursor > cur && ++pages < MAX_PAGES) return step();
        return null;
      }).catch(function () { return null; /* the chat fills from the live feed */ });
    }
    return step();
  }
  function showList() {
    clearSearchState();
    C.tab = "list"; C.roomId = ""; C.peer = ""; C.replyTo = ""; C.editing = ""; C.reqView = false; C.note = ""; C.contactDraft = null;
    render();
  }
  function enterRoom(id, openIfClosed) {
    var r = roomOf(id);
    if (!r) return false;
    if (!r.open) {
      if (!openIfClosed) { showList(); say("This chat is closed. Open it first.", true); return false; }
      setRoomOpen(id, true).then(function (j) { if (j && roomOf(id) && roomOf(id).open) enterRoom(id); });
      return true;
    }
    clearSearchState();
    if (C.roomId !== id) C.replyTo = "";
    C.tab = "room"; C.roomId = id; C.peer = ""; C.reqView = false; C.editing = ""; C.note = ""; C.contactDraft = null;
    render();
    loadHistory("room", id);
    markRead();
    return true;
  }
  function openDms(openIfClosed) {
    if (!dmsOpen()) {
      if (!openIfClosed) { showList(); say("Direct messages are closed. Open them first.", true); return false; }
      setDmsOpen(true).then(function (s) { if (s && dmsOpen()) openDms(); });
      return true;
    }
    clearSearchState();
    C.tab = "list"; C.roomId = ""; C.peer = ""; C.reqView = false; C.editing = ""; C.note = ""; C.contactDraft = null;
    render();
    return true;
  }
  function setTab(t) {
    if (t === "room") return enterRoom(C.roomId || (rooms().filter(function (r) { return r.open; })[0] || {}).id);
    if (t === "dms") return openDms();
    if (t === "requests") return openRequests();
    if (t !== "contacts" && t !== "settings") t = "list";
    if (t !== C.tab) clearSearchState();
    if (t !== "contacts") hideCard();
    C.tab = t; C.roomId = ""; C.peer = ""; C.reqView = false; C.editing = "";
    if (t !== "contacts") C.contactDraft = null;
    C.note = "";
    render();
    return true;
  }
  function openThread(hex) {
    if (!dmsOpen()) { showList(); say("Direct messages are closed. Open them first.", true); return false; }
    clearSearchState();
    if (C.peer !== hex) { C.replyTo = ""; C.editing = ""; }
    C.tab = "dms"; C.roomId = ""; C.peer = hex; C.reqView = false; C.note = ""; C.contactDraft = null;
    render();
    loadHistory("dm", hex);
    markRead();
    return true;
  }
  function setRoomOpen(id, on) {
    return api("POST", "/api/chat/rooms", { action: on ? "open" : "close", room_id: id }).then(function (j) {
      applyRooms(j);
      if (!on && C.tab === "room" && C.roomId === id) showList();
      else render();
      say(on ? "Opened." : "Closed: nothing is received for this chat unless its notifications are on.");
      return j;
    }).catch(function (err) { say(errText(err, "Could not change this chat."), true); C.rowsSig = ""; render(); return null; });
  }
  function setDmsOpen(on) {
    return api("POST", "/api/chat/settings", { dms_open: !!on }).then(function (s) {
      applyState(s);
      if (!on && C.tab === "dms") showList();
      say(on ? "Direct messages opened." : "Direct messages closed.");
      return s;
    }).catch(function (err) { say(errText(err, "Could not change direct messages."), true); C.rowsSig = ""; render(); return null; });
  }
  function leaveRoom(r, purge) {
    if (!removable(r)) return Promise.resolve(null);
    var label = roomLabel(r);
    var ask = purge ? "Leave " + label + " and delete its history on this computer?" : "Leave " + label + "? Its history stays on this computer.";
    if (!window.confirm(ask)) return Promise.resolve(null);
    return api("POST", "/api/chat/rooms", { action: purge ? "leave_delete" : "leave", room_id: r.id }).then(function (j) {
      applyRooms(j);
      delete C.histCursor["room:" + r.id];
      if (purge) dropRoomEvents(r.id);
      if (C.tab === "settings") { C.rowsSig = ""; render(); } else showList();
      say((purge ? "Left and deleted " : "Left ") + label + ".");
      return j;
    }).catch(function (err) { say(errText(err, "Could not leave the room."), true); return null; });
  }
  function loadThreads() {
    if (!enabled() || !dmsOpen()) return Promise.resolve(null);
    return api("GET", "/api/chat/dms").then(function (j) {
      var th = j && Array.isArray(j.threads) ? j.threads : [];
      var rq = j && Array.isArray(j.requests) ? j.requests : [];
      var failed = j && isFinite(+j.decrypt_failed) ? Math.max(0, +j.decrypt_failed) : C.dmDecryptFailed;
      var same = JSON.stringify(th) === JSON.stringify(C.dms) && JSON.stringify(rq) === JSON.stringify(C.requests) && failed === C.dmDecryptFailed;
      C.dms = th;
      C.requests = rq;
      C.dmDecryptFailed = failed;
      if (C.status) C.status.requests = rq.length;
      if (!same) {
        if (C.mode === "main:dms:") render(true);
        else if (C.tab === "requests") paintRequests();
        else if (refs.chats) { C.rowsSig = ""; renderChatRows(); }
      }
      return j;
    }).catch(function () { return null; /* keep the last list */ });
  }

  // ---------------------------------------------------------------- status and long poll
  function applyState(st) {
    C.stateGen++;
    var was = enabled();
    C.status = st && typeof st === "object" ? st : { enabled: false, identity: null, relays: [] };
    C.dmDecryptFailed = Math.max(0, +C.status.dm_decrypt_failed || 0);
    if (!enabled()) {
      stopPoll();
      C.contacts = {}; C.contactsLoaded = false; C.mentions = {}; C.contactDraft = null; clearSearchState();
      if (was) { C.events = {}; C.order = []; C.publish = {}; C.cursor = 0; C.histCursor = {}; C.tab = "list"; C.roomId = ""; C.peer = ""; }
    } else {
      if (!was) { C.tab = "list"; C.roomId = ""; C.peer = ""; clearSearchState(); }      // after Enable: the chat list
      if (!C.cursor && +C.status.cursor) C.cursor = Math.max(0, +C.status.cursor);   // history comes per open chat
      if (C.tab === "room" && !(viewRoom() && viewRoom().open)) { C.tab = "list"; C.roomId = ""; clearSearchState(); }
      if (C.tab === "dms" && !dmsOpen()) { C.tab = "list"; C.peer = ""; clearSearchState(); }
    }
    render();
    if (enabled()) {
      startPoll();
      if (!C.contactsLoaded) { C.contactsLoaded = true; loadContacts(); }
    }
  }
  function refreshStatus() {
    var g = C.stateGen;
    return api("GET", "/api/chat/status").then(function (st) {
      if (g === C.stateGen) applyState(st);
      return st;
    }).catch(function () { if (!C.status) applyState(null); return null; });
  }
  function startPoll() {
    if (C.polling || !enabled()) return;
    C.polling = true;
    var gen = ++C.gen, ctl = new AbortController();
    C.ctl = ctl;
    (async function () {
      var backoff = 1000;
      while (gen === C.gen && enabled()) {
        var t0 = Date.now();
        try {
          // new rows only (the server keeps nothing for a closed chat without notifications); counts come from status
          var j = await api("GET", "/api/chat/feed?cursor=" + C.cursor + "&wait=25&scope=all",
            undefined, { signal: ctl.signal, timeout: 40000 });
          if (gen !== C.gen) break;
          if (j && typeof j === "object") {
            var got = Array.isArray(j.events) ? j.events.length : 0;
            ingest(j.events, j.profiles);
            if (+j.cursor > C.cursor) C.cursor = +j.cursor;
            if (Array.isArray(j.relays) && C.status) C.status.relays = j.relays;
            render();
            if (got) {
              if (C.open && viewScope().scope !== "all") markRead();
              else refreshStatus();
              if (C.open && (C.tab === "list" || C.tab === "requests")) loadThreads();
            }
          }
          backoff = 1000;
          if (!C.open) await sleep(15000, ctl.signal);                 // light poll while closed (unread badge)
          else if (Date.now() - t0 < 750) await sleep(750, ctl.signal);
        } catch (e) {
          if (gen !== C.gen || (e && e.name === "AbortError")) break;
          if (e && e.status === 409) { stopPoll(); refreshStatus(); break; }
          await sleep(backoff, ctl.signal);
          backoff = Math.min(backoff * 2, 30000);
        }
      }
      if (gen === C.gen) C.polling = false;
    })();
  }
  function stopPoll() {
    C.gen++;
    C.polling = false;
    if (C.ctl) { try { C.ctl.abort(); } catch (e) { /* already aborted */ } }
    C.ctl = null;
  }
  function restartPoll() { stopPoll(); startPoll(); }

  // ---------------------------------------------------------------- window layout: dock (right) or float
  var L = loadLayout();
  function num(v, d) { if (v == null || v === "") return d; v = +v; return isFinite(v) ? v : d; }
  function loadLayout() {
    var j = null;
    try { j = JSON.parse(lsGet(LAYOUT_KEY) || "null"); } catch (e) { j = null; }
    j = j && typeof j === "object" ? j : {};
    return { mode: j.mode === "float" ? "float" : "dock", dockW: num(j.dockW, DOCK_W), x: num(j.x, NaN), y: num(j.y, NaN), w: num(j.w, 440), h: num(j.h, 600) };
  }
  function saveLayout() {
    function r(v) { return isFinite(v) ? Math.round(v) : null; }   // a window never moved keeps its default place
    lsSet(LAYOUT_KEY, JSON.stringify({ mode: L.mode, dockW: r(L.dockW), x: r(L.x), y: r(L.y), w: r(L.w), h: r(L.h) }));
  }
  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
  function floating() { return L.mode === "float" && window.innerWidth >= SMALL_W; }
  /** The floating rect as shown: the saved one fitted into the window. A smaller window never changes the saved
      layout, so the chat comes back to its place when the window grows again. */
  function fit() {
    var vw = window.innerWidth, vh = window.innerHeight;
    var w = clamp(L.w, MIN_W, Math.max(MIN_W, vw - 16)), h = clamp(L.h, MIN_H, Math.max(MIN_H, vh - 16));
    var x = isFinite(L.x) ? L.x : vw - w - 24, y = isFinite(L.y) ? L.y : 56;
    return { x: clamp(x, 0, Math.max(0, vw - w)), y: clamp(y, 0, Math.max(0, vh - h)), w: w, h: h };
  }
  function applyLayout() {
    if (!root) return;
    var vw = window.innerWidth, f = floating(), s = root.style;
    root.classList.toggle("float", f);
    root.classList.toggle("dock", !f);
    if (f) {
      var r = fit();
      s.left = r.x + "px"; s.top = r.y + "px"; s.width = r.w + "px"; s.height = r.h + "px";
    } else {
      s.left = s.top = s.height = "";
      s.width = vw < SMALL_W ? "" : clamp(L.dockW, MIN_W, Math.max(MIN_W, vw * 0.7)) + "px";
    }
    if (refs.modeBtn) {
      T.setIcon(refs.modeBtn, f ? "dock" : "popout");
      refs.modeBtn.title = f ? "Dock on the right (double-click the title bar)" : "Pop out into a window you can move and resize (double-click the title bar)";
      refs.modeBtn.setAttribute("aria-label", f ? "Dock the chat on the right" : "Pop out the chat");
    }
  }
  function setMode(m) {
    L.mode = m === "float" ? "float" : "dock";
    applyLayout();
    saveLayout();
    return L.mode;
  }
  /** Drag the title bar (float), the edges and corners (float) or the left edge (dock). Pointer capture keeps the drag
      on the handle; while it runs, iframes and charts stop taking the pointer and text is not selected. */
  var dragEnd = null;                                   // the running drag's cleanup (close() and a lost pointer end it)
  function dragOn(node, onStart, onMove) {
    node.addEventListener("pointerdown", function (e) {
      if (e.button !== 0 || dragEnd || !onStart(e)) return;
      e.preventDefault();
      var pid = e.pointerId;
      try { node.setPointerCapture(pid); } catch (x) { /* synthetic or lost pointer */ }
      if (floating()) { var f0 = fit(); L.x = f0.x; L.y = f0.y; L.w = f0.w; L.h = f0.h; }   // start from what is shown
      var x0 = e.clientX, y0 = e.clientY, r0 = { x: L.x, y: L.y, w: L.w, h: L.h, dockW: L.dockW };
      document.body.classList.add("chat-dragging");
      root.classList.add("moving");
      function move(ev) {
        if (ev.pointerId !== pid) return;
        onMove(ev.clientX - x0, ev.clientY - y0, r0, ev);
        if (floating()) { var f1 = fit(); L.x = f1.x; L.y = f1.y; L.w = f1.w; L.h = f1.h; }
        applyLayout();
      }
      function up(ev) { if (ev.pointerId === pid) end(); }
      function end() {
        if (dragEnd !== end) return;
        dragEnd = null;
        node.removeEventListener("pointermove", move);
        node.removeEventListener("pointerup", up);
        node.removeEventListener("pointercancel", up);
        node.removeEventListener("lostpointercapture", up);
        document.body.classList.remove("chat-dragging");
        root.classList.remove("moving");
        saveLayout();
      }
      dragEnd = end;
      node.addEventListener("pointermove", move);
      node.addEventListener("pointerup", up);
      node.addEventListener("pointercancel", up);
      node.addEventListener("lostpointercapture", up);
    });
  }
  function onControl(e) { return !!(e.target && e.target.closest && e.target.closest("button,input,a,select,textarea,label")); }
  function layoutHandles(head) {
    dragOn(head, function (e) { return floating() && !onControl(e); }, function (dx, dy, r) { L.x = r.x + dx; L.y = r.y + dy; });
    head.addEventListener("dblclick", function (e) { if (!onControl(e) && window.innerWidth >= SMALL_W) setMode(L.mode === "float" ? "dock" : "float"); });
    var grip = el("div", "chat-grip chat-grip-dock");
    grip.title = "Drag to widen (double-click: default width)";
    grip.addEventListener("dblclick", function () { L.dockW = DOCK_W; applyLayout(); saveLayout(); });
    dragOn(grip, function () { return !floating() && window.innerWidth >= SMALL_W; }, function (dx, dy, r) { L.dockW = clamp(r.dockW - dx, MIN_W, window.innerWidth * 0.7); });
    root.appendChild(grip);
    ["n", "s", "e", "w", "ne", "nw", "se", "sw"].forEach(function (d) {
      var h = el("div", "chat-grip chat-grip-" + d);
      h.dataset.dir = d;
      dragOn(h, function () { return floating(); }, function (dx, dy, r) {
        var x = r.x, y = r.y, w = r.w, hh = r.h;
        if (d.indexOf("e") >= 0) w = clamp(r.w + dx, MIN_W, window.innerWidth - r.x);
        if (d.indexOf("s") >= 0) hh = clamp(r.h + dy, MIN_H, window.innerHeight - r.y);
        if (d.indexOf("w") >= 0) { var rx = r.x + r.w; x = clamp(r.x + dx, 0, rx - MIN_W); w = rx - x; }
        if (d.indexOf("n") >= 0) { var by = r.y + r.h; y = clamp(r.y + dy, 0, by - MIN_H); hh = by - y; }
        L.x = x; L.y = y; L.w = w; L.h = hh;
      });
      root.appendChild(h);
    });
    window.addEventListener("resize", applyLayout);
  }

  // ---------------------------------------------------------------- open / close
  function open() {
    build();
    applyLayout();
    C.open = true;
    root.classList.add("open");
    root.setAttribute("aria-hidden", "false");
    root.inert = false;
    var b = document.getElementById("btn-chat");
    if (b) { b.classList.add("on"); b.setAttribute("aria-expanded", "true"); }
    render();
    refreshStatus().then(function () { if (C.open) { markRead(); loadContacts(); } });
    if (enabled()) restartPoll();
  }
  function close() {
    if (!root) return;
    C.open = false;
    if (dragEnd) dragEnd();                               // a move or resize in progress ends here
    var b = document.getElementById("btn-chat"), hadFocus = root.contains(document.activeElement);
    if (b && hadFocus) b.focus();                         // before inert, which would drop the focus to <body>
    root.classList.remove("open");
    root.setAttribute("aria-hidden", "true");
    root.inert = true;
    hideInvite();                                         // an invite code never outlives the open panel
    hideCard(); C.cardPeek = null;
    if (b) { b.classList.remove("on"); b.setAttribute("aria-expanded", "false"); }
    if (enabled()) restartPoll();
  }

  T.chat = {
    open: open, close: close, isOpen: function () { return C.open; }, toggle: function () { return C.open ? close() : open(); },
    refreshStatus: refreshStatus, applyState: applyState, renderMessages: renderMessages, formatMessageNodes: formatMessageNodes,
    send: send, composeEnabled: composeEnabled, peerHex: peerHex, notice: NOTICE,
    resolveCard: resolveCard, openCard: openCard, attachCard: startPick,
    attached: function () { return C.card ? { dashboard_id: C.card.dashboard_id, card_id: C.card.card_id, ticker: C.card.ticker } : null; },
    state: function () { return C.status; },
    /** Local contacts (this computer only): replace the known list and redraw. */
    setContacts: function (list) { setContacts(list); C.contactsLoaded = true; if (root) render(true); return C.contacts; },
    contacts: function () { return C.contacts; },
    loadContacts: loadContacts, mentionCandidates: mentionCandidates, mentionsMe: mentionsMe, nameOf: nameOf,
    unreadMentions: function () { return enabled() && C.status ? Math.max(0, +C.status.unread_mentions || 0) : 0; },
    search: runSearch, clearSearch: clearSearch, searchResults: function () { return C.searchResults; },
    exportHistory: exportHistory, openThread: openThread, openContact: openContactForm, setTab: setTab,
    openRequests: openRequests, openRequest: openRequest, requests: function () { return C.requests; }, quick: quickGo,
    showCard: showCard, startEdit: startEdit, unsend: unsend, editName: editName,
    /** Window layout of this browser: {mode: "dock"|"float", dockW, x, y, w, h}; setMode switches and remembers it. */
    layout: function () { var r = floating() ? fit() : L; return { mode: L.mode, floating: floating(), dockW: L.dockW, x: r.x, y: r.y, w: r.w, h: r.h }; }, setMode: setMode,
    openRoom: enterRoom, openDms: openDms, showList: showList, rooms: rooms,
    view: function () { return { tab: C.tab, room_id: C.roomId, peer: C.peer }; },
    /** Forget messages and stop polling (tests and a disable). */
    reset: function () { stopPoll(); hideInvite(); C.events = {}; C.order = []; C.publish = {}; C.profiles = {}; C.cursor = 0; C.histCursor = {}; C.replyTo = ""; C.draft = ""; C.note = ""; C.card = null; C.picking = false; C.tab = "list"; C.roomId = ""; C.peer = ""; C.dms = []; C.requests = []; C.reqView = false; C.editing = ""; C.myCard = null; C.cardPeek = null; C.quick = ""; C.mode = ""; C.rowsSig = ""; C.dmDecryptFailed = 0; C.contacts = {}; C.contactsLoaded = false; C.contactDraft = null; C.mentions = {}; C.mutes = []; C.nameAsked = ""; C.nameEdit = false; C.meSig = ""; clearSearchState(); }
  };

  function init() {
    var b = document.getElementById("btn-chat");
    if (b) b.addEventListener("click", function () { T.chat.toggle(); });
    window.addEventListener("pagehide", stopPoll);
    window.addEventListener("beforeunload", stopPoll);
    refreshStatus();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})(window.T);
