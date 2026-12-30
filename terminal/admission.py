"""Places for the views the UI server runs (server.py _admit_view), and what happens when the browser that asked has gone.

A view holds one of the user places while its browser is there. When the browser leaves (another ticker, a closed tab):
  waiting for a place   the request ends: the view never starts
  running               its user place is free at once, and the view goes on without one. The first FINISH of these run to
                        their end, so the answer fills the cache and a card waiting for the same answer gets it. Any more
                        finish the fetch they are in, which others may be waiting for, and start no new one
                        (contract.stopping); past LEFT_MAX of them a view keeps its user place meanwhile.
Other AI apps have places and a Watch of their own, by the same rules, except that their view is ended where it stands
(composite.OutsideCaller): no card of the page waits for a fetch of theirs.
One thread looks at the open connections of a Watch while any of its views runs."""

from __future__ import annotations

import select
import socket
import threading
import time

FINISH = 8                         # views without a browser that run to their end at the same time
LEFT_MAX = 48                      # views without a browser that may give their user place back
LOOK_S = 0.2                       # seconds between two looks at the connections


def gone(conn) -> bool:
    """Has the other side closed this connection? Never blocks and takes nothing from it."""
    try:
        if hasattr(select, "poll"):                 # no limit on the descriptor's number, unlike select()
            p = select.poll()
            p.register(conn, select.POLLIN)
            ready = p.poll(0)
        else:
            ready = select.select([conn], [], [], 0)[0]
        return bool(ready) and conn.recv(1, socket.MSG_PEEK) == b""
    except (BlockingIOError, InterruptedError):
        return False
    except (OSError, ValueError):                   # reset, or closed on this side
        return True


class Place:
    """One running view: its connection, whether its browser left, and whether it should wind down. caller: the other AI app it
    runs for, told when it has left."""

    __slots__ = ("conn", "left", "stop", "held", "full", "caller")

    def __init__(self, conn, caller=None):
        self.conn, self.left, self.stop, self.held, self.full, self.caller = conn, False, False, True, False, caller


class Watch:
    """The running views of one semaphore of user places. enter() after a place was taken, leave() when the view is over.
    left_max: instead of LEFT_MAX."""

    def __init__(self, slots, left_max=None):
        self.slots, self.left_max, self.lock = slots, left_max, threading.Condition()
        self.places: set = set()
        self.thread = None

    def wait(self, conn, seconds: float):
        """Take a user place within `seconds`: True, False when none came free, None when the browser left meanwhile."""
        end = time.monotonic() + max(0.0, seconds)
        while True:
            left = end - time.monotonic()
            got = self.slots.acquire(timeout=min(LOOK_S, left)) if left > 0 else self.slots.acquire(blocking=False)
            if gone(conn):
                if got:
                    self.slots.release()
                return None
            if got:
                return True
            if left <= 0:
                return False

    def enter(self, conn, caller=None) -> Place:
        place = Place(conn, caller)
        with self.lock:
            self.places.add(place)
            if self.thread is None or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._look, daemon=True, name="view-watch")
                self.thread.start()
            self.lock.notify()
        return place

    def leave(self, place: Place) -> None:
        with self.lock:
            self.places.discard(place)
            if place.held:
                place.held = False
                self.slots.release()

    def left(self) -> int:
        """Views running now without a browser and without a user place."""
        with self.lock:
            return sum(1 for p in self.places if not p.held)

    def _look(self):
        while True:
            with self.lock:
                while not self.places:
                    self.lock.wait()
                now = [p for p in self.places if p.held]
            closed = [p for p in now if p.left or gone(p.conn)]
            with self.lock:
                for p in closed:
                    if p not in self.places:        # over since: leave() gave its place back
                        continue
                    p.left = True
                    if p.caller is not None:
                        p.caller.hang_up()
                    free = [q for q in self.places if not q.held]
                    if len(free) >= (LEFT_MAX if self.left_max is None else self.left_max):     # it holds its place until there is room, but starts nothing new
                        p.stop = p.caller is None
                        continue
                    p.full = p.caller is None and not p.stop and sum(1 for q in free if q.full) < FINISH
                    p.stop, p.held = p.caller is None and not p.full, False
                    self.slots.release()
            time.sleep(LOOK_S)
