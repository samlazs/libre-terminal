"""What became of each message the owner sent (a part of ChatService; two tables in chat.db).

A message is signed and wrapped once and stored with its text before anything leaves the computer. Before a relay gets it,
that relay is marked as asked; its answer is written down as it arrives. So whenever the program stops, the state read
from the tables is true:

  waiting   no relay was asked: nobody has it. It goes out only when the user says so (never after a reconnect)
  accepted  a relay said yes, or sent the message back
  refused   every relay that was asked said no
  unknown   a relay was asked and has not answered: it may or may not have arrived

Sending again hands out the same signed event, which relays and readers keep once, so it can never appear twice. That works
for RETRY_SEC; later readers that come back would no longer see it, and it is refused as too old. A message nobody has
(waiting, refused) can be taken back without a trace.

client_id is the page's own name for one message. It is bound to the identity, the kind of chat, the chat and the content,
in the same transaction that stores the message and before anything leaves the computer: used with anything else it is
refused. Of two programs that send under one client_id at the same moment only the first makes and sends the message; the other
waits for what became of it and answers the same (_other_was_first). The same words twice under two names are two messages:
the later one gets the next free second. A message sent without a client_id gets a name of its own and is refused while no
relay is connected.

For a private message the state is that of the recipient's copy; the copy for the owner's other devices is not followed.
"""

import hashlib
import json
import re
import sqlite3
import threading
import time
from contextlib import contextmanager

from . import constants

RETRY_SEC = constants.RESUME_OVERLAP_SEC
FRESH_SEC = 60                                            # how far the time of a message may be moved to make it a new one
SHOWN = 200                                               # messages listed at once
CLIENT_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")

SCHEMA = """
CREATE TABLE IF NOT EXISTS outbox (
    client_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL UNIQUE,
    outer_id TEXT NOT NULL UNIQUE,
    digest TEXT NOT NULL,
    wraps_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outbox_relays (
    outer_id TEXT NOT NULL,
    relay_url TEXT NOT NULL,
    asked INTEGER NOT NULL DEFAULT 0,
    refused INTEGER NOT NULL DEFAULT 0,
    accepted INTEGER NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (outer_id, relay_url)
);
"""
# rows of messages that are gone from the store (retention, a room left with its history)
PURGE = ("DELETE FROM outbox WHERE event_id NOT IN (SELECT id FROM events)",
         "DELETE FROM outbox_relays WHERE outer_id NOT IN (SELECT outer_id FROM outbox)")
_SELECT = ("SELECT o.*, e.pubkey, e.scope, e.peer, e.created_at, e.deleted, e.seq, e.raw_json FROM outbox o "
           "JOIN events e ON e.id = o.event_id ")


class SendRefused(ValueError):
    """This message is not sent; nothing was changed."""

    code = "client_id_mismatch"
    text = "This message name belongs to another message, chat or identity. Nothing was sent."

    def __init__(self):
        super().__init__(self.text)


class OtherIdentity(SendRefused):
    code = "other_identity"
    text = "This was written under another identity. Nothing was sent; switch back, or write it again."


class TooOld(SendRefused):
    code = "too_old"
    text = "This message is too old to be sent again: people who come back would miss it. Send it as a new one."


class MessageGone(SendRefused):
    code = "message_gone"
    text = "This message was deleted; it is not sent again."


class NotTakenBack(SendRefused):
    code = "may_have_arrived"
    text = "A relay was asked to deliver this message, so it may have arrived. Delete it instead."


def _kind(row: dict) -> str:
    return "room" if row["scope"] == "room" else "dm"


def digest(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=True, separators=(",", ":")).encode("ascii")).hexdigest()


def state_of(relays: list[dict]) -> str:
    """The state of a message from its rows in outbox_relays."""
    asked = [r for r in relays if r["asked"] > 0]
    if any(r["accepted"] for r in relays):
        return "accepted"
    if not asked:
        return "waiting"
    return "refused" if all(r["refused"] >= r["asked"] for r in asked) else "unknown"


def relay_answer(r: dict) -> dict:
    word = "ok" if r["accepted"] else "rejected" if 0 < r["asked"] <= r["refused"] else "pending"
    return {"status": word, "message": "" if word == "pending" else r["message"]}


class Outbox:
    """The two tables. Every method is one step; the store's lock is held for that step only."""

    def __init__(self, store):
        self._store = store

    @contextmanager
    def _step(self, *, to_disk: bool = False):
        """One transaction. to_disk: it is on the disk itself before this returns, not only with the system."""
        with self._store._lock:
            db = self._store._db()
            if to_disk:
                db.execute("PRAGMA synchronous=FULL")
            try:
                with db:
                    yield db
            finally:
                if to_disk:
                    db.execute("PRAGMA synchronous=NORMAL")

    def _rows(self, where: str, args=()) -> list[dict]:
        with self._store._lock:
            if not self._store._db_exists():
                return []
            db = self._store._db()
            out = [dict(r) for r in db.execute(_SELECT + where, args).fetchall()]
            for row in out:
                row["relays"] = [dict(r) for r in db.execute("SELECT * FROM outbox_relays WHERE outer_id=? ORDER BY relay_url",
                                                             (row["outer_id"],))]
                row["state"] = state_of(row["relays"])
            return out

    def get(self, client_id: str = "", *, event_id: str = "") -> dict | None:
        rows = self._rows("WHERE o.client_id=?", (client_id,)) if client_id else self._rows("WHERE o.event_id=?", (event_id,))
        return rows[0] if rows else None

    def unsettled(self, pubkey: str) -> list[dict]:
        """The messages of this identity that no relay accepted, newest first; deleted ones left out."""
        return self._rows("WHERE e.pubkey=? AND e.deleted=0 AND NOT EXISTS (SELECT 1 FROM outbox_relays r WHERE "
                          "r.outer_id=o.outer_id AND r.accepted) ORDER BY e.seq DESC LIMIT ?", (pubkey, SHOWN))

    @staticmethod
    def entry(client_id: str, event_id: str, outer_id: str, content_digest: str, wraps: list):
        """What insert_event(also=...) runs, so that a message and its outbox row are stored together or not at all."""
        row = (client_id, event_id, outer_id, content_digest, json.dumps(wraps, ensure_ascii=False, separators=(",", ":")))
        return lambda db: db.execute("INSERT INTO outbox (client_id, event_id, outer_id, digest, wraps_json) "
                                     "VALUES (?,?,?,?,?)", row)

    def asked(self, url: str, outer_id: str) -> None:
        with self._step(to_disk=True) as db:
            db.execute("INSERT INTO outbox_relays (outer_id, relay_url, asked) VALUES (?,?,1) "
                       "ON CONFLICT(outer_id, relay_url) DO UPDATE SET asked=asked+1", (outer_id, url))

    def unsent(self, url: str, outer_id: str) -> None:
        """Asked too early: the event never left this computer."""
        with self._step() as db:
            db.execute("UPDATE outbox_relays SET asked=MAX(asked-1, 0) WHERE outer_id=? AND relay_url=?", (outer_id, url))

    def answered(self, url: str, outer_id: str, ok: bool, message: str) -> bool:
        """A relay's answer to a message it was asked to take. -> True when that was one of these."""
        change = "accepted=1" if ok else "refused=MIN(refused+1, asked)"
        with self._step() as db:
            hit = db.execute(f"UPDATE outbox_relays SET {change}, message=? WHERE outer_id=? AND relay_url=?",
                             (str(message or "")[:200], outer_id, url)).rowcount > 0
            if hit and ok:
                db.execute("UPDATE outbox SET wraps_json='' WHERE outer_id=?", (outer_id,))
            return hit

    def expects(self, url: str, outer_id: str) -> bool:
        with self._store._lock:
            return self._store._db().execute("SELECT 1 FROM outbox_relays WHERE outer_id=? AND relay_url=? AND accepted=0 "
                                             "AND asked > refused", (outer_id, url)).fetchone() is not None

    def came_back(self, url: str, outer_id: str, event_id: str = "") -> bool:
        """A relay delivered this message to us: it has it. -> True when that settled a message."""
        with self._store._lock:
            r = self._store._db().execute("SELECT outer_id FROM outbox WHERE (outer_id=? OR event_id=?) AND wraps_json != ''",
                                          (outer_id, event_id)).fetchone()
        if r is None:
            return False
        with self._step() as db:
            db.execute("INSERT INTO outbox_relays (outer_id, relay_url, accepted) VALUES (?,?,1) "
                       "ON CONFLICT(outer_id, relay_url) DO UPDATE SET accepted=1", (r[0], url))
            db.execute("UPDATE outbox SET wraps_json='' WHERE outer_id=?", (r[0],))
        return True

    def take_back(self, client_id: str) -> bool:
        """Forget a message nobody has, text included. -> False when a relay may have it (looked at in the same step)."""
        with self._step() as db:
            r = db.execute("SELECT event_id, outer_id FROM outbox WHERE client_id=?", (client_id,)).fetchone()
            if r is None:
                return False
            relays = [dict(x) for x in db.execute("SELECT * FROM outbox_relays WHERE outer_id=?", (r["outer_id"],))]
            if state_of(relays) not in ("waiting", "refused"):
                return False
            db.execute("DELETE FROM events WHERE id=?", (r["event_id"],))
            db.execute("DELETE FROM relay_acks WHERE event_id IN (?,?)", (r["event_id"], r["outer_id"]))
            for sql in PURGE:
                db.execute(sql)
            return True


class SendMixin:
    """Needs of the service: store, outbox, _state_lock, _sk, _pubkey, _pool, _check_open(), _notify(), _publish(),
    _publish_to(), _sendable_room(), _dm_targets(), relay_health()."""

    def _init_outbox(self) -> None:
        self.outbox = Outbox(self.store)
        self._sends = threading.Condition()
        self._sending: set = set()                        # client ids being sent right now

    # ------------------------------------------------------------------ what the relay connections report
    def _ask(self, url: str, outer_id: str) -> bool:
        """Mark a relay as asked. False when that could not be saved: then the relay does not get the message."""
        try:
            self.outbox.asked(url, outer_id)
            return True
        except (RuntimeError, OSError, sqlite3.Error):
            self.errors += 1
            return False

    def _on_answer(self, url: str, eid: str, ok: bool, message: str) -> None:
        try:
            if self.outbox.answered(url, eid, ok, message):
                self._notify()
        except (RuntimeError, OSError, sqlite3.Error):
            self.errors += 1                              # the state stays "unknown", which is true

    def _on_unsent(self, url: str, eid: str) -> None:
        try:
            self.outbox.unsent(url, eid)
        except (RuntimeError, OSError, sqlite3.Error):
            self.errors += 1                              # the state stays "unknown": more careful than needed

    def _expects(self, url: str, eid: str) -> bool:
        try:
            return self.outbox.expects(url, eid)
        except (RuntimeError, OSError, sqlite3.Error):
            return False

    def _came_back(self, url: str, outer_id: str, event_id: str = "") -> None:
        if self.outbox.came_back(url, outer_id, event_id):
            self._notify()

    # ------------------------------------------------------------------ sending
    def _signer(self, identity: str | None = None) -> tuple[bytes, str]:
        """(secret key, public key) as they belong together; identity: the key the message was written under."""
        with self._state_lock:
            sk, me = self._sk, self._pubkey
        if sk is None:
            raise ValueError("no unlocked identity")
        if identity is not None and identity != me:
            raise OtherIdentity()
        return sk, me

    @contextmanager
    def _one_send(self, client_id: str | None):
        """Two requests with one client_id (a double click, two windows) go one after the other."""
        if client_id is None:
            yield
            return
        if not isinstance(client_id, str) or not CLIENT_ID.fullmatch(client_id):
            raise ValueError("client_id must be 8 to 64 letters, digits, - or _")
        with self._sends:
            while client_id in self._sending:
                self._sends.wait()
            self._sending.add(client_id)
        try:
            yield
        finally:
            with self._sends:
                self._sending.discard(client_id)
                self._sends.notify_all()

    def _online(self) -> bool:
        return any(h["connected"] for h in self.relay_health())

    def _known_send(self, client_id: str | None, me: str, kind: str, peer: str, content_digest: str) -> dict | None:
        """The message this client_id names, or None. SendRefused when it names another one. kind: "room" | "dm"."""
        row = self.outbox.get(client_id) if client_id else None
        if row is not None and (row["pubkey"], _kind(row), row["peer"], row["digest"]) != (me, kind, peer, content_digest):
            raise SendRefused()
        return row

    def _other_was_first(self, client_id: str | None, me: str, kind: str, peer: str, content_digest: str) -> dict | None:
        """This message could not be filed: another program did it a moment ago. Its answer, as soon as the relays have settled it
        there; nothing is sent from here. None: only the second is taken, by another message with the same words."""
        deadline = time.monotonic() + constants.PUBLISH_WAIT_SEC + 1
        while (row := self._known_send(client_id, me, kind, peer, content_digest)) is not None:
            if row["state"] in ("accepted", "refused") or time.monotonic() >= deadline or self._stop.is_set():
                info = self._send_info(row)
                return {**info, "event": json.loads(row["raw_json"]), "outer": None, "send": info}
            time.sleep(0.05)
        return None

    def _file_send(self, client_id: str | None, ev: dict, outer: dict, content_digest: str, wraps: list, **where) -> int | None:
        """Store a message together with its outbox row. -> its seq."""
        name = client_id or "auto-" + ev["id"][:32]
        return self.store.insert_event(ev, also=self.outbox.entry(name, ev["id"], outer["id"], content_digest, wraps), **where)

    def _send_info(self, row: dict) -> dict:
        """What the page shows of one message."""
        left = row["created_at"] + RETRY_SEC - int(self._clock())
        open_ = row["state"] != "accepted" and not row["deleted"]
        return {"client_id": row["client_id"], "id": row["event_id"], "seq": row["seq"],
                "scope": _kind(row), "peer": row["peer"], "created_at": row["created_at"],
                "control": row["scope"] == "dmctl", "state": row["state"], "can_retry": open_ and left >= 0,
                "too_old": open_ and left < 0,
                "can_take_back": open_ and row["state"] in ("waiting", "refused") and row["scope"] != "dmctl",
                "relays": {r["relay_url"]: relay_answer(r) for r in row["relays"]}}

    def send_state(self, *, client_id: str = "", event_id: str = "") -> dict | None:
        """The state of one message; None when it was not sent from here (or by an earlier version)."""
        row = self.outbox.get(client_id, event_id=event_id)
        return self._send_info(row) if row else None

    def unsettled_sends(self) -> list[dict]:
        with self._state_lock:
            me = self._pubkey
        return [self._send_info(r) for r in self.outbox.unsettled(me)] if me else []

    def _send_again(self, row: dict) -> dict:
        """Hand the same signed event out once more, unless it arrived, is too old, or no relay is connected."""
        if row["deleted"]:
            raise MessageGone()
        if row["state"] != "accepted":
            if int(self._clock()) > row["created_at"] + RETRY_SEC:
                raise TooOld()
            if self._online():
                self._hand_out(row["scope"], row["peer"], json.loads(row["wraps_json"]))
                row = self.outbox.get(row["client_id"]) or row
        info = self._send_info(row)
        return {**info, "event": json.loads(row["raw_json"]), "outer": None, "send": info}

    def _hand_out(self, scope: str, peer: str, wraps: list) -> dict:
        """Give the wraps of one message to the relays. -> the relays' answers to the one that counts."""
        if scope == "room":
            return self._publish(wraps[0], before=self._ask)
        targets, own, _ = self._dm_targets(peer)
        acks = self._publish_to(wraps[0], targets, before=self._ask)
        self._publish_to(wraps[1], own)
        return acks

    def retry_send(self, client_id: str) -> dict:
        """The user sends a message again that no relay accepted."""
        self._check_open()
        with self._one_send(client_id):
            _, me = self._signer()
            row = self.outbox.get(client_id)
            if row is None:
                raise ValueError("unknown message")
            if row["pubkey"] != me:
                raise OtherIdentity()
            with self._state_lock:
                if self._pool is None:
                    raise ValueError("chat is not enabled")
                if row["scope"] != "room" and not self._settings["dms_open"]:
                    raise ValueError("direct messages are closed")
            if row["scope"] == "room":
                self._sendable_room(row["peer"])
            return self._send_again(row)

    def take_back(self, client_id: str) -> dict:
        """Remove a message no relay has, as if it was never written."""
        self._check_open()
        with self._one_send(client_id):
            _, me = self._signer()
            row = self.outbox.get(client_id)
            if row is None:
                raise ValueError("unknown message")
            if row["pubkey"] != me:
                raise OtherIdentity()
            if row["scope"] == "dmctl" or not self.outbox.take_back(client_id):
                raise NotTakenBack()
        self._notify()
        return {"client_id": client_id, "id": row["event_id"], "taken_back": True}


def fresh(build, exists, now: float | None = None):
    """build(created_at) for the first second whose event is not stored yet: the same words twice are two messages."""
    at = int(time.time() if now is None else now)
    for n in range(FRESH_SEC):
        made = build(at + n)
        if not exists(made["id"]):
            return made
    raise ValueError("the same message was sent many times just now; wait a moment")
