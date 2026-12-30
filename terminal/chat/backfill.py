"""Fetching what was missed (a part of ChatService): every message since the last visit, or the relay's place is kept.

A relay answers a subscription with at most REQ_LIMIT stored messages, the newest ones, and many relays with fewer. So
after a longer absence one answer is not all. While a relay's cursor (the time up to which everything of a chat was read
from it) lies before the oldest message of an answer, the messages before that one are asked for, page by page, each page
on a subscription of its own that ends with its answer. One page at a time per relay.

The cursor moves only once nothing older is left. Whatever happens before (the connection ends, the relay refuses a page,
a message cannot be stored), it stays, and the next connection starts from the same place. A chat read from a relay for the
first time has no cursor: it starts with the newest messages.

When a page is the last one: it is empty, it reaches back to the cursor, or it holds only the second it was asked up to
although the relay has given longer answers (a merely short page proves nothing: some relays cut by size).

Limits: more messages within one second than the relay answers at once cannot be told apart by time, the rest of that
second is not seen. After BACKFILL_MAX_EVENTS messages, or when a relay does not do what a page asks, the rest is given up,
the cursor moves on and history_state() says "partial".
"""

import secrets
import threading
import time

from . import constants

PAGE_PREFIX = "pg-"
PAGE_WAIT_SEC = 30.0                    # a page without an end is given up when the next one is due
BACKFILL_MAX_EVENTS = 20000             # far more than any chat keeps (constants.RETENTION_*)


class BackfillMixin:
    """Needs of the service: store, _sub_lock, _sub_state, _pool, _write_lock, _hook(), _sub_live(), _notify().

    _sub_state: {(relay_url, sub_id): state}. State of a subscription: eose, closed, max_seen (newest message so far),
    backfill (frames before the end of the answer), since (where it started; None the first time), filter, oldest,
    biggest (longest answer), fetched, paging (older pages are due), stalled (a page got no answer: nothing more until
    the next connection), partial, hold (a message could not be stored). A page has parent (the subscription it belongs to) and until."""

    def _init_backfill(self) -> None:
        self._sub_lock = threading.Lock()
        self._sub_state: dict = {}
        self._page_due: dict = {}               # relay_url -> [(sub_id, until)]
        self._page_now: dict = {}               # relay_url -> (page id, monotonic start)

    @staticmethod
    def _new_state(filt: dict | None = None, **more) -> dict:
        filt = filt or {}
        return {"eose": False, "closed": "", "max_seen": 0, "backfill": 0, "since": filt.get("since"), "filter": filt, "oldest": None,
                "biggest": 0, "fetched": 0, "paging": False, "stalled": False, "partial": False, "hold": False, **more}

    def _reset_subs(self, relay_url: str, sub_ids: list, filters: dict) -> None:
        """A relay (re)starts these subscriptions; caller holds _sub_lock."""
        for key in [k for k in self._sub_state if k[0] == relay_url]:
            del self._sub_state[key]
        self._page_due.pop(relay_url, None)
        page = self._page_now.pop(relay_url, None)
        if page is not None and self._pool is not None:
            self._pool.send(relay_url, ["CLOSE", page[0]])
        for sub_id in sub_ids:
            filt = next((f for f in filters.get(sub_id) or [] if isinstance(f, dict)), None)
            self._sub_state[(relay_url, sub_id)] = self._new_state(filt)

    def _clear_subs(self) -> None:
        """Caller holds _sub_lock."""
        self._sub_state.clear()
        self._page_due.clear()
        self._page_now.clear()

    def _parent_sub(self, relay_url: str, sub_id: str) -> str:
        """The subscription a frame belongs to: a page's messages are those of its chat."""
        with self._sub_lock:
            st = self._sub_state.get((relay_url, sub_id))
            return st["parent"] if st is not None and "parent" in st else sub_id

    # ------------------------------------------------------------------ messages of an answer
    def _live(self, relay_url: str, sub_id: str) -> bool:
        """True once the subscription reached EOSE (or is unknown): backfill before EOSE is bounded by the REQ limit
        instead, so a reconnect that replays a busy history is not mistaken for a flood. A relay that sends more than
        the REQ limit (plus a margin) without EOSE is treated as live from then on."""
        with self._sub_lock:
            st = self._sub_state.get((relay_url, sub_id))
            return st is None or st["eose"] or st["backfill"] > constants.REQ_LIMIT + constants.BACKFILL_MARGIN

    def _note_frame(self, relay_url: str, sub_id: str, ev) -> None:
        """Count one message of an answer, valid or not: its time shows how far back the relay has answered."""
        at = ev.get("created_at") if isinstance(ev, dict) else None
        with self._sub_lock:
            st = self._sub_state.get((relay_url, sub_id))
            if st is None or st["eose"]:
                return
            st["backfill"] += 1
            if isinstance(at, int) and not isinstance(at, bool):
                st["oldest"] = at if st["oldest"] is None else min(st["oldest"], at)

    def _hold_cursor(self, relay_url: str, sub_id) -> None:
        """A message could not be taken in: the cursor stays until the next connection reads it again."""
        with self._sub_lock:
            st = self._sub_state.get((relay_url, sub_id))
            st = self._sub_state.get((relay_url, st["parent"])) if st is not None and "parent" in st else st
            if st is not None:
                st["hold"] = True

    def _track(self, relay_url: str, sub_id: str, created_at: int) -> None:
        """Cursor bookkeeping: while older messages are still due remember the newest created_at; afterwards save it."""
        with self._sub_lock:
            st = self._sub_state.get((relay_url, sub_id))
            if st is None or st["hold"]:
                return
            if not st["eose"] or st["paging"]:
                st["max_seen"] = max(st["max_seen"], created_at)
                return
        self._write_cursor(relay_url, sub_id, created_at)

    def _write_cursor(self, relay_url: str, sub_id: str, created_at: int) -> None:
        """Save a cursor unless its chat was closed or left meanwhile (under the write lock, like leave_room)."""
        self._hook("cursor", sub_id)
        with self._write_lock:
            if self._sub_live(sub_id):
                self.store.update_cursor(relay_url, sub_id, created_at)

    # ------------------------------------------------------------------ the end of an answer
    def _answer_ended(self, relay_url: str, sub_id: str, closed: str | None = None) -> bool:
        """EOSE, or CLOSED with its reason. -> False when the subscription is not one of these."""
        done, page = None, False
        with self._sub_lock:
            st = self._sub_state.get((relay_url, sub_id))
            if st is None:
                return False
            page = "parent" in st
            main_id = st["parent"] if page else sub_id
            main = self._sub_state.get((relay_url, main_id))
            if page:
                del self._sub_state[(relay_url, sub_id)]
                if self._page_now.get(relay_url, ("",))[0] == sub_id:
                    del self._page_now[relay_url]
            if closed is None:
                st["eose"], st["closed"] = True, ""         # refused before AUTH, answered after it
                until = self._older(st, main) if main is not None else None
                if until is not None:
                    main["paging"] = True
                    self._page_due.setdefault(relay_url, []).append((main_id, until))
                elif main is not None:
                    main["paging"] = False
                    done = 0 if main["hold"] else main["max_seen"]
            elif page:
                if main is not None:
                    main["stalled"] = True              # a refused page: "paging" stays, and with it the cursor
            else:
                st["closed"] = closed[:200]
        if page and closed is None and self._pool is not None:
            self._pool.send(relay_url, ["CLOSE", sub_id])
        if done:
            self._write_cursor(relay_url, main_id, done)
        self._next_page(relay_url)
        self._notify()
        return True

    @staticmethod
    def _older(st: dict, main: dict) -> int | None:
        """The time up to which the next page is asked for, or None when nothing older is due."""
        n, oldest, since, until = st["backfill"], st["oldest"], main["since"], st.get("until")
        main["fetched"] += n
        longest, main["biggest"] = main["biggest"], max(main["biggest"], n)
        if since is None or not n or oldest is None or oldest <= since:
            return None
        if main["fetched"] >= BACKFILL_MAX_EVENTS or (until is not None and oldest > until):
            main["partial"] = True
            return None
        if until is not None and oldest == until:       # a page of one second only
            return until - 1 if n >= longest else None  # cut off by the relay's limit: on to the second before
        return oldest

    def _next_page(self, relay_url: str) -> None:
        with self._sub_lock:
            now = self._page_now.get(relay_url)
            if now is not None:
                if time.monotonic() - now[1] <= PAGE_WAIT_SEC:
                    return
                del self._page_now[relay_url]
                page = self._sub_state.pop((relay_url, now[0]), None)
                main = self._sub_state.get((relay_url, page["parent"])) if page else None
                if main is not None:
                    main["stalled"] = True
            due = self._page_due.get(relay_url)
            if not due:
                return
            main_id, until = due.pop(0)
            main = self._sub_state.get((relay_url, main_id))
            if main is None:
                return
            page_id = PAGE_PREFIX + secrets.token_hex(6)
            filt = {**main["filter"], "until": until}
            self._sub_state[(relay_url, page_id)] = self._new_state(filt, parent=main_id, until=until)
            self._page_now[relay_url] = (page_id, time.monotonic())
            pool = self._pool
        if pool is not None:
            pool.send(relay_url, ["REQ", page_id, filt])

    def _late_pages(self) -> None:
        """Give up pages that got no answer."""
        with self._sub_lock:
            urls = [u for u, (_, start) in self._page_now.items() if time.monotonic() - start > PAGE_WAIT_SEC]
        for url in urls:
            self._next_page(url)

    def history_state(self, sub_id: str) -> str:
        """Is everything here that was missed in this chat: "offline" (no connected relay is asked for it), "loading",
        "partial" (a relay did not give everything), "complete"."""
        up = {h["url"] for h in self.relay_health() if h["connected"]}
        with self._sub_lock:
            mine = [dict(st) for (url, sid), st in self._sub_state.items() if sid == sub_id and url in up]
        if not mine:
            return "offline"
        if any((not st["eose"] and not st["closed"]) or (st["paging"] and not st["stalled"]) for st in mine):
            return "loading"
        whole = all(st["closed"] or not (st["partial"] or st["hold"] or st["stalled"]) for st in mine)
        return "complete" if whole and any(st["eose"] for st in mine) else "partial"
