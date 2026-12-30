"""Unread counts, thread previews and read marks (a part of ChatService).

A read mark is the local arrival number (seq) up to which one room or one direct message thread was seen. It only moves
forward, in one database step, and never past the newest stored message, so a message that comes later is always unread.
Messages of the owner's own keys, the present one and any used here before, are never unread. A muted person leaves no
count and no preview.

Earlier keys are not listed anywhere: they are read off the messages themselves (the owner's side of a direct message
thread, room messages sent from this computer, or acknowledged to it by a relay), so they are forgotten with the last of those
messages and nothing on disk links two keys that the messages do not link already. The limit: a room message written
under an earlier key on another device, with no such trace here, counts like anyone's.

Read marks and mutes: opening a muted person's direct thread shows nothing, so it moves no mark and their messages are
unread again once unmuted. A room has one mark for everyone in it: reading it while someone there is muted also passes
over their hidden messages, and they stay read after the mute ends.
"""

import json
import sqlite3

from . import constants, crypto
from .events import is_hex64

_OWN_AUTHORS = """
    SELECT DISTINCT pubkey FROM events WHERE scope='dm' AND peer != '' AND pubkey != peer
    UNION SELECT DISTINCT pubkey FROM events WHERE scope='room' AND (id IN (SELECT event_id FROM relay_acks)
        OR (outer_id != '' AND outer_id IN (SELECT event_id FROM relay_acks)) OR id IN (SELECT event_id FROM outbox))"""


class UnreadMixin:
    """Needs of the service: store, _state_lock, _pubkey, _own_known, _mutes(), _pubkey_muted(), _visible(), _sql(),
    _notify(), _room_entry() and get_peer_dm_relays()."""

    # ------------------------------------------------------------------ the owner's own keys
    def _own_keys(self) -> list[str]:
        """Every key known as the owner's: the present one, those used since the start, and those the stored messages
        show (read once per start)."""
        with self._state_lock:
            me, known = self._pubkey, self._own_known
        if known is None:
            try:
                found = {r[0] for r in self._sql(_OWN_AUTHORS)}
            except (RuntimeError, sqlite3.Error):
                return [me] if me else []
            with self._state_lock:
                known = self._own_known = (self._own_known or set()) | found
        with self._state_lock:
            return sorted(known | ({me} if me else set()))

    def _remember_own_key(self, *keys: str) -> None:
        """Keys used in this session (memory only)."""
        self._own_keys()
        with self._state_lock:
            if self._own_known is not None:
                self._own_known |= {k for k in keys if k}

    # ------------------------------------------------------------------ unread messages
    def _unread_where(self, scope: str, peer: str) -> tuple[str, list]:
        own = self._own_keys()
        mark = "?" if scope == "room" else "'read_seq:dm:' || e.peer"
        kind = constants.KIND_CHANNEL_MESSAGE if scope == "room" else constants.KIND_DM
        sql = (f"FROM events e LEFT JOIN meta m ON m.key = {mark} WHERE e.scope=? AND e.kind=? AND e.deleted=0 "
               f"AND e.pubkey NOT IN ({','.join('?' * len(own))}) AND e.seq > COALESCE(CAST(m.value AS INTEGER), 0) "
               "AND e.peer " + ("= ?" if peer else "!= ''"))
        return sql, [*([read_key("room", peer)] if scope == "room" else []), scope, kind, *own, *([peer] if peer else [])]

    def _unread_rows(self, scope: str, peer: str = "", containing: str = "") -> list[dict]:
        """Unread messages of others in one room or DM thread (every thread when peer is ""), muted ones left out;
        containing: only those with this text somewhere in their tags."""
        where, args = self._unread_where(scope, peer)
        if containing:
            where, args = where + " AND e.tags_json LIKE ?", [*args, f"%{containing}%"]
        rows = self._sql("SELECT e.id AS id, e.pubkey AS pubkey, e.peer AS peer, e.scope AS scope, e.content AS content, "
                         "e.tags_json AS tags_json " + where, args)
        return self._visible([dict(r) for r in rows])

    def _unread_count(self, scope: str, peer: str = "") -> int:
        if self._mutes():
            return len(self._unread_rows(scope, peer))
        where, args = self._unread_where(scope, peer)
        rows = self._sql("SELECT COUNT(*) " + where, args)
        return int(rows[0][0]) if rows else 0

    def _room_mentions(self, room_id: str) -> int:
        """Unread messages in one room that tag the owner's present key (["p", me, ...])."""
        with self._state_lock:
            me = self._pubkey
        if not is_hex64(me):
            return 0
        n = 0
        for r in self._unread_rows("room", room_id, me):
            try:
                tags = json.loads(r["tags_json"])
            except ValueError:
                continue  # lt-allow: a row without readable tags mentions nobody
            n += isinstance(tags, list) and any(isinstance(t, list) and len(t) >= 2 and t[0] == "p" and t[1] == me
                                                for t in tags)
        return n

    def _room_counts(self, entry: dict, has_key: bool = True) -> tuple[int, int]:
        """(unread, mentions) of one room entry: every unread message while open or closed with "all"; only mentions
        while closed with "mentions"; nothing while closed with "none" or locked."""
        if not has_key:
            return 0, 0
        notify = entry.get("notify_closed", "none")
        try:
            if entry["open"] or notify == "all":
                return self._unread_count("room", entry["id"]), self._room_mentions(entry["id"])
            if notify == "mentions":
                m = self._room_mentions(entry["id"])
                return m, m
        except RuntimeError:
            pass  # lt-allow: the store is closed: the page is going away
        return 0, 0

    def _dm_unread(self) -> int:
        return self._unread_count("dm")

    # ------------------------------------------------------------------ direct message threads
    def list_dm_threads(self) -> list[dict]:
        """[{peer, npub, name, nickname, contact, origin, last_ts, unread, preview, last_mine, has_inbox, muted}],
        newest first. Deleted messages count for nothing: a thread without any other is not listed. A muted person's
        thread stays in the list, last, with no count, time or preview."""
        rows = self._sql("SELECT peer, MAX(created_at) AS last_ts FROM events WHERE scope='dm' AND peer != '' "
                         "AND deleted=0 GROUP BY peer ORDER BY last_ts DESC, peer LIMIT ?", (constants.RETENTION_DM_THREADS,))
        rows = [r for r in rows if is_hex64(r["peer"])]
        peers = [r["peer"] for r in rows]
        profiles = self.store.get_profiles(peers) if peers else {}
        contacts = self.store.get_contacts(peers) if peers else {}
        muted = {m["target"] for m in self._mutes() if m.get("target_type") == "pubkey"}
        own, out = set(self._own_keys()), []
        for r in rows:
            peer = r["peer"]
            hush = peer in muted
            last = [] if hush else self._sql("SELECT pubkey, content FROM events WHERE scope='dm' AND peer=? AND "
                                             "deleted=0 ORDER BY created_at DESC, seq DESC LIMIT 1", (peer,))
            c = contacts.get(peer) or {}
            out.append({"peer": peer, "npub": crypto.nip19_encode("npub", peer),
                        "name": (profiles.get(peer) or {}).get("name", ""), "last_ts": 0 if hush else int(r["last_ts"] or 0),
                        "unread": 0 if hush else self._unread_count("dm", peer),
                        "has_inbox": bool(self.get_peer_dm_relays(peer)), "nickname": c.get("nickname", ""),
                        "contact": bool(c), "origin": c.get("origin", ""),
                        "preview": (last[0]["content"] or "")[:120] if last else "",
                        "last_mine": bool(last) and last[0]["pubkey"] in own, "muted": hush})
        return sorted(out, key=lambda t: t["muted"])

    # ------------------------------------------------------------------ read marks
    def mark_read(self, scope: str, peer: str = "", seq: int | None = None) -> dict:
        """Move the read mark of a room (peer = room id, default the global room) or of one DM thread forward (to seq,
        default the newest row; never past the newest row). A muted person's thread keeps its mark: nothing of it was
        shown. -> {scope, peer, seq: the mark now}."""
        self._check_open()
        if scope == "room":
            peer = peer or constants.GLOBAL_CHANNEL_ID
            if not is_hex64(peer):
                raise ValueError("room_id must be 64 lowercase hex characters")
            if self._room_entry(peer) is None:
                raise ValueError("unknown room")
        elif scope == "dm":
            if not is_hex64(peer):
                raise ValueError("peer must be 64 lowercase hex characters")
        else:
            raise ValueError("scope must be room or dm")
        if seq is not None and (not isinstance(seq, int) or isinstance(seq, bool) or seq < 0):
            raise ValueError("seq must be a non-negative integer")
        if scope == "dm" and self._pubkey_muted(peer):
            seq = 0
        new = self.store.advance_read(read_key(scope, peer), scope, peer, seq)
        self._notify()
        return {"scope": scope, "peer": peer, "seq": new}


def read_key(scope: str, peer: str) -> str:
    """The meta key of a read mark."""
    if scope == "dm":
        return f"read_seq:dm:{peer}"
    return "read_seq:room" if peer == constants.GLOBAL_CHANNEL_ID else f"read_seq:room:{peer}"
