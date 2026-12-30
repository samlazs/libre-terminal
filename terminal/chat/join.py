"""Turning the chat on in two steps (a part of ChatService): what joining would do, then the join itself.

preflight() only reads: it opens no connection, starts nothing and writes nothing, not even the chat folder.

join() opens (or, when asked to, creates) the identity and then connects, under a name the page chose (join_id). A cancel with
the same name wins whenever it comes: before the join it refuses it, during it the join connects to nothing, after it the
chat goes off again, unless something else turned it on or joined meanwhile. A key that was created stays saved: it is the
user's, and the answer names it.
"""

import json
import threading
from collections import OrderedDict

from .store import SETTINGS_FILE, ChatStore, IdentityDamaged, sanitize_settings

CANCELLED_KEPT = 256


class JoinRefused(ValueError):
    """The join did not happen: code no_identity | identity_foreign | passphrase_needed |
    join_cancelled. created: the public key of an
    identity this join had already saved."""

    def __init__(self, code: str, text: str, created: str = ""):
        super().__init__(text)
        self.code, self.created = code, created


def _cancelled(created: str = "") -> JoinRefused:
    return JoinRefused("join_cancelled", "Joining was cancelled; the chat stays off.", created)


def preflight(chat_dir=None) -> dict:
    """{identity: {state, format}, room_relays, dm_relays, rooms: [{id, kind, name, open, notify_closed}], dms_open,
    dms_notify_closed}. state: "none" (a join creates a key) | "ready" (opens without a passphrase) | "passphrase" |
    "damaged" | "foreign" (made on Windows, opens only there) | "busy" (in use by another program). room_relays and
    dm_relays: the servers a join would contact."""
    store = ChatStore(chat_dir)
    try:
        raw = json.loads((store.dir / SETTINGS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}                            # no settings yet, or unreadable ones: a join starts with the defaults too
    s = sanitize_settings(raw)
    dms = s["dms_open"] or s["dms_notify_closed"] != "none"
    active = any((r["open"] or r["notify_closed"] != "none") and not r.get("moved_to") for r in s["rooms"])
    return {"identity": {"state": store.identity_state(), "format": store.identity_format() or ""},
            "room_relays": list(s["relays"]) if active or dms else [], "dm_relays": list(s["dm_relays"]) if dms else [],
            "rooms": [{k: r[k] for k in ("id", "kind", "name", "open", "notify_closed")} for r in s["rooms"]],
            "dms_open": s["dms_open"], "dms_notify_closed": s["dms_notify_closed"]}


class JoinMixin:
    """Needs of the service: store, _state_lock, _pool, _start_pool(), _stop_pool(), generate_identity(),
    _emit_secret(), _set_identity(), _unlocked_sk(), check_name(), update_profile(), _identity_info() and _hook()."""

    def _init_join(self) -> None:
        self._join_run = threading.Lock()       # one join at a time
        self._join_lock = threading.RLock()     # taken before every other lock
        self._join_no: OrderedDict = OrderedDict()      # cancelled names
        self._join_on = ""                      # the join that turned the chat on, while nothing else wanted it on

    def _refuse_join(self, join_id: str) -> None:
        """Caller holds _join_lock."""
        self._join_no[join_id] = True
        while len(self._join_no) > CANCELLED_KEPT:
            self._join_no.popitem(last=False)

    def _join_ended(self, off: bool) -> None:
        """The chat was turned on or off by something else."""
        with self._join_lock:
            if off and self._join_on:
                self._refuse_join(self._join_on)        # the same request again must not turn it on once more
            self._join_on = ""

    def join(self, join_id: str, passphrase: str | None = None, *, name: str | None = None, create: bool = False) -> dict:
        """-> {join_id, created (an identity was made), turned_on}. JoinRefused, IdentityDamaged, IdentityExists, a
        ValueError for a wrong passphrase or an unusable name; after each of them the chat is as before."""
        self._check_open()
        if name is not None:
            self.check_name(name)
        with self._join_run:
            with self._join_lock:
                if join_id in self._join_no:
                    raise _cancelled()
            sk, created = None, ""
            if self._unlocked_sk() is None:
                state = self.store.identity_state()
                if state == "foreign":
                    raise JoinRefused("identity_foreign", "This folder holds an identity made on Windows; it opens only there.")
                if state == "none":
                    if not create:
                        raise JoinRefused("no_identity", "There is no identity yet.")
                    if not passphrase and self.store.needs_passphrase():
                        raise JoinRefused("passphrase_needed", "Choose a passphrase for the new identity.")
                    created = self.generate_identity(passphrase or None)["pubkey"]
                elif state == "damaged":
                    raise IdentityDamaged()
                elif state == "passphrase" and not passphrase:
                    raise JoinRefused("passphrase_needed", "Enter the passphrase of the saved identity.")
                else:
                    sk = self.store.load_identity(passphrase or None)
                    if sk is None:
                        raise JoinRefused("no_identity", "There is no identity that opens on this computer.")
            self._hook("join", join_id)
            with self._join_lock:
                if join_id in self._join_no:
                    raise _cancelled(created)
                if sk is not None:
                    self._emit_secret(sk)
                    self._set_identity(sk)
                if name is not None:
                    self.update_profile(name)
                with self._state_lock:
                    turned_on = self._pool is None
                    self._start_pool()
                if turned_on:
                    self._join_on = join_id
                elif self._join_on != join_id:
                    self._join_on = ""                  # two joins want it on: cancelling one is not enough
        self._notify()
        return {"join_id": join_id, "created": bool(created), "turned_on": turned_on}

    def cancel_join(self, join_id: str) -> dict:
        """-> {join_id, cancelled, turned_off (the join had already connected)}. Never waits for a running join."""
        self._check_open()
        with self._join_lock:
            self._refuse_join(join_id)
            undo = bool(join_id) and self._join_on == join_id
            if undo:
                self._join_on = ""
                self._stop_pool()
        self._notify()
        return {"join_id": join_id, "cancelled": True, "turned_off": undo}
