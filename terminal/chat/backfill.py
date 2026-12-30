"""Fetching what was missed (a part of ChatService): every message since the last visit, or the relay's place is kept.

A relay answers a subscription with at most REQ_LIMIT stored messages, the newest ones, and many relays with fewer. So
after a longer absence one answer is not all. While a relay's cursor (the time up to which everything of a chat was read
from it) lies before the oldest message of an answer, the messages before that one are asked for, page by page, each page
on a subscription of its own that ends with its answer. One page at a time per relay.

The cursor moves only once nothing older is left. Whatever happens before (the connection ends, the relay refuses a page,
a message cannot be stored), it stays, and the next connection starts from the same place. A chat read from a relay for the
first time has no cursor: it starts with the newest messages.

Only what came through the door (door.py) says how far an answer reaches. The end is shown by an empty page, or by one that
holds nothing but genuine messages from before the asked start. A short page is not the end: some relays cut by size. A page
with other content only, and nothing that can be believed, counts as no answer.

Many messages in one second: a page is known to hold all of a second once it also shows something older. One that holds only
the second it was asked up to may have been cut inside it, so more is asked for (the step of a page):

  proof    that second and one message more, however old. All that is known of the second and one older message: it is whole.
           A new one of the same second: it was cut.
  again    that second with a higher limit, at least once and as long as this brings anything new; then the proof again.
  behind   neither brought anything: is there anything at all before this second? If so, the page was cut: the pages go on with the second
           before, and history_state() says "partial". If not, the relay has nothing else of this chat that could prove
           anything, and _looks_whole() decides.

After BACKFILL_MAX_EVENTS messages, or when a relay does not do what a page asks, the rest is given up. Then the cursor moves
on too (asking again would not help), and the chat stays "partial" for that relay, also after a restart (store: gaps).
"""

import secrets
import threading
import time

from . import constants, relay

PAGE_PREFIX = "pg-"
PAGE_WAIT_SEC = 30.0                    # a page without an end is given up when the next one is due
BACKFILL_MAX_EVENTS = 20000             # far more than any chat keeps (constants.RETENTION_*)
SECOND_LIMIT = 10 * constants.REQ_LIMIT  # asked for when one second did not fit into a page
# No relay is known that gives fewer messages than this per answer, and each must be able to give one of the largest size:
SMALLEST_PAGE, SMALLEST_ANSWER_BYTES = 10, constants.MAX_EVENT_BYTES


class BackfillMixin:
    """Needs of the service: store, _sub_lock, _sub_state, _pool, _write_lock, _hook(), _sub_live(), _notify().

    _sub_state: {(relay_url, sub_id): state}. State of a subscription: eose, closed, max_seen (newest message so far),
    filter, since (where it started; None the first time), frames (all that came before the end of the answer), what the door
    saw in it (got: {id: bytes} of what counts, oldest, at_oldest: got of that second, forged, cut, newer, older), fetched, paging (older pages are due),
    stalled (a page got no answer: nothing more until the next connection), partial (something was given up, now or earlier),
    lost (now), hold (a message could not be stored), second ({id: bytes} known of the second being asked for), answers
    ((messages, bytes) of each answer so far), before (asked for a proof, the relay showed a message from before the start), one_second (the first answer held nothing but one second), asked_again (the last second asked for
    with the higher limit), unproven (how many messages were known when its proof failed). A page has parent (the subscription it
    belongs to), until and step (see above; "" for an ordinary page)."""

    def _init_backfill(self) -> None:
        self._sub_lock = threading.Lock()
        self._sub_state: dict = {}
        self._page_due: dict = {}               # relay_url -> [(sub_id, until, step)]
        self._page_now: dict = {}               # relay_url -> (page id, monotonic start)

    @staticmethod
    def _new_state(filt: dict | None = None, **more) -> dict:
        filt = filt or {}
        return {"eose": False, "closed": "", "max_seen": 0, "since": filt.get("since"), "filter": filt, "frames": 0, "got": {}, "oldest": None,
                "at_oldest": {}, "forged": False, "cut": False, "newer": False, "older": False, "fetched": 0, "paging": False,
                "stalled": False, "partial": False, "lost": False, "hold": False, "second": {}, "answers": set(), "before": False, "one_second": False,
                "asked_again": None, "unproven": 0, **more}

    def _reset_subs(self, relay_url: str, sub_ids: list, filters: dict, gaps: set) -> None:
        """A relay (re)starts these subscriptions; gaps: those with something given up earlier. Caller holds _sub_lock."""
        for key in [k for k in self._sub_state if k[0] == relay_url]:
            del self._sub_state[key]
        self._page_due.pop(relay_url, None)
        page = self._page_now.pop(relay_url, None)
        if page is not None and self._pool is not None:
            self._pool.send(relay_url, ["CLOSE", page[0]])
        for sub_id in sub_ids:
            filt = next((f for f in filters.get(sub_id) or [] if isinstance(f, dict)), None)
            self._sub_state[(relay_url, sub_id)] = self._new_state(filt, partial=sub_id in gaps)

    def _restart_sub(self, relay_url: str, sub_id: str, gaps: set) -> None:
        """The relay wants a login first, or the same question was sent again after one: its answer starts anew. Caller holds
        _sub_lock and calls _next_page() afterwards: a page of another chat may have waited for one of this."""
        st = self._sub_state.get((relay_url, sub_id))
        if st is None:
            return
        self._drop_pages(relay_url, sub_id)
        self._sub_state[(relay_url, sub_id)] = self._new_state(st["filter"], partial=sub_id in gaps, **{k: st[k] for k in ("parent", "until", "step") if k in st})

    def _drop_pages(self, relay_url: str, sub_id: str) -> None:
        """Forget the older pages of a chat, asked for or due. Caller holds _sub_lock."""
        self._page_due[relay_url] = [d for d in self._page_due.get(relay_url, []) if d[0] != sub_id]
        page = self._page_now.get(relay_url, ("",))[0]
        if page != sub_id and self._sub_state.get((relay_url, page), {}).get("parent") == sub_id:
            del self._page_now[relay_url], self._sub_state[(relay_url, page)]
            if self._pool is not None:
                self._pool.send(relay_url, ["CLOSE", page])

    def _clear_subs(self) -> None:
        """Caller holds _sub_lock."""
        self._sub_state.clear()
        self._page_due.clear()
        self._page_now.clear()

    # ------------------------------------------------------------------ messages of an answer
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

    def _write_cursor(self, relay_url: str, sub_id: str, created_at: int, lost: bool = False) -> None:
        """Save a cursor unless its chat was closed or left meanwhile (under the write lock, like leave_room). lost: something
        before it was given up; that is written down first."""
        self._hook("cursor", sub_id)
        with self._write_lock:
            if self._sub_live(sub_id):
                if lost:
                    self.store.add_gap(relay_url, sub_id)
                if created_at:
                    self.store.update_cursor(relay_url, sub_id, created_at)

    # ------------------------------------------------------------------ the end of an answer
    def _answer_ended(self, relay_url: str, sub_id: str, closed: str | None = None) -> bool:
        """EOSE, or CLOSED with its reason. -> False when the subscription is not one of these."""
        done, lost, page = 0, False, False
        with self._sub_lock:
            st = self._sub_state.get((relay_url, sub_id))
            if st is None:
                return False
            page = "parent" in st
            if closed is None and st["eose"]:
                return True                                 # said twice: the answer ended before
            main_id = st["parent"] if page else sub_id
            main = self._sub_state.get((relay_url, main_id))
            if page:
                del self._sub_state[(relay_url, sub_id)]
                if self._page_now.get(relay_url, ("",))[0] == sub_id:
                    del self._page_now[relay_url]
            if closed is None:
                st["eose"], st["closed"] = True, ""         # refused before AUTH, answered after it
                step = self._older(st, main) if main is not None else None
                if step is not None:
                    main["paging"] = True
                    self._page_due.setdefault(relay_url, []).append((main_id, *step))
                elif main is not None and not main["stalled"]:
                    main["paging"] = False
                    done, lost = 0 if main["hold"] else main["max_seen"], main["lost"]
            elif page:
                if main is not None and st["step"] and not relay.is_auth_required(closed):      # it does not take the question: on without that second
                    self._page_due.setdefault(relay_url, []).append((main_id, self._give_up_second(st, main), ""))
                elif main is not None:
                    main["stalled"] = True              # a refused page: "paging" stays, and with it the cursor
            else:
                st["closed"] = closed[:200]
                if relay.is_auth_required(closed):
                    st["eose"] = st["paging"] = False   # an end said before the login that failed proves nothing, and no page does
                    self._drop_pages(relay_url, sub_id)
        if page and closed is None and self._pool is not None:
            self._pool.send(relay_url, ["CLOSE", sub_id])
        if done or lost:
            self._write_cursor(relay_url, main_id, done, lost)
        self._next_page(relay_url)
        self._notify()
        return True

    def _older(self, st: dict, main: dict) -> tuple[int, str] | None:
        """(the time up to which the next page is asked for, its step), or None: nothing older is due. Then main says whether the
        end was shown (neither lost nor stalled)."""
        oldest, since, until, step, ids = st["oldest"], main["since"], st.get("until"), st.get("step", ""), st["at_oldest"]
        main["fetched"] += st["frames"]
        main["answers"].add((len(st["got"]), sum(st["got"].values())))
        main["before"] = main["before"] or bool(step) and st["older"]       # one shown unasked proves nothing
        if until is None:
            main["one_second"] = len(ids) == st["frames"]
        if oldest is None:
            if st["forged"] or st["cut"]:
                main["paging"] = main["stalled"] = True     # nothing to go by: the cursor stays, as after a refusal
            elif st["newer"] and until is None and since is not None:
                return int(time.time()) + constants.MAX_FUTURE_SKEW_SEC, ""         # an answer full of messages from the future
            elif st["newer"]:
                main["lost"] = main["partial"] = True       # it does not do what a page asks
            elif step == "behind":
                if main["before"] or not self._looks_whole(main):
                    main["lost"] = main["partial"] = True
            elif step:
                return self._give_up_second(st, main), ""   # it gave messages of this second before
            return None                                     # empty, or only from before the start: the end
        if step == "behind":
            main["lost"] = main["partial"] = True           # there is more, and the page before did not show it: it was cut
        if since is None or oldest <= since:
            return None
        if main["fetched"] >= BACKFILL_MAX_EVENTS:
            main["lost"] = main["partial"] = True
            return None
        if step == "behind":
            return until, ""
        if until is None or oldest < until:                 # the second asked up to is here as a whole
            main["second"] = ids
            return oldest, ""
        known, main["second"] = main["second"].keys(), main["second"] | ids
        new = ids.keys() - known
        if step == "proof" and st["older"] and ids.keys() == known:
            return None                                     # whole, and the one before it lies before the start
        n = len(main["second"])
        if step == "proof":
            main["unproven"] = len(known)                   # asked with room for one more than these; new ones need another
        if step and (new or main["asked_again"] != until):
            main["asked_again"] = until
            return until, "again"
        return (until, "proof") if main["unproven"] != n or not step else (until - 1, "behind")

    @staticmethod
    def _looks_whole(main: dict) -> bool:
        """The relay has nothing before the second it was asked for, so nothing can prove that all of it is here. It is taken as
        whole when this relay gave a longer answer, in which one message more would have had its place, or when the second is
        all there is and too small for the page of any relay."""
        n, room = len(main["second"]), sum(main["second"].values()) + constants.ROOM_MAX_OUTER_BYTES
        return any(n < many and room <= max(size, SMALLEST_ANSWER_BYTES) for many, size in main["answers"]) or (
            n < SMALLEST_PAGE and main["one_second"] and room <= SMALLEST_ANSWER_BYTES)

    @staticmethod
    def _give_up_second(st: dict, main: dict) -> int:
        """Nobody can tell whether all messages of this second are here. -> where the pages go on."""
        main["lost"] = main["partial"] = True
        return st["until"] - (st["step"] != "behind")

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
            main_id, until, step = due.pop(0)
            main = self._sub_state.get((relay_url, main_id))
            if main is None:
                return
            page_id = PAGE_PREFIX + secrets.token_hex(6)
            limit = {"again": SECOND_LIMIT, "proof": len(main["second"]) + 1, "behind": 1}.get(step)
            filt = {**main["filter"], "until": until, **({"limit": limit} if limit else {})}
            self._sub_state[(relay_url, page_id)] = self._new_state(filt, parent=main_id, until=until, step=step)
            if step in ("proof", "behind"):             # the state keeps the start: what lies before it is seen, not taken in
                filt = {k: v for k, v in filt.items() if k != "since"}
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
        whole = not any(st["partial"] or st["hold"] or st["stalled"] for st in mine)
        return "complete" if whole and any(st["eose"] for st in mine) else "partial"
