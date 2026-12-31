"""In-process fake Nostr relay for offline tests (ws://127.0.0.1 on a free port, websockets sync server).

Supports REQ / CLOSE / EVENT / OK / EOSE / CLOSED / NOTICE, NIP-42 challenges with optional `auth-required:`
enforcement ("read", "write", "both", or "always-write" = refuse writes even after AUTH; or `auth_read_kinds`, a
set of kinds whose REQ needs AUTH while other kinds are served openly, like relay.nostr.com), at most `max_limit` stored
events per REQ (the newest ones, as real relays answer; None: all of them, whatever the filter's limit), scripted OK answers
(`ok_policy(event) -> (ok, message)`, or None for no answer), `send_eose=False` (never ends a backfill), injection of arbitrary events or raw frames, and
forced client disconnects (`drop_clients()`).

    relay = FakeRelay(auth_required="read").start()
    ... relay.url ...
    relay.stop()
"""

import json
import secrets
import sys
import threading
from pathlib import Path

_TERMINAL = Path(__file__).resolve().parents[2] / "terminal"
if str(_TERMINAL) not in sys.path:
    sys.path.insert(0, str(_TERMINAL))

from websockets.exceptions import ConnectionClosed  # noqa: E402
from websockets.sync.server import serve  # noqa: E402

from chat import events as E  # noqa: E402

AUTH_MSG = "auth-required: this relay requires authentication"


def matches(filt: dict, ev: dict) -> bool:
    """NIP-01 filter match (ids, authors, kinds, since, until, #<letter>)."""
    if not isinstance(filt, dict) or not isinstance(ev, dict):
        return False
    if "ids" in filt and ev.get("id") not in filt["ids"]:
        return False
    if "authors" in filt and ev.get("pubkey") not in filt["authors"]:
        return False
    if "kinds" in filt and ev.get("kind") not in filt["kinds"]:
        return False
    ts = ev.get("created_at")
    if "since" in filt and not (isinstance(ts, int) and ts >= filt["since"]):
        return False
    if "until" in filt and not (isinstance(ts, int) and ts <= filt["until"]):
        return False
    for key, wanted in filt.items():
        if key.startswith("#") and len(key) == 2:
            values = {t[1] for t in ev.get("tags", []) if isinstance(t, list) and len(t) >= 2 and t[0] == key[1]}
            if not values & set(wanted):
                return False
    return True


class _Client:
    def __init__(self, conn):
        self.conn = conn
        self.subs: dict[str, list] = {}
        self.challenge: str | None = None
        self.authed: str | None = None
        self.send_lock = threading.Lock()


class FakeRelay:
    def __init__(self, *, auth_required: str | None = None, send_challenge: bool = True, ok_policy=None,
                 verify: bool = True, auth_msg: str = AUTH_MSG, auth_read_kinds: set[int] | None = None,
                 send_eose: bool = True, max_limit: int | None = None):
        if auth_required not in (None, "read", "write", "both", "always-write"):
            raise ValueError("auth_required: None, read, write, both or always-write")
        self.auth_required = auth_required
        self.send_challenge = send_challenge
        self.ok_policy = ok_policy
        self.verify = verify
        self.send_eose = send_eose
        self.max_limit = max_limit
        self.auth_msg = auth_msg
        self.auth_read_kinds = set(auth_read_kinds or ())
        self.lock = threading.Lock()
        self.events: list[dict] = []          # stored (accepted or added) events
        self.reqs: list[tuple] = []           # (sub_id, [filters]) of every REQ served
        self.closes: list[str] = []           # sub_id of every CLOSE received
        self.auth_events: list[dict] = []     # every AUTH event received
        self.received_events: list[dict] = []  # every EVENT received (accepted or not)
        self.log: list[tuple] = []            # ("in" | "out", message type) in order
        self._challenges: list[str] = []
        self._clients: dict = {}
        self._connections = 0
        self._server = None
        self._thread = None
        self.url = ""

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> "FakeRelay":
        self._server = serve(self._handler, "127.0.0.1", 0, compression=None, max_size=2 ** 20)
        port = self._server.socket.getsockname()[1]
        self.url = f"ws://127.0.0.1:{port}"
        self._thread = threading.Thread(target=self._server.serve_forever, name="fake-relay", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server = None
        if self._thread is not None:
            self._thread.join(3)
            self._thread = None

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()

    # ------------------------------------------------------------------ inspection
    def connection_count(self) -> int:
        with self.lock:
            return self._connections

    def published_ids(self) -> list[str]:
        with self.lock:
            return [e.get("id") for e in self.received_events if isinstance(e, dict)]

    def challenges_sent(self) -> int:
        with self.lock:
            return len(self._challenges)

    def challenge_values(self) -> list[str]:
        with self.lock:
            return list(self._challenges)

    def log_kinds(self) -> list[tuple]:
        with self.lock:
            return list(self.log)

    def live_subs(self) -> set:
        """Subscription ids open right now, over every connected client."""
        with self.lock:
            return {sid for c in self._clients.values() for sid in c.subs}

    def client_count(self) -> int:
        with self.lock:
            return len(self._clients)

    # ------------------------------------------------------------------ driving
    def add_event(self, ev: dict, stored=None) -> None:
        """Store an event, call stored(), and send it to every matching live subscription."""
        with self.lock:
            self.events.append(ev)
            targets = [(c, sid) for c in self._clients.values() for sid, filters in c.subs.items()
                       if any(matches(f, ev) for f in filters)]
        if stored:
            stored()
        for c, sid in targets:
            self._send(c, ["EVENT", sid, ev])

    def inject(self, ev) -> None:
        """Send an event (valid or not, matching or not) on every open subscription, without storing it."""
        with self.lock:
            targets = [(c, sid) for c in self._clients.values() for sid in c.subs]
        for c, sid in targets:
            self._send(c, ["EVENT", sid, ev])

    def push_raw(self, text: str) -> None:
        with self.lock:
            clients = list(self._clients.values())
        for c in clients:
            self._send(c, text)

    def notice(self, message: str) -> None:
        with self.lock:
            clients = list(self._clients.values())
        for c in clients:
            self._send(c, ["NOTICE", message])

    def drop_clients(self) -> None:
        """Close every client connection (the clients are expected to reconnect)."""
        with self.lock:
            clients = list(self._clients.values())
        for c in clients:
            try:
                c.conn.close(code=1012, reason="restart")
            except Exception:
                pass

    # ------------------------------------------------------------------ server side
    def _send(self, client: _Client, msg) -> None:
        text = msg if isinstance(msg, str) else json.dumps(msg, ensure_ascii=False, separators=(",", ":"))
        try:
            with client.send_lock:
                client.conn.send(text)
        except (ConnectionClosed, OSError, RuntimeError):
            return
        if isinstance(msg, list) and msg:
            with self.lock:
                self.log.append(("out", msg[0]))

    def _handler(self, conn) -> None:
        client = _Client(conn)
        with self.lock:
            self._clients[id(client)] = client
            self._connections += 1
        try:
            if self.send_challenge:
                client.challenge = secrets.token_hex(16)
                with self.lock:
                    self._challenges.append(client.challenge)
                self._send(client, ["AUTH", client.challenge])
            for raw in conn:
                self._on_message(client, raw)
        except ConnectionClosed:
            pass
        finally:
            with self.lock:
                self._clients.pop(id(client), None)

    def _on_message(self, client: _Client, raw) -> None:
        try:
            msg = json.loads(raw)
        except ValueError:
            self._send(client, ["NOTICE", "invalid: not JSON"])
            return
        if not isinstance(msg, list) or not msg or not isinstance(msg[0], str):
            self._send(client, ["NOTICE", "invalid: not a message"])
            return
        typ = msg[0]
        with self.lock:
            self.log.append(("in", typ))
        if typ == "REQ" and len(msg) >= 2:
            sub_id, filters = msg[1], msg[2:]
            gated = any(isinstance(f, dict) and set(f.get("kinds") or ()) & self.auth_read_kinds for f in filters)
            if (self.auth_required in ("read", "both") or gated) and not client.authed:
                self._send(client, ["CLOSED", sub_id, self.auth_msg])
                return
            with self.lock:
                client.subs[sub_id] = filters
                self.reqs.append((sub_id, filters))
                stored = sorted((e for e in self.events if any(matches(f, e) for f in filters)),
                                key=lambda e: e.get("created_at", 0), reverse=True)
            if self.max_limit is not None:
                stored = stored[:min([self.max_limit] + [f["limit"] for f in filters if "limit" in f])]
            for ev in stored:
                self._send(client, ["EVENT", sub_id, ev])
            if self.send_eose:
                self._send(client, ["EOSE", sub_id])
        elif typ == "CLOSE" and len(msg) >= 2:
            with self.lock:
                client.subs.pop(msg[1], None)
                self.closes.append(msg[1])
        elif typ == "EVENT" and len(msg) >= 2 and isinstance(msg[1], dict):
            ev = msg[1]
            with self.lock:
                self.received_events.append(ev)
            eid = ev.get("id", "")
            needs_auth = (self.auth_required == "always-write"
                          or (self.auth_required in ("write", "both") and not client.authed))
            if needs_auth:
                self._send(client, ["OK", eid, False, self.auth_msg])
                return
            if self.verify and not E.validate_event(ev, check_content_limit=False)[0]:
                self._send(client, ["OK", eid, False, "invalid: bad event"])
                return
            answer = self.ok_policy(ev) if self.ok_policy else (True, "")
            if answer is None:
                return
            ok, message = answer
            answer = lambda: self._send(client, ["OK", eid, bool(ok), message])  # noqa: E731
            if ok:
                self.add_event(ev, answer)      # stored before it says so: who hears OK finds the event
            else:
                answer()
        elif typ == "AUTH" and len(msg) >= 2 and isinstance(msg[1], dict):
            ev = msg[1]
            with self.lock:
                self.auth_events.append(ev)
            tags = {t[0]: t[1] for t in ev.get("tags", []) if isinstance(t, list) and len(t) >= 2}
            good = (E.validate_event(ev)[0] and ev.get("kind") == 22242 and client.challenge is not None
                    and tags.get("challenge") == client.challenge and tags.get("relay"))
            if good:
                client.authed = ev["pubkey"]
            self._send(client, ["OK", ev.get("id", ""), bool(good), "" if good else "auth-required: bad AUTH"])
        else:
            self._send(client, ["NOTICE", f"unsupported: {typ}"])
