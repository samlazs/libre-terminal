"""The one door for messages from a relay (a part of ChatService).

Whatever a relay sends counts for nothing until it has come through _admit(): not for the place kept per relay, not for
the end of an answer, not as proof that a message of ours arrived. To come through, a message must

  - belong to a subscription this relay was given and that is still open;
  - be complete and genuine: its id is that of its contents, its signature that of its author. A copy of one taken in
    before is compared with it (same id, same contents, same signature), which costs no second signature check;
  - match what the subscription asked for: kind, room or person, and a time inside the asked range.

An answer of ordinary length is read as it comes. Once a relay sends more than was asked for without ending its answer, it is
treated as live: a reconnect that replays a busy history is no flood, an answer without an end is one.

Behind the door each kind of message has its own limits (events.validate_event, room.py, dm.py). A genuine message beyond
those is not taken in, but it still shows how far back the relay has answered: anybody can post one, and it must not
hold up the reading of a chat.
"""

import time
from typing import NamedTuple

from . import constants, events


class Admitted(NamedTuple):
    sub: str                                    # the subscription it belongs to; for a page that of its chat
    state: dict | None                          # the state of the answer it came in
    live: bool                                  # not part of an answer of ordinary length: rate limits apply
    copy: bool                                  # taken in, or refused for good, before
    taken_at: int | None                        # of a copy: its created_at when it was taken in


def _values(ev: dict, letter: str) -> set:
    return {t[1] for t in ev["tags"] if len(t) >= 2 and t[0] == letter}


def matches(asked: dict, ev: dict) -> bool:
    """A genuine event matches a filter, its time left aside."""
    if ev["kind"] not in asked.get("kinds", (ev["kind"],)) or ev["pubkey"] not in asked.get("authors", (ev["pubkey"],)):
        return False
    return all(_values(ev, k[1]) & set(v) for k, v in asked.items() if k[0] == "#")


class DoorMixin:
    """Needs of the service: _sub_lock, _sub_state, _discovery, _discovery_authors, _dedupe, _dedupe_lock,
    dropped and _worth_checking()."""

    def _admit(self, relay_url: str, sub_id: str, ev, size: int) -> Admitted | None:
        """None: refused, and counted as dropped (but for a copy of one taken in before, sent where it was not asked for)."""
        with self._sub_lock:
            st = self._sub_state.get((relay_url, sub_id))
            if st is not None:
                asked, sub = st["filter"], st.get("parent", sub_id)
                st["frames"] += 1
                live = st["eose"] or st["frames"] > max(asked.get("limit", 0), constants.REQ_LIMIT) + constants.BACKFILL_MARGIN
            elif relay_url in self._discovery.get(sub_id, ()):
                asked, sub, live = {"kinds": [constants.KIND_DM_RELAYS], "authors": [self._discovery_authors.get(sub_id)]}, sub_id, True
            else:
                self.dropped += 1
                return None
        if not events.is_genuine(ev, verify_sig=False):
            return self._not_admitted(st, "forged")
        with self._dedupe_lock:
            copy = ev["id"] in self._dedupe
            taken_at, sig = self._dedupe.get(ev["id"], (None, ""))
            if copy:
                self._dedupe.move_to_end(ev["id"])
        if not matches(asked, ev):
            return self._not_admitted(st, "forged", dropped=sig != ev["sig"])
        if sig != ev["sig"]:
            if live and not self._worth_checking(sub, ev, size):
                return self._not_admitted(st, "cut")
            if not events.is_genuine(ev):
                return self._not_admitted(st, "forged")
        at = ev["created_at"]
        if at > min(asked.get("until", at), int(time.time()) + constants.MAX_FUTURE_SKEW_SEC):
            return self._not_admitted(st, "newer")
        if at < asked.get("since", at):
            return self._not_admitted(st, "older", dropped=not (st and st.get("step")))     # some pages ask for one, as a proof
        if st is not None:
            with self._sub_lock:
                if not st["eose"] and not st["cut"]:
                    if st["oldest"] is None or at < st["oldest"]:
                        st["oldest"], st["at_oldest"] = at, {}
                    if at == st["oldest"]:
                        st["at_oldest"][ev["id"]] = size
                    st["got"][ev["id"]] = size
        return Admitted(sub, st, live, copy, taken_at)

    def _not_admitted(self, st: dict | None, why: str, dropped: bool = True) -> None:
        """Note in the state of the answer what else came with it: "forged" (not a genuine message, or not one that was asked
        for), "cut" (more than is looked at; nothing after it counts either), "newer" or "older" than the asked range."""
        self.dropped += dropped
        if st is not None:
            with self._sub_lock:
                if not st["eose"]:
                    st[why] = True

    def _look_again(self, adm: Admitted) -> bool:
        """A message of an unfinished answer was not taken in for now. True: the pages after this answer bring it again, so it must
        not be remembered as refused."""
        with self._sub_lock:
            if adm.state is None or adm.state["eose"] or adm.state["since"] is None:
                return False
            adm.state["cut"] = True
            return True
