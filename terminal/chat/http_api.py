"""HTTP adapter between terminal/server.py and ChatService for /api/chat/*.

server.py checks the Host, the same-origin rule and the body size, then calls handle(); it imports this module only
after POST /api/chat/enable {"enabled": true} in this server process (the chat is off at every launch and `enabled`
is never saved). Every answer is (status, JSON object, extra headers); every error body is {"detail": text,
"code": word} with the text passed through redact(). No answer ever carries a secret key or a room secret: identity
routes return the public key only, export returns the key encrypted (NIP-49) with the caller's passphrase, and a
private room's invite code is only in the answer of POST /api/chat/rooms {"action": "invite_code"} (Cache-Control:
no-store).

Contract (every route but status, preflight, enable, join and backup answers 409 {"code": "disabled"} while the chat is
off):

  GET  /api/chat/status    {enabled, identity: null | {pubkey, npub, name, locked, exists, format},
                            foreign_identity: "" | "windows" (an identity only that Windows account opens is in the
                            folder) | "mac_linux" (made there; its passphrase opens it here),
                            rooms: [{id, kind: "global"|"named"|"private", name, open, notify_closed:
                            "none"|"mentions"|"all", removable, locked, unread, mentions, joined_by?: "moved"|"synced"}], dms_open,
                            dms_notify_closed, relays: [{url, state, connected, last_error, last_notice, eose}],
                            relay_urls (the saved room relays, also while no chat is subscribed),
                            unread: {room, dm}, unread_mentions, cursor, pow_min, dm_relays, dm_decrypt_failed,
                            dm_strangers: "requests"|"drop"|"allow", requests (message requests waiting)}
  GET  /api/chat/preflight {enabled, identity: {state: "none" (joining creates a key) | "ready" | "passphrase" | "damaged" |
                            "foreign" | "busy", format}, room_relays, dm_relays (the servers a join would contact), rooms:
                            [{id, kind, name, open, notify_closed}], dms_open, dms_notify_closed}. Only reads: no
                            connection, no file, no folder. For the first step of joining.
  GET  /api/chat/feed      ?cursor&wait (<= 25 s)&limit (<= 200)&scope=all|room|dm|dmreq&room_id&peer
                            -> {cursor, events, profiles, relays, errors}; rows of scope "dmctl" are edits / unsends
                            of a DM (["lt-edit" | "lt-unsend", id]) already applied to the stored row
  GET  /api/chat/unread    ?scope=room|dm&room_id|peer -> {scope, peer, unread, first_unread: null | {id, seq,
                            created_at} (the oldest by time), from_seq (the lowest unread seq, 0 without any), read_seq,
                            history: "loading" (missed messages are still being fetched) | "complete" | "partial" (a relay
                            did not give everything) | "offline"}
  GET  /api/chat/dms       -> {threads, requests, decrypt_failed}; a thread of a muted person has muted: true, comes last and
                            carries no unread number, time or preview
  GET  /api/chat/card      -> {code, qr, npub, name, relays} (the owner's contact card; no-store)
  GET  /api/chat/contacts  -> {contacts}
  GET  /api/chat/mutes     -> {mutes: [{type: pubkey|event|word, target, reason, updated_at, pubkey?, name?, preview?}]}
                            (the owner's local mutes; a hidden message carries its author and a short preview)
  GET  /api/chat/search    ?q&scope&room_id&peer&limit -> {query, events, profiles, contacts}
  GET  /api/chat/export    ?format=csv|json&scope&room_id&peer -> a download
  POST /api/chat/enable    {enabled, passphrase?} -> status
                            (409 identity_damaged when no passphrase would open the saved key)
  POST /api/chat/join      {join_id, passphrase?, name?, create?: true to make a new key} -> status + {join: {join_id,
                            created, turned_on}}; join_id: 8 to 64 of A-Z a-z 0-9 - _, new for every attempt. 401
                            bad_passphrase; 409 no_identity | passphrase_needed | identity_damaged | identity_foreign |
                            join_cancelled ({created: true} when its new key was saved already). After a refusal the chat is
                            as before.
                            {action: "cancel", join_id} -> {join_id, cancelled: true, turned_off, enabled}. A cancel wins
                            before, during and after its join (after: the chat goes off again unless something else turned
                            it on too).
  POST /api/chat/backup    {action: check, text, password} -> {kind: "identity" | "rooms" | "", result: "match" |
                            "different" | "new" (nothing here to compare with) | "wrong_password" | "damaged" |
                            "not_a_backup", ...}; identity: backup {pubkey, npub}, current (the same or null), here: "open" |
                            "none" | "damaged" | "foreign"; rooms: [{id, kind, name, here}].
                            For an identity also replace: what a restore must send back to replace what is here ("" when
                            there is nothing). text: at most 7168 characters (a full list of rooms has about 5,300).
                            {action: restore, text, password, replace?, passphrase?, set_aside?} -> the same + restored
                            (and skipped: names, when the list of rooms is full). An identity that is here is replaced only
                            by a second request with the replace of the check; 409 identity_changed when that is not here any
                            more (check again). Restored rooms are closed. set_aside: true first renames a room file that does
                            not open.
                            check and restore: 409 needs_memory {megabytes} when the password check of this file takes more
                            than 256 MB; nothing was tried. The same request with allow_memory: true does it.
                            {action: export_rooms, password} -> {filename, text, rooms, left_out}
                            {action: set_aside_rooms} -> {ok, rooms}: that rename alone (*.kept, never deleted); 409
                            room_file_opens while it opens.
                            409 identity_locked | no_rooms | room_secrets_unreadable. All of it works while the chat is off
                            and connects to nothing.
  POST /api/chat/identity  {action: generate|import|unlock|export|profile, ...}; profile {name} -> {pubkey, npub, name}
                            (the name is local and rides inside each message; nothing is published). generate / import
                            {replace: true, current?} replaces the saved identity; current: the public key that is replaced (or
                            the replace of a backup check), another one here -> 409 identity_changed. import of an
                            ncryptsec: allow_memory and needs_memory as under backup. Refusals that change nothing: 409
                            identity_exists | identity_foreign (made on Windows) | identity_changed (by another
                            program since this one opened it) | busy (another program is changing it, or uses the room
                            file) | identity_locked; 500 save_failed (disk full or file in use)
  POST /api/chat/send      {scope: room|dm, room_id?, peer?, content, reply_to?, card?, mentions?, edit?, client_id?,
                            identity?} -> {id, seq, relays, relay_details, client_id, state, can_retry, too_old};
                            edit = id of one of the owner's DMs to replace (not with client_id).
                            client_id (8 to 64 of A-Z a-z 0-9 - _, new for every message): the page's name for it. Sent
                            again with the same one, the message is never doubled; with another content, chat or identity
                            -> 409 client_id_mismatch. While no relay is connected it is kept and answers state "waiting"
                            (without client_id: 503 all_relays_down, nothing kept). identity = the public key the message
                            was written under; another one now -> 409 other_identity. Also 409 too_old | message_gone.
                            409 confirm_person {person, look_alikes: [{pubkey, npub, name, contact, me}]}: the name of the
                            recipient reads like someone else's; nothing was sent. Again with confirm_person: true it goes,
                            and this person is not asked about again while they show that name. The answer counts for the
                            name in the last question (or for confirm_name: person.name as the page showed it); when the
                            person shows another look-alike name by then, the 409 comes again.
  GET  /api/chat/outbox    ?client_id | ?id -> {messages: [{client_id, id, seq, scope, peer (room id for a room),
                            created_at, control (an edit or unsend), state: "waiting" (no relay was asked) | "unknown"
                            (asked, no answer) | "refused" (all said no) | "accepted", can_retry, too_old,
                            can_take_back, relays: {url: {status: ok|rejected|pending, message}}}]}; without a query:
                            every message of this identity that no relay accepted, newest first
  POST /api/chat/outbox    {action: retry, client_id} -> {ok, message} (sends the same signed event again, within 10
                            minutes) | {action: take_back, client_id} -> {ok, client_id, id} (a waiting or refused
                            message goes without a trace; otherwise 409 may_have_arrived)
  POST /api/chat/requests  {action: accept|ignore|block, peer, nickname?} -> {ok, threads, requests, contacts}
  POST /api/chat/card      {action: reset} -> card | {action: read, code} -> {pubkey, npub, name, relays,
                            has_intro, is_me, is_contact, nickname} | {action: add, code, nickname?, hello?}
                            -> {ok, contact, hello, contacts}
  POST /api/chat/read      {scope: room|dm, room_id? | peer, seq?, from?} -> {ok, unread, unread_mentions, rooms}
                            seq = the highest arrival number shown, from = the lowest: with an unread message before it
                            -> 409 older_unread with first_unread, nothing is marked. Without seq only what the feed has
                            given out without a gap since the last mark counts as read.
  POST /api/chat/delete    {id, reason?, room_id?} -> {id, deletion_id, relays} (one of the owner's DMs: an unsend)
  POST /api/chat/mute      {action: mute|unmute|hide, pubkey | event_id | word, reason?} -> {ok, mutes} (local only; hide {event_id}:
                            one message, in a room or a private thread)
  POST /api/chat/contacts  {action: set|delete, pubkey, nickname?, note?}
  POST /api/chat/settings  {relays?, dm_relays?, pow_min?, dms_open?, dms_notify_closed?, dm_strangers?,
                            sync_devices?} -> status
  POST /api/chat/rooms     {action, name?, code?, room_id?, notify_closed?, pubkey?}:
                            join_name {name} | create_private {name?} | join_invite {code} | open {room_id} |
                            close {room_id} | notify {room_id, notify_closed} | leave {room_id} |
                            leave_delete {room_id} -> {ok, room?, left?, deleted?, rooms};
                            invite_code {room_id} -> {code} (no-store). leave / leave_delete on the global room -> 400.
                            members {room_id} -> {ok, room_id, owner, is_owner, members: [{pubkey, npub, name,
                            last_ts}]} (authors seen posting); remove_member {room_id, pubkey} (owner only) -> {ok,
                            old_room, room, notified, failed, note, rooms}: a new room replaces it, the old one stays
                            read-only (sending there -> 400), and the answer never holds a secret or invite code.
                            create_private / join_invite while the sealed room secrets cannot be opened -> 409
                            {"code": "room_secrets_unreadable"} (the file is kept, never overwritten).
  GET  /api/chat/draft     ?identity -> {drafts: [{scope, peer (room id for a room), text, reply_to, updated_at}]} of this
                            identity, newest first
  POST /api/chat/draft     {scope, room_id? | peer, text, reply_to?, identity?} -> {ok}; an empty text removes it, sending
                            the same text too. Kept in memory only, gone when Libre Terminal ends.

room_id: a listed room's id (64 hex). With scope "room" it may be left out only while the global room is the only
room in the list; otherwise 400 {"code": "room_required"}. An unknown room -> 404 {"code": "unknown_room"}.

Long-polls (GET /api/chat/feed) hold at most MAX_POLLERS threads; they never use the view (/x/*) slots.
"""

import csv
import io
import json
import math
import re
import sqlite3
import threading
import time
import urllib.parse
from pathlib import Path

from redact import redact, register_secret

from . import cards, constants, crypto
from .backup import MAX_FILE_CHARS, MIN_PASSWORD, BackupRefused, IdentityMoved
from .events import is_hex64
from .folder_lock import FolderBusy
from .join import JoinRefused, preflight
from .outbox import SendRefused
from .people import ConfirmPerson
from .service import ChatService, IdentityChanged, IdentityExists, RoomFileBusy, RoomSecretsUnreadable
from .store import IdentityDamaged
from .unread import OlderUnread

MAX_POLLERS = 4
MAX_WAIT_SEC = 25.0
MAX_LIMIT = 200
MUTE_SOURCE = "self"                 # the owner's own mutes (local only)
MAX_WORD_CHARS = 64
_SETTINGS = ("relays", "dm_relays", "pow_min", "dms_open", "dms_notify_closed", "dm_strangers", "sync_devices")
_ROOM_ACTIONS = ("join_name", "create_private", "join_invite", "open", "close", "notify", "leave", "leave_delete",
                 "invite_code", "members", "remove_member")
_CARD_ID = re.compile(r"[A-Za-z0-9:_.-]{1,128}")
_TICKER = cards.TICKER_RE
NO_STORE = {"Cache-Control": "no-store"}
MAX_NICKNAME = 64
MAX_NOTE = 256
MAX_MENTIONS = 16
MAX_SEARCH_LIMIT = 200
EXPORT_FIELDS = ("timestamp", "scope", "peer", "id", "pubkey", "author_nickname", "author_name", "reply_to", "content",
                 "cards")
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")

_lock = threading.Lock()
_svc: ChatService | None = None
_pollers = threading.BoundedSemaphore(MAX_POLLERS)


class ApiError(Exception):
    def __init__(self, status: int, code: str, detail: str, headers: dict | None = None, extra: dict | None = None):
        super().__init__(detail)
        self.status, self.code, self.detail, self.headers, self.extra = status, code, detail, headers or {}, extra or {}


class _Bucket:
    """Token bucket for outgoing messages: `rate` per second, at most `burst` at once."""

    def __init__(self, rate: float, burst: int, clock=time.monotonic):
        self.rate, self.burst = rate, burst
        self._clock = clock
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self._tokens, self._at = float(self.burst), self._clock()

    def drain(self) -> None:
        with self._lock:
            self._tokens, self._at = 0.0, self._clock()

    def take(self) -> float:
        """0 when a message may go now (one token used), else the seconds until the next one."""
        with self._lock:
            now = self._clock()
            self._tokens = min(float(self.burst), self._tokens + (now - self._at) * self.rate)
            self._at = now
            if self._tokens >= 1.0:
                self._tokens -= 1.0
                return 0.0
            return (1.0 - self._tokens) / self.rate

    def refund(self) -> None:
        with self._lock:
            self._tokens = min(float(self.burst), self._tokens + 1.0)


_room_bucket = _Bucket(0.5, 5)       # room: 1 per 2 s, burst 5
_dm_bucket = _Bucket(1.0, 8)         # DM: 1 per s, burst 8


# ---------------------------------------------------------------------- lifecycle
def service() -> ChatService:
    """The one ChatService of this process (created on first use, off until POST /api/chat/enable)."""
    global _svc
    with _lock:
        if _svc is None:
            _svc = ChatService(on_secret=register_secret)
        return _svc


def shutdown() -> None:
    """Wake every long-poll at once, close relay connections; the next request starts a fresh service."""
    global _svc
    with _lock:
        svc, _svc = _svc, None
    if svc is not None:
        svc.shutdown()


# ---------------------------------------------------------------------- helpers
def _err(status: int, code: str, detail: str, headers: dict | None = None, extra: dict | None = None):
    raise ApiError(status, code, detail, headers, extra)


def _str(body: dict, key: str, *, required: bool = False, code: str = "bad_request") -> str | None:
    v = body.get(key)
    if v is None and not required:
        return None
    if not isinstance(v, str):
        _err(400, code, f"{key} must be text.")
    return v


def _unlocked(svc: ChatService) -> bool:
    return bool(svc.status()["identity"]["unlocked"])


def _relays(svc: ChatService) -> list:
    return [{"url": h.get("url", ""), "state": h.get("state", "down"), "connected": bool(h.get("connected")),
             "last_error": redact(h.get("last_error") or ""), "last_notice": redact(h.get("last_notice") or ""),
             "eose": bool(h.get("eose"))} for h in svc.relay_health()]


def _name_of(svc: ChatService, pubkey: str) -> str:
    if not pubkey:
        return ""
    return (svc.store.get_profiles([pubkey]).get(pubkey) or {}).get("name", "")


def _identity(svc: ChatService, info: dict) -> dict:
    return {"pubkey": info["pubkey"], "npub": info["npub"], "name": _name_of(svc, info["pubkey"])}


def _room_id(svc: ChatService, value) -> str:
    """A listed room id; left out only while the global room is the only room (see the module docstring)."""
    entries = svc.room_entries()
    if value is None or value == "":
        if len(entries) == 1:
            return entries[0]["id"]
        _err(400, "room_required", "room_id is required: there is more than one room.")
    if not is_hex64(value):
        _err(400, "bad_request", "room_id must be 64 lowercase hex characters.")
    if not any(e["id"] == value for e in entries):
        _err(404, "unknown_room", "Unknown room.")
    return value


def _rooms(svc: ChatService) -> list:
    try:
        return svc.list_rooms()
    except RuntimeError:
        return []


def _relay_statuses(res: dict) -> tuple[dict, dict]:
    res = res or {}
    return ({u: st.get("status", "pending") for u, st in res.items()},
            {u: {"status": st.get("status", "pending"), "message": redact(st.get("message") or "")} for u, st in res.items()})


def _unread(svc: ChatService) -> dict:
    try:
        return svc.unread_counts()
    except RuntimeError:                 # store closed under this request
        return {"room": 0, "dm": 0}


def _unread_mentions(svc: ChatService) -> int:
    try:
        return int(svc.unread_mentions())
    except RuntimeError:
        return 0


def _peer_hex(value) -> str | None:
    """A 64-hex public key, or the key inside an npub; None for anything else."""
    if is_hex64(value):
        return value
    if isinstance(value, str) and value.strip().lower().startswith("npub1"):
        try:
            hrp, raw = crypto.nip19_decode(value.strip())
        except (ValueError, TypeError):
            return None
        if hrp == "npub" and isinstance(raw, (bytes, bytearray)) and len(raw) == 32:
            return bytes(raw).hex()
    return None


def _decrypt_failed(ev: dict) -> bool:
    tags = ev.get("tags")
    return ev.get("kind") == constants.KIND_GIFT_WRAP and isinstance(tags, list) and ["decrypt-failed", "1"] in tags


def status() -> dict:
    svc = service()
    st = svc.status()
    ident = st["identity"]
    identity = None
    if ident["exists"]:
        identity = {**_identity(svc, ident), "locked": not ident["unlocked"], "exists": True, "format": ident["format"],
                    "sync_devices": bool(st["settings"]["sync_devices"])}   # this key's other devices kept in step
    s = st["settings"]
    return {"enabled": bool(st["enabled"]), "identity": identity, "foreign_identity": ident["foreign"], "rooms": st["rooms"], "dms_open": bool(s["dms_open"]),
            "dms_notify_closed": s["dms_notify_closed"], "relays": _relays(svc), "relay_urls": list(s["relays"]), "unread": _unread(svc),
            "unread_mentions": _unread_mentions(svc), "cursor": int(st["latest_seq"]), "pow_min": s["pow_min"],
            "dm_relays": list(s["dm_relays"]), "dm_decrypt_failed": int(st.get("dm_decrypt_failed", 0)),
            "dm_strangers": s["dm_strangers"], "requests": int(st.get("requests", 0))}


# ---------------------------------------------------------------------- GET routes
def _feed(query: dict) -> tuple:
    def num(key, default, cast):
        raw = query.get(key, "")
        if raw == "":
            return default
        try:
            v = cast(raw)
        except (TypeError, ValueError, OverflowError):
            _err(400, "bad_request", f"{key} must be a number.")
        if isinstance(v, float) and not math.isfinite(v):
            _err(400, "bad_request", f"{key} must be a finite number.")
        return v

    cursor = max(0, num("cursor", 0, int))
    wait = max(0.0, min(num("wait", 0.0, float), MAX_WAIT_SEC))
    limit = max(1, min(num("limit", MAX_LIMIT, int), MAX_LIMIT))
    scope, peer = _scope_peer(query, requests=True)
    if not _pollers.acquire(blocking=False):
        _err(429, "poll_limit", "Too many chat updates are waiting; try again shortly.", {"Retry-After": "1"})
    try:
        svc = service()
        res = svc.wait_for_events(cursor, wait, scope, peer, limit)
        evs = [_with_cards({**e, "decrypt_failed": True} if _decrypt_failed(e) else e) for e in res["events"]]
        out = {"cursor": res["cursor"], "events": evs, "profiles": res["profiles"], "relays": _relays(svc),
               "errors": []}
    finally:
        _pollers.release()
    return 200, out, dict(NO_STORE)


def _with_cards(e: dict) -> dict:
    """Attach the resolved shared cards to an event that carries lt-card tags (unknown ones read as plain text)."""
    tags = e.get("tags") or []
    if e.get("deleted") or not isinstance(tags, list) or not any(isinstance(t, list) and t and t[0] == cards.TAG for t in tags):
        return e
    return {**e, "cards": cards.resolve_event_cards(tags)}


def _dms() -> tuple:
    """DM threads, newest first, with unread counts and whether the peer has published inbox relays."""
    svc = service()
    return 200, {"threads": svc.list_dm_threads(), "requests": svc.list_requests(),
                 "decrypt_failed": int(svc.dm_decrypt_failed)}, {}


def _scope_peer(query: dict, requests: bool = False) -> tuple[str, str]:
    """(scope, peer): peer is the room id for scope "room" (room_id), a DM partner for scope "dm" (peer); the feed
    also reads one message request (scope "dmreq", peer)."""
    scope = query.get("scope") or "all"
    if scope not in (("all", "room", "dm", "dmreq") if requests else ("all", "room", "dm")):
        _err(400, "bad_request", "scope must be all, room or dm.")
    if scope == "room":
        return scope, _room_id(service(), query.get("room_id", ""))
    if query.get("room_id"):
        _err(400, "bad_request", "room_id goes with scope room.")
    peer = query.get("peer", "")
    if peer and not is_hex64(peer):
        _err(400, "bad_request", "peer must be 64 lowercase hex characters.")
    return scope, peer


def _contacts_get() -> tuple:
    return 200, {"contacts": service().list_contacts()}, dict(NO_STORE)


MUTE_PREVIEW_CHARS = 80


def _mutes_get() -> tuple:
    """The owner's local mutes, newest first. Users carry their profile name; hidden messages their author and a
    short preview from the local store (nothing is asked of a relay)."""
    svc = service()
    out = []
    for m in sorted(svc._mutes(), key=lambda r: -int(r.get("updated_at") or 0)):
        tt, target = m.get("target_type"), m.get("target")
        e = {"type": tt, "target": target, "reason": m.get("reason") or "", "updated_at": int(m.get("updated_at") or 0)}
        if tt == "pubkey":
            e["pubkey"], e["name"] = target, _name_of(svc, target)
        elif tt == "event":
            ev = svc.store.get_event(target) or {}
            pk = ev.get("pubkey") or ""
            text = " ".join(str(ev.get("content") or "").split())
            e["pubkey"], e["name"] = pk, _name_of(svc, pk)
            e["preview"] = text[:MUTE_PREVIEW_CHARS] + ("…" if len(text) > MUTE_PREVIEW_CHARS else "")
        out.append(e)
    return 200, {"mutes": out}, dict(NO_STORE)


def _search(query: dict) -> tuple:
    """Local history search (the SQLite store only; nothing is asked of a relay)."""
    q = query.get("q", "")
    if not isinstance(q, str) or not q.strip() or len(q.strip()) > 200:
        _err(400, "bad_request", "q must be 1 to 200 characters.")
    scope, peer = _scope_peer(query)
    raw = query.get("limit", "")
    try:
        limit = 100 if raw == "" else int(raw)
    except (TypeError, ValueError, OverflowError):
        _err(400, "bad_request", "limit must be a number.")
    limit = max(1, min(limit, MAX_SEARCH_LIMIT))
    try:
        res = service().search_events(q, scope=scope, peer=peer, limit=limit)
    except ValueError as e:
        _err(400, "bad_request", str(e))
    res["events"] = [_with_cards(e) for e in res["events"]]
    return 200, res, dict(NO_STORE)


def _csv_cell(v) -> str:
    """A spreadsheet-safe cell: text that a spreadsheet would read as a formula gets a leading apostrophe."""
    s = "" if v is None else str(v)
    if s.startswith(_FORMULA_START) or s.lstrip(" \t\r\n").startswith(("=", "+", "-", "@")):
        return "'" + s
    return s


def _export(query: dict) -> tuple:
    """Local history as a CSV or JSON download (public keys and message text only; never a secret)."""
    fmt = query.get("format") or "csv"
    if fmt not in ("csv", "json"):
        _err(400, "bad_request", "format must be csv or json.")
    scope, peer = _scope_peer(query)
    try:
        rows = service().export_history(scope=scope, peer=peer)
    except ValueError as e:
        _err(400, "bad_request", str(e))
    slug = scope if not peer or peer == constants.GLOBAL_CHANNEL_ID else f"{scope}-{peer[:12]}"
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(EXPORT_FIELDS)
        for r in rows:
            w.writerow([_csv_cell(" | ".join(r[k]) if k == "cards" else r[k]) for k in EXPORT_FIELDS])
        body, ctype = buf.getvalue().encode("utf-8"), "text/csv; charset=utf-8"
    else:
        doc = {"exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "scope": scope, "peer": peer,
               "count": len(rows), "messages": rows}
        body, ctype = json.dumps(doc, ensure_ascii=False, indent=1).encode("utf-8"), "application/json; charset=utf-8"
    return 200, body, {"Content-Type": ctype, "Cache-Control": "no-store",
                       "Content-Disposition": f'attachment; filename="libre-terminal-chat-{slug}.{fmt}"'}


# ---------------------------------------------------------------------- POST routes
def _enable(body: dict) -> tuple:
    enabled = body.get("enabled")
    if not isinstance(enabled, bool):
        _err(400, "bad_request", "enabled must be true or false.")
    passphrase = _str(body, "passphrase")
    svc = service()
    if enabled:
        try:
            svc.enable(passphrase or None)
        except IdentityDamaged as e:
            _err(409, e.code, str(e))
        except ValueError:
            _err(401, "bad_passphrase", "Wrong passphrase.")
    else:
        svc.disable()
    return 200, status(), {}


_REFUSED = (IdentityExists, IdentityChanged, IdentityDamaged, FolderBusy, RoomFileBusy)     # each carries its code and a full sentence


_JOIN_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")


def _join(body: dict) -> tuple:
    join_id = body.get("join_id")
    if not isinstance(join_id, str) or not _JOIN_ID.fullmatch(join_id):
        _err(400, "bad_request", "join_id must be 8 to 64 letters, digits, - or _.")
    if body.get("action", "join") not in ("join", "cancel"):
        _err(400, "bad_request", "action must be join or cancel.")
    svc = service()
    if body.get("action") == "cancel":
        res = svc.cancel_join(join_id)
        return 200, {**res, "enabled": bool(svc.status()["enabled"])}, dict(NO_STORE)
    create, passphrase, name = body.get("create", False), _str(body, "passphrase"), _str(body, "name", code="invalid_profile")
    if not isinstance(create, bool):
        _err(400, "bad_request", "create must be true or false.")
    if name is not None:
        try:
            svc.check_name(name)
        except ValueError as e:
            _err(400, "invalid_profile", str(e))
    try:
        res = svc.join(join_id, passphrase or None, name=name, create=create)
    except JoinRefused as e:
        _err(409, e.code, str(e), extra={"created": bool(e.created)})
    except _REFUSED as e:
        _err(409, e.code, _exists_text(svc) if e.code == "identity_exists" else str(e))
    except OSError:
        _err(500, "save_failed", "The identity could not be read or saved (disk full, or the file is in use). The chat stays off.")
    except ValueError as e:
        if create and str(e).startswith("unlock the identity"):
            _err(409, "room_secrets_unreadable", "Private rooms of an earlier identity are in the chat folder. Restore that identity from its backup.")
        _err(401, "bad_passphrase", "Wrong passphrase.")
    return 200, {**status(), "join": res}, dict(NO_STORE)


def _flag(body: dict, key: str) -> bool:
    value = body.get(key, False)
    if not isinstance(value, bool):
        _err(400, "bad_request", f"{key} must be true or false.")
    return value


def _backup(body: dict) -> tuple:
    action, password = body.get("action"), body.get("password")
    if action not in ("check", "restore", "export_rooms", "set_aside_rooms"):
        _err(400, "bad_request", "action must be check, restore, export_rooms or set_aside_rooms.")
    if action != "set_aside_rooms" and (not isinstance(password, str) or not password):
        _err(400, "bad_request", "A password is required.")
    svc = service()
    try:
        if action == "set_aside_rooms":
            return 200, {**svc.set_rooms_aside(), "rooms": _rooms(svc)}, dict(NO_STORE)
        if action != "check":                   # a check leaves everything as it is
            _open_unasked(svc)
        if action == "export_rooms":
            if len(password) < MIN_PASSWORD:
                _err(400, "weak_passphrase", f"Choose a password of at least {MIN_PASSWORD} characters to protect the file.")
            return 200, svc.export_rooms(password), dict(NO_STORE)
        text = _str(body, "text", required=True)
        if len(text) > MAX_FILE_CHARS:
            _err(400, "bad_request", "This file is too long for a backup.")
        much = _flag(body, "allow_memory")
        if action == "check":
            return 200, svc.check_backup(text, password, much_memory=much), dict(NO_STORE)
        res = svc.restore_backup(text, password, replace=_str(body, "replace") or "", passphrase=_str(body, "passphrase") or None,
                                 set_aside=_flag(body, "set_aside"), much_memory=much)
        return 200, res, dict(NO_STORE)
    except crypto.NeedsMemory as e:
        _err(409, e.code, str(e), extra={"megabytes": e.megabytes})
    except (*_REFUSED, BackupRefused, IdentityMoved) as e:
        _err(409, e.code, str(e))
    except OSError:
        _err(500, "save_failed", "The files could not be read or saved (disk full, or a file is in use). Try again.")
    except ValueError as e:
        _state_error(e, locked="")
        if str(e).startswith("unlock the identity"):
            _err(409, "identity_locked", "Unlock the current identity first: private room secrets are sealed under it.")
        _err(400, "bad_request", str(e))


def _open_unasked(svc: ChatService) -> None:
    """An identity that this Windows account opens without a passphrase is opened, so that nobody is asked for one."""
    if svc.store.identity_format() == "dpapi" and not _unlocked(svc):
        try:
            svc.unlock_identity(None)
        except (OSError, ValueError):
            pass  # lt-allow: it stays locked, and the answer already says why nothing was made


def _exists_text(svc: ChatService) -> str:
    if svc.store.foreign_identity() == "mac_linux":
        return "This folder holds an identity made on a Mac or Linux computer. Unlock it with its passphrase."
    return "An identity already exists; replace it explicitly."


def _identity_route(body: dict) -> tuple:
    action = body.get("action")
    svc = service()
    passphrase = _str(body, "passphrase")
    replace, current = _flag(body, "replace"), _str(body, "current") or None
    if action in ("generate", "import"):
        if not replace and svc.store.identity_format() is not None:
            _open_unasked(svc)
            _err(409, "identity_exists", _exists_text(svc))
        try:
            if action == "generate":
                info = svc.generate_identity(passphrase or None, replace=replace, expect=current)
            else:
                secret = _str(body, "secret", required=True, code="invalid_secret")
                encrypted = secret.strip().lower().startswith("ncryptsec1")
                try:
                    info = svc.import_identity(secret, passphrase or None, replace=replace, expect=current,
                                               much_memory=_flag(body, "allow_memory"))
                except (*_REFUSED, RoomSecretsUnreadable, crypto.NeedsMemory):
                    raise
                except ValueError as e:
                    if str(e).startswith("unlock the identity"):
                        raise
                    if encrypted and passphrase:
                        _err(401, "bad_passphrase", "Wrong passphrase for this encrypted key.")
                    _err(400, "invalid_secret", "Not a valid secret key (nsec, 64 hex characters or ncryptsec).")
        except crypto.NeedsMemory as e:
            _err(409, e.code, str(e), extra={"megabytes": e.megabytes})
        except _REFUSED as e:                   # identity_exists here: another window created one meanwhile
            _open_unasked(svc)
            _err(409, e.code, _exists_text(svc) if e.code == "identity_exists" else str(e))
        except OSError:
            _err(500, "save_failed", "The identity could not be saved (disk full, or the file is in use). Nothing was changed.")
        except ValueError as e:
            _state_error(e, locked="")
            if str(e).startswith("unlock the identity"):
                _err(409, "identity_locked", "Unlock the current identity first: private room secrets are sealed under it.")
            _err(400, "bad_request", str(e))
        return 200, _identity(svc, info), dict(NO_STORE)
    if action == "unlock":
        if svc.store.identity_format() is None and not svc.store.foreign_identity():
            _err(404, "no_identity", "There is no identity to unlock.")
        try:
            info = svc.unlock_identity(passphrase or None)
        except _REFUSED as e:
            _err(409, e.code, str(e))
        except ValueError:
            _err(401, "bad_passphrase", "Wrong passphrase.")
        return 200, _identity(svc, info), dict(NO_STORE)
    if action == "export":
        if not isinstance(passphrase, str) or len(passphrase) < 8:
            _err(400, "weak_passphrase", "Choose a passphrase of at least 8 characters to protect the exported key.")
        if not _unlocked(svc):
            _err(503, "no_identity", "No unlocked identity.")
        out = svc.export_identity(passphrase)
        return 200, {"ncryptsec": out["ncryptsec"], "pubkey": out["pubkey"], "npub": out["npub"]}, dict(NO_STORE)
    if action == "profile":
        if not _unlocked(svc):
            _err(503, "no_identity", "No unlocked identity.")
        name = _str(body, "name", code="invalid_profile")
        st = svc.status()["identity"]
        if name is not None:
            try:
                svc.update_profile(name)
            except ValueError as e:
                _err(400, "invalid_profile", str(e))
        return 200, {"pubkey": st["pubkey"], "npub": st["npub"], "name": _name_of(svc, st["pubkey"])}, {}
    _err(400, "bad_request", "action must be generate, import, unlock, export or profile.")


def _card_tag(card) -> list:
    if not isinstance(card, dict):
        _err(400, "invalid_message", "card must be an object.")
    dash, cid, ticker = card.get("dashboard_id"), card.get("card_id"), card.get("ticker")
    if not (isinstance(dash, str) and _CARD_ID.fullmatch(dash) and isinstance(cid, str) and _CARD_ID.fullmatch(cid)):
        _err(400, "invalid_message", "card needs a dashboard_id and a card_id.")
    if ticker in (None, ""):
        return ["lt-card", dash, cid]
    if not (isinstance(ticker, str) and _TICKER.fullmatch(ticker)):
        _err(400, "invalid_message", "invalid card ticker.")
    return ["lt-card", dash, cid, ticker]


def _send(body: dict) -> tuple:
    scope = body.get("scope", "room")
    if scope not in ("room", "dm"):
        _err(400, "invalid_message", "scope must be room or dm.")
    content = body.get("content")
    if not isinstance(content, str) or not content.strip():
        _err(400, "invalid_message", "The message is empty.")
    reply_to = body.get("reply_to")
    if reply_to is not None and not is_hex64(reply_to):
        _err(400, "invalid_message", "Invalid reply id.")
    tags = [_card_tag(body["card"])] if body.get("card") is not None else []
    edit = body.get("edit")
    if edit is not None and (scope != "dm" or not is_hex64(edit) or reply_to is not None or tags):
        _err(400, "invalid_message", "edit takes the id of one of your direct messages (no reply or card).")
    mentions = body.get("mentions")
    if mentions is not None:
        if not isinstance(mentions, list) or len(mentions) > MAX_MENTIONS or not all(is_hex64(m) for m in mentions):
            _err(400, "invalid_message", f"mentions must be a list of up to {MAX_MENTIONS} 64-hex public keys.")
        mentions = list(dict.fromkeys(mentions)) or None
    svc = service()
    room_id = _room_id(svc, body.get("room_id")) if scope == "room" else None
    if scope == "dm" and body.get("room_id") is not None:
        _err(400, "invalid_message", "room_id goes with scope room.")
    client_id, identity = body.get("client_id"), body.get("identity")
    if client_id is not None and edit is not None:
        _err(400, "invalid_message", "client_id goes with a new message, not with an edit.")
    if identity is not None and not is_hex64(identity):
        _err(400, "invalid_message", "identity must be 64 lowercase hex characters.")
    names, sure = {"client_id": client_id, "identity": identity}, body.get("confirm_person", False)
    if not isinstance(sure, bool):
        _err(400, "invalid_message", "confirm_person must be true or false.")
    about = _str(body, "confirm_name", code="invalid_message")
    if not _unlocked(svc):
        _err(503, "no_identity", "Create or unlock an identity to send messages.")
    bucket = _dm_bucket if scope == "dm" else _room_bucket
    wait = bucket.take()
    if wait > 0:
        retry = max(1, math.ceil(wait))
        _err(429, "rate_limited", f"Sending too fast; try again in {retry} s.", {"Retry-After": str(retry)})
    try:
        if scope == "dm":
            peer = _peer_hex(body.get("peer"))
            if peer is None:
                _err(400, "invalid_message", "peer must be 64 lowercase hex characters or an npub.")
            if edit is not None:
                row = svc.store.get_event(edit)
                if row is None or row.get("peer") != peer:
                    _err(400, "invalid_message", "Only your own messages in this thread can be edited.")
                res = svc.edit_dm(edit, content)
            else:
                res = svc.send_dm(peer, content, reply_to=reply_to, extra_tags=tags or None, mentions=mentions, confirmed=sure,
                                  confirm_name=about, **names)
        else:
            res = svc.send_room_message(content, reply_to=reply_to, extra_tags=tags or None, mentions=mentions,
                                        room_id=room_id, **names)
    except sqlite3.Error:
        bucket.refund()
        _err(500, "save_failed", "The message could not be saved (disk full, or the file is in use). Nothing was sent.")
    except ConnectionError:
        bucket.refund()
        _err(503, "all_relays_down", "Disconnected from all relays; retrying.")
    except ConfirmPerson as e:
        bucket.refund()
        _err(409, e.code, str(e), extra={"person": e.person, "look_alikes": e.look_alikes})
    except ValueError as e:
        bucket.refund()
        if str(e) == "no unlocked identity":
            _err(503, "no_identity", "Create or unlock an identity to send messages.")
        if str(e) == "chat is not enabled":
            _err(409, "disabled", "Chat is disabled.")
        _state_error(e)
        _err(400, "invalid_message", str(e))
    except ApiError:
        bucket.refund()
        raise
    relays, details = _relay_statuses(res.get("relays"))
    ev = res.get("event") or {}
    if edit is None:
        svc._draft_sent(scope, room_id or constants.GLOBAL_CHANNEL_ID if scope == "room" else peer, content)
    send = {k: (res.get("send") or {}).get(k) for k in ("client_id", "state", "can_retry", "too_old")}
    return 200, {"id": ev.get("id", res.get("id", "")), "seq": res.get("seq"), "relays": relays, "relay_details": details,
                 **send}, {}


def _sent(m: dict) -> dict:
    return {**m, "relays": _relay_statuses(m["relays"])[1]}


def _outbox_get(query: dict) -> tuple:
    svc = service()
    cid, eid = query.get("client_id", ""), query.get("id", "")
    if cid or eid:
        one = svc.send_state(client_id=cid) if cid else svc.send_state(event_id=eid)
        found = [one] if one else []
    else:
        found = svc.unsettled_sends()
    return 200, {"messages": [_sent(m) for m in found]}, dict(NO_STORE)


def _outbox_post(body: dict) -> tuple:
    """One of the owner's messages that no relay accepted: send it again, or take it back while nobody has it."""
    action, svc = body.get("action"), service()
    if action not in ("retry", "take_back"):
        _err(400, "bad_request", "action must be retry or take_back.")
    client_id = _str(body, "client_id", required=True)
    if not _unlocked(svc):
        _err(503, "no_identity", "Unlock the identity first.")
    try:
        if action == "take_back":
            res = svc.take_back(client_id)
            return 200, {"ok": True, "client_id": client_id, "id": res["id"]}, dict(NO_STORE)
        res = svc.retry_send(client_id)
    except ValueError as e:
        if str(e) == "unknown message":
            _err(404, "unknown_message", "Unknown message.")
        _state_error(e)
        _err(400, "bad_request", str(e))
    return 200, {"ok": True, "message": _sent(res["send"])}, dict(NO_STORE)


def _state_error(e: ValueError, locked: str = "Unlock the identity to use private rooms.") -> None:
    """Service refusals that are a state of the chat list, not a bad request."""
    text = str(e)
    if isinstance(e, (*_REFUSED, SendRefused)):
        _err(409, e.code, text)
    if text == "room is closed":
        _err(409, "room_closed", "This room is closed; open it to post.")
    if text == "direct messages are closed":
        _err(409, "dms_closed", "Direct messages are closed; open them to send.")
    if text == "unknown room":
        _err(404, "unknown_room", "Unknown room.")
    if text == "room secrets unreadable":
        _err(409, "room_secrets_unreadable", "The saved private room secrets cannot be opened; they are kept unchanged.")
    if locked and text.startswith(("room is locked", "unlock the identity")):
        _err(409, "identity_locked", locked)


def _one_chat(svc: ChatService, body: dict) -> tuple[str, str]:
    """(scope, room id | peer) of one room or one direct message thread."""
    scope = body.get("scope")
    if scope not in ("room", "dm"):
        _err(400, "bad_request", "scope must be room or dm.")
    if scope == "room":
        return scope, _room_id(svc, body.get("room_id"))
    peer = _peer_hex(body.get("peer"))
    if peer is None:
        _err(400, "bad_request", "peer must be 64 lowercase hex characters or an npub.")
    return scope, peer


def _unread_get(query: dict) -> tuple:
    svc = service()
    scope, peer = _one_chat(svc, query)
    return 200, {"scope": scope, "peer": peer, **svc.unread_state(scope, peer)}, dict(NO_STORE)


def _draft_get(query: dict) -> tuple:
    try:
        return 200, {"drafts": service().list_drafts(query.get("identity"))}, dict(NO_STORE)
    except SendRefused as e:
        _err(409, e.code, "These drafts were written under another identity.")


def _draft_post(body: dict) -> tuple:
    svc = service()
    scope, peer = _one_chat(svc, body)
    text, reply_to, identity = _str(body, "text"), _str(body, "reply_to") or "", _str(body, "identity")
    if text is None or (reply_to and not is_hex64(reply_to)):
        _err(400, "bad_request", "A draft needs a text; reply_to must be 64 lowercase hex characters.")
    try:
        svc.set_draft(scope, peer, text, reply_to=reply_to, identity=identity)
    except SendRefused as e:
        _err(409, e.code, "This draft was written under another identity; it is not kept.")
    except ValueError as e:
        _err(400, "bad_request", str(e))
    return 200, {"ok": True}, dict(NO_STORE)


def _read(body: dict) -> tuple:
    svc = service()
    scope, peer = _one_chat(svc, body)
    seq, first = body.get("seq"), body.get("from")
    for name, v in (("seq", seq), ("from", first)):
        if v is not None and (not isinstance(v, int) or isinstance(v, bool) or v < 0):
            _err(400, "bad_request", f"{name} must be a non-negative integer.")
    try:
        if seq is None and first is None:
            seq = svc.handed_out(scope, peer)
        svc.mark_read(scope, peer, seq, first)
    except OlderUnread as e:
        _err(409, e.code, "Older unread messages are not shown yet.", extra={"first_unread": e.first})
    except ValueError as e:
        _err(400, "bad_request", str(e))
    return 200, {"ok": True, "unread": svc.unread_counts(), "unread_mentions": _unread_mentions(svc),
                 "rooms": _rooms(svc)}, {}


def _delete(body: dict) -> tuple:
    eid = body.get("id")
    if not is_hex64(eid):
        _err(400, "bad_request", "id must be 64 lowercase hex characters.")
    reason = _str(body, "reason") or ""
    svc = service()
    room_id = body.get("room_id")
    if room_id is not None:
        room_id = _room_id(svc, room_id)
    if not _unlocked(svc):
        _err(503, "no_identity", "No unlocked identity.")
    try:
        res = svc.delete_message(eid, reason, room_id=room_id)
    except ConnectionError:                     # a DM unsend is sent like a message
        _err(503, "all_relays_down", "Disconnected from all relays; retrying.")
    except ValueError as e:
        _state_error(e)
        _err(400, "bad_request", str(e))
    return 200, {"id": eid, "deletion_id": res["event"]["id"], "relays": _relay_statuses(res["relays"])[0]}, {}


def _mute(body: dict) -> tuple:
    action = body.get("action")
    if action not in ("mute", "unmute", "hide"):
        _err(400, "bad_request", "action must be mute, unmute or hide.")
    pubkey, event_id, word = body.get("pubkey"), body.get("event_id"), body.get("word")
    reason = _str(body, "reason") or ""
    if len(reason) > 256:
        _err(400, "bad_request", "reason up to 256 characters.")
    targets = []
    if pubkey is not None:
        if not is_hex64(pubkey):
            _err(400, "bad_request", "pubkey must be 64 lowercase hex characters.")
        targets.append(("pubkey", pubkey))
    if event_id is not None:
        if not is_hex64(event_id):
            _err(400, "bad_request", "event_id must be 64 lowercase hex characters.")
        targets.append(("event", event_id))
    if word is not None:
        if not isinstance(word, str) or not word.strip() or len(word.strip()) > MAX_WORD_CHARS:
            _err(400, "bad_request", f"word must be 1 to {MAX_WORD_CHARS} characters.")
        targets.append(("word", word.strip().lower()))
    if action == "hide":
        targets = [t for t in targets if t[0] == "event"]
    if len(targets) != 1:
        _err(400, "bad_request", "Give exactly one of pubkey, event_id or word (hide takes event_id).")
    kind, target = targets[0]
    svc = service()
    try:
        mutes = svc.remove_mute(kind, target) if action == "unmute" else svc.add_mute(kind, target, reason)
    except ValueError as e:
        _err(400, "bad_request", str(e))
    return 200, {"ok": True, "mutes": mutes}, {}


def _contacts_post(body: dict) -> tuple:
    """Local contacts: action set (pubkey, nickname, note?) or delete (pubkey). Never published to a relay."""
    action = body.get("action")
    if action not in ("set", "delete"):
        _err(400, "bad_request", "action must be set or delete.")
    pubkey = _peer_hex(body.get("pubkey"))
    if pubkey is None:
        _err(400, "bad_request", "pubkey must be 64 lowercase hex characters or an npub.")
    svc = service()
    if action == "delete":
        try:
            removed = svc.remove_contact(pubkey)
        except ValueError as e:
            _err(400, "bad_request", str(e))
        return 200, {"ok": True, "removed": bool(removed), "contacts": svc.list_contacts()}, dict(NO_STORE)
    nickname = _str(body, "nickname", required=True)
    note = _str(body, "note") or ""
    if not 1 <= len(nickname.strip()) <= MAX_NICKNAME:
        _err(400, "bad_request", f"nickname must be 1 to {MAX_NICKNAME} characters.")
    if len(note.strip()) > MAX_NOTE:
        _err(400, "bad_request", f"note up to {MAX_NOTE} characters.")
    try:
        contact = svc.set_contact(pubkey, nickname, note)
    except ValueError as e:
        _err(400, "bad_request", str(e))
    return 200, {"ok": True, "contact": contact, "contacts": svc.list_contacts()}, dict(NO_STORE)


def _requests_route(body: dict) -> tuple:
    """Message requests: accept (the sender becomes a contact), ignore (forget it) or block (mute and forget)."""
    action = body.get("action")
    if action not in ("accept", "ignore", "block"):
        _err(400, "bad_request", "action must be accept, ignore or block.")
    peer = _peer_hex(body.get("peer"))
    if peer is None:
        _err(400, "bad_request", "peer must be 64 lowercase hex characters or an npub.")
    nickname = _str(body, "nickname") or ""
    if len(nickname.strip()) > MAX_NICKNAME:
        _err(400, "bad_request", f"nickname up to {MAX_NICKNAME} characters.")
    svc = service()
    try:
        if action == "accept":
            svc.accept_request(peer, nickname)
        elif action == "ignore":
            svc.ignore_request(peer)
        else:
            svc.block_request(peer)
    except ValueError as e:
        _err(400, "bad_request", str(e))
    return 200, {"ok": True, "threads": svc.list_dm_threads(), "requests": svc.list_requests(),
                 "contacts": svc.list_contacts()}, dict(NO_STORE)


def _card_get() -> tuple:
    svc = service()
    if not _unlocked(svc):
        _err(503, "no_identity", "Create or unlock an identity to show your card.")
    return 200, svc.my_card(), dict(NO_STORE)


def _card_post(body: dict) -> tuple:
    """The owner's contact card: reset it (old cards' hellos land in Requests), read a card, or add its owner."""
    action = body.get("action")
    if action not in ("reset", "read", "add"):
        _err(400, "bad_request", "action must be reset, read or add.")
    svc = service()
    if action == "reset":
        if not _unlocked(svc):
            _err(503, "no_identity", "Create or unlock an identity to show your card.")
        return 200, svc.reset_card(), dict(NO_STORE)
    code = body.get("code")
    if not isinstance(code, str) or not code.strip() or len(code) > 1000:
        _err(400, "invalid_card", "Not a valid contact card.")
    nickname = _str(body, "nickname") or ""
    if len(nickname.strip()) > MAX_NICKNAME:
        _err(400, "bad_request", f"nickname up to {MAX_NICKNAME} characters.")
    hello = body.get("hello", True)
    if not isinstance(hello, bool):
        _err(400, "bad_request", "hello must be true or false.")
    try:
        if action == "read":
            return 200, svc.read_card(code), dict(NO_STORE)
        if hello and not _unlocked(svc):
            _err(503, "no_identity", "Create or unlock an identity to say hello.")
        res = svc.add_contact_card(code, nickname, hello=hello)
    except ValueError as e:
        if str(e) == "not a valid contact card":
            _err(400, "invalid_card", "Not a valid contact card.")
        _err(400, "bad_request", str(e))
    hello_out = dict(res["hello"])
    if "relays" in hello_out:
        hello_out["relays"] = _relay_statuses(hello_out["relays"])[0]
    return 200, {"ok": True, "contact": res["contact"], "hello": hello_out, "contacts": svc.list_contacts()}, \
        dict(NO_STORE)


def _rooms_route(body: dict) -> tuple:
    """The chat list: add, open, close, set notifications, leave, or show a private room's invite code."""
    action = body.get("action")
    if action not in _ROOM_ACTIONS:
        _err(400, "bad_request", f"action must be {', '.join(_ROOM_ACTIONS)}.")
    svc = service()
    try:
        if action == "join_name":
            room = svc.join_named_room(_str(body, "name", required=True))
        elif action == "create_private":
            room = svc.create_private_room(_str(body, "name") or "")
        elif action == "join_invite":
            code = body.get("code")
            if not isinstance(code, str) or not code.strip() or len(code) > 512:
                _err(400, "invalid_invite", "Not a valid room invite code.")
            try:
                room = svc.join_invite(code)
            except ValueError as e:
                if str(e) == "not a valid room invite code":
                    _err(400, "invalid_invite", "Not a valid room invite code.")
                raise
        else:
            if body.get("room_id") in (None, ""):
                _err(400, "room_required", "room_id is required.")
            room_id = _room_id(svc, body.get("room_id"))
            if action == "invite_code":
                return 200, {"code": svc.invite_code(room_id)}, dict(NO_STORE)
            if action == "members":
                return 200, {"ok": True, **svc.room_members(room_id)}, {}
            if action == "remove_member":
                pubkey = _peer_hex(body.get("pubkey"))
                if pubkey is None:
                    _err(400, "bad_request", "pubkey must be 64 lowercase hex characters or an npub.")
                try:
                    res = svc.remove_member(room_id, pubkey)
                except ConnectionError:
                    _err(503, "all_relays_down", "Disconnected from all relays; retrying.")
                return 200, {"ok": True, **res, "rooms": _rooms(svc)}, {}
            if action in ("leave", "leave_delete"):
                if room_id == constants.GLOBAL_CHANNEL_ID:
                    _err(400, "not_removable", "The global room cannot be left; close it instead.")
                res = svc.leave_room(room_id, delete_history=action == "leave_delete")
                return 200, {"ok": True, **res, "rooms": _rooms(svc)}, {}
            if action == "notify":
                value = body.get("notify_closed")
                if value not in ("none", "mentions", "all"):
                    _err(400, "bad_request", "notify_closed must be none, mentions or all.")
                room = svc.set_room_notify(room_id, value)
            else:
                room = svc.set_room_open(room_id, action == "open")
    except ValueError as e:
        _state_error(e)
        _err(400, "bad_request", str(e))
    return 200, {"ok": True, "room": room, "rooms": _rooms(svc)}, {}


def _settings(body: dict) -> tuple:
    changes = dict(body)
    unknown = set(changes) - set(_SETTINGS)
    if unknown:
        _err(400, "invalid_settings", f"Unknown settings: {', '.join(sorted(unknown))}.")
    try:
        service().update_settings(**changes)
    except ValueError as e:
        _err(400, "invalid_settings", str(e))
    return 200, status(), {}


_GET = {"/api/chat/status": None, "/api/chat/feed": None, "/api/chat/dms": None, "/api/chat/contacts": None,
        "/api/chat/mutes": None, "/api/chat/search": None, "/api/chat/export": None, "/api/chat/card": None,
        "/api/chat/outbox": None, "/api/chat/unread": None, "/api/chat/preflight": None, "/api/chat/draft": None}
_POST = {"/api/chat/enable": _enable, "/api/chat/identity": _identity_route, "/api/chat/send": _send,
         "/api/chat/delete": _delete, "/api/chat/mute": _mute, "/api/chat/settings": _settings, "/api/chat/read": _read,
         "/api/chat/contacts": _contacts_post, "/api/chat/rooms": _rooms_route, "/api/chat/requests": _requests_route,
         "/api/chat/card": _card_post, "/api/chat/outbox": _outbox_post, "/api/chat/join": _join,
         "/api/chat/backup": _backup, "/api/chat/draft": _draft_post}
_WHILE_OFF = ("/api/chat/enable", "/api/chat/join", "/api/chat/backup")


def _route(method: str, path: str, query: str, body: bytes | None) -> tuple:
    if path not in _GET and path not in _POST:
        _err(404, "not_found", "Unknown chat route.")
    allowed = [m for m, table in (("GET", _GET), ("POST", _POST)) if path in table]
    if method not in allowed:
        _err(405, "method_not_allowed", f"Use {' or '.join(allowed)}.", {"Allow": ", ".join(allowed)})
    if method == "GET":
        if path == "/api/chat/status":
            return 200, status(), {}
        if path == "/api/chat/preflight":
            svc = service()
            return 200, {"enabled": bool(svc.status()["enabled"]), **preflight(svc.store.dir)}, dict(NO_STORE)
        if not service().status()["enabled"]:
            _err(409, "disabled", "Chat is disabled.")
        q = {k: v[-1] for k, v in urllib.parse.parse_qs(query or "", keep_blank_values=True).items()}
        if path == "/api/chat/feed":
            return _feed(q)
        if path == "/api/chat/contacts":
            return _contacts_get()
        if path == "/api/chat/mutes":
            return _mutes_get()
        if path == "/api/chat/search":
            return _search(q)
        if path == "/api/chat/export":
            return _export(q)
        if path == "/api/chat/card":
            return _card_get()
        if path == "/api/chat/outbox":
            return _outbox_get(q)
        if path == "/api/chat/unread":
            return _unread_get(q)
        if path == "/api/chat/draft":
            return _draft_get(q)
        return _dms()
    try:
        data = json.loads((body or b"{}").decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        _err(400, "bad_request", "Invalid JSON body.")
    if not isinstance(data, dict):
        _err(400, "bad_request", "Request body must be a JSON object.")
    if path not in _WHILE_OFF and not service().status()["enabled"]:
        _err(409, "disabled", "Chat is disabled.")
    return _POST[path](data)


def _place(e: BaseException) -> str:
    """Where in the chat an error happened (file:line of the innermost chat frame). Its text never goes into the log: it may
    quote a message, a name or a key."""
    at, tb = "?", e.__traceback__
    while tb is not None:
        file = Path(tb.tb_frame.f_code.co_filename)
        if file.parent == Path(__file__).parent:
            at = f"{file.name}:{tb.tb_lineno}"
        tb = tb.tb_next
    return at


def handle(method: str, path: str, query: str = "", body: bytes | None = None, log=None) -> tuple[int, dict, dict]:
    """One /api/chat/* request (already checked by server.py) -> (status, JSON object, extra headers)."""
    try:
        return _route(method, path, query, body)
    except ApiError as e:
        return e.status, {**e.extra, "detail": redact(e.detail), "code": e.code}, e.headers
    except RuntimeError:                 # the service was shut down under this request
        return 503, {"detail": "Chat is restarting; try again.", "code": "unavailable"}, {"Retry-After": "1"}
    except Exception as e:  # noqa: BLE001
        if log is not None:
            log(f"chat {method} {path} failed: {type(e).__name__} at {_place(e)}")
        return 500, {"detail": "The chat request failed.", "code": "internal"}, {}
