"""Libre Chat with a relay that lies or cuts its answers, against local fake relays (made-up keys): nothing it sends counts before it
is checked.

Covers: a stub with a time of 0 in the newest answer, in a page and alone, in a room and for private messages; messages that are
genuine but were not asked for (another room, before the start, after the end); a stub with only the id of a message of ours, and
changed copies, which do not make it "accepted", while the full one does; answers cut in the middle of one second, by number and by size, with and
without a way to the rest, and whole ones from ordinary relays; an end or a stub said before a login, and a page that ends while the login is refused; an end said twice; a refusal after an unfinished history; what was given up is still known after a
restart, and forgotten with the room; far more than was asked for, without an end.
"""

import concurrent.futures
import json
import time

import test_chat_missed as base
from _common import check, done
from nostr_fake_relay import FakeRelay
from test_chat_missed import GLOBAL, NOW, PK_A, PK_B, ROOM, SK_B, Relay, been_there, end, everything, history, message, texts, visitor, wait_until

from chat import constants as K  # noqa: E402
from chat import dm, room  # noqa: E402
from chat import events as E  # noqa: E402
from chat.service import DM_SUB, ROOM_SUB  # noqa: E402

START = NOW - 80_000
K.PUBLISH_WAIT_SEC = 1.0


class Script(Relay):
    """Once `on`, the answer to REQ number n of the chosen chat (0: the first, open one; then its pages) is what script(relay, n,
    filter) returns: a list of events, or None for an ordinary answer. The end is said after each."""

    def __init__(self, script, sub=ROOM_SUB, cap=500):
        super().__init__(cap)
        self.script, self.sub, self.asked, self.on = script, sub, [], False

    def _on_message(self, client, raw):
        msg = json.loads(raw)
        if not self.on or msg[0] != "REQ" or not (msg[1] == self.sub or msg[1].startswith("pg-")):
            return super()._on_message(client, raw)
        self.asked.append(msg[2])
        answer = self.script(self, len(self.asked) - 1, msg[2])
        if answer is None:
            return super()._on_message(client, raw)
        with self.lock:
            client.subs[msg[1]] = msg[2:]
        for ev in answer:
            self._send(client, ["EVENT", msg[1], ev])
        self._send(client, ["EOSE", msg[1]])

    def newest(self, f, n=500):
        """The newest n stored messages that match: an honest answer."""
        return sorted((e for e in self.events if base.matches(f, e)), key=lambda e: (-e["created_at"], e["id"]))[:n]


def scripted(script, times, cap=500, before=None):
    """A visitor who missed messages at these times (after the start) and comes back to a relay that follows the script. before:
    what the relay still has from earlier, in place of the first message."""
    relay = Script(script, cap=cap).start()
    path = been_there(relay, START)
    if before is not None:
        relay.events[:] = before
    relay.events += [message(f"missed {i}", START + 700 + at) for i, at in enumerate(times)]
    relay.on = True
    return relay, visitor(relay, path)


def cursor(svc, relay, sub=ROOM_SUB):
    return svc.store.get_cursor(relay.url, sub)


# ---------------------------------------------------------------------------------------------------------------
# reading: a message counts only once it is checked
# ---------------------------------------------------------------------------------------------------------------
def not_to_be_counted():
    other, at = room.derive_room(K.ROOM_SEED, "another-room"), START - 5000
    old = E.build_event(SK_B, K.KIND_CHANNEL_MESSAGE, "long ago", [["e", GLOBAL, "", "root"]], at)
    foreign = E.build_event(SK_B, K.KIND_CHANNEL_MESSAGE, "elsewhere", [["e", other.room_id, "", "root"]], at)
    signed = message("changed", START + 1)
    return (("a time of 0 and nothing else", {"created_at": 0}), ("a negative time", {"created_at": -5}), ("no object", "x"),
            ("only an id", {"id": "ab" * 32, "created_at": START}), ("a wrong signature", {**signed, "sig": "11" * 64}),
            ("a time changed after signing", {**signed, "created_at": START}),
            ("from before the start", room.wrap_room_event(ROOM, SK_B, old, created_at=at)),
            ("of another room", room.wrap_room_event(other, SK_B, foreign, created_at=at)))


def test_stub_in_the_newest_answer():
    for what, bad in not_to_be_counted():
        relay, svc = scripted(lambda r, n, f, bad=bad: [*r.newest(f, 1), bad] if n == 0 else None, range(0, 400, 50))
        try:
            check(wait_until(lambda: history(svc) == "complete"), f"{what}: the history ends (got {history(svc)})")
            check(texts(svc) == everything(8), f"{what}: none of 8 is hidden (got {len(texts(svc))})")
            check(wait_until(lambda: cursor(svc, relay) == START + 1050), f"{what}: then the place moves on")
        finally:
            end(relay, svc)


def test_nothing_but_stubs():
    for where in (0, 1):                                # in the first answer, in a page
        for bad in ({"created_at": 0}, {**message("x", START), "sig": "11" * 64}):
            relay, svc = scripted(lambda r, n, f, where=where, bad=bad: [bad] if n == where else r.newest(f, 4), range(0, 400, 50))
            try:
                check(wait_until(lambda: history(svc) == "partial"), f"answer {where} holds only stubs: something is missing (got {history(svc)})")
                relay.add_event(message("live meanwhile", NOW - 10))
                check(wait_until(lambda: "live meanwhile" in texts(svc)) and cursor(svc, relay) == START, "new ones come in, the place is kept")
                relay.on = False
                relay.drop_clients()
                check(wait_until(lambda: history(svc) == "complete" and len(texts(svc)) == 10), f"the next connection brings the rest (got {len(texts(svc))})")
            finally:
                end(relay, svc)


def test_stub_in_private_messages():
    relay = Script(lambda r, n, f: [*r.newest(f, 1), {"created_at": 0}] if n == 0 else None, DM_SUB).start()
    relay.on = True
    svc = visitor(relay, start=False)
    try:
        svc.set_contact(PK_B, "Bob")
        svc.update_settings(dms_open=True)
        svc.store.update_cursor(relay.url, DM_SUB, NOW - 5000)
        relay.events += [dm.wrap_dm(SK_B, PK_A, dm.build_rumor(PK_B, PK_A, f"missed {i}", created_at=NOW - 4000 + i)) for i in range(8)]
        svc.enable(base.PASS)
        check(wait_until(lambda: svc.unread_state("dm", PK_B)["history"] == "complete"), "the history of private messages ends")
        check(len(texts(svc, "dm")) == 8, f"none of 8 is hidden (got {len(texts(svc, 'dm'))})")
    finally:
        end(relay, svc)


def test_messages_from_the_future():
    far = [E.build_event(SK_B, K.KIND_CHANNEL_MESSAGE, f"far {i}", [["e", GLOBAL, "", "root"]], NOW + 90_000 + i) for i in range(6)]
    relay, svc = scripted(lambda r, n, f: far if "until" not in f else None, range(0, 400, 50))
    try:
        check(wait_until(lambda: history(svc) == "complete") and texts(svc) == everything(8), "messages dated in the future hide nothing")
        check(wait_until(lambda: cursor(svc, relay) == START + 1050), "and move no place")
    finally:
        end(relay, svc)


def test_said_twice():
    relay, svc = scripted(lambda r, n, f: None, range(0, 400, 50))
    try:
        check(wait_until(lambda: history(svc) == "complete"), "complete")
        n = len(relay.asked)
        for _ in range(5):
            relay.push_raw(json.dumps(["EOSE", ROOM_SUB]))
        relay.push_raw(json.dumps(["EVENT", "pg-000000000000", message("under a name nobody gave", NOW - 5)]))
        relay.add_event(message("marker", NOW - 4))
        check(wait_until(lambda: "marker" in texts(svc)) and len(relay.asked) == n, "an end said again starts nothing")
        check("under a name nobody gave" not in texts(svc), "a message on a subscription that was never made is not read")
    finally:
        end(relay, svc)


def test_refused_after_a_gap():
    relay, svc = scripted(lambda r, n, f: r.newest(f, 4) if n == 0 else [{"created_at": 0}], range(0, 400, 50))
    try:
        check(wait_until(lambda: history(svc) == "partial"), "a page of stubs")
        relay.push_raw(json.dumps(["CLOSED", ROOM_SUB, "error: go away"]))
        time.sleep(0.3)
        check(history(svc) == "partial", f"the relay ends the subscription: still not complete (got {history(svc)})")
    finally:
        end(relay, svc)


# ---------------------------------------------------------------------------------------------------------------
# many messages in one second
# ---------------------------------------------------------------------------------------------------------------
def test_cut_by_size():
    """The case of the review: page 1 holds ten, page 2 only the six of its second, five older ones wait behind it."""
    times = [*[100] * 5, *[600] * 6, *[1100] * 6]
    relay, svc = scripted(lambda r, n, f: r.newest(f, 10 if n == 0 else 6) if f.get("until", NOW) >= START + 1300 else None, times)
    try:
        check(wait_until(lambda: history(svc) not in ("loading", "offline")), "the history ends")
        check(texts(svc) == everything(17), f"the five older ones are here (got {len(texts(svc))} of 18)")
        check(history(svc) == "partial", "whether the second was cut is not known, and it says so")
    finally:
        end(relay, svc)


def test_no_way_inside():
    for what, times, cap in (("older ones behind it", [*[100] * 3, *[600] * 15], 10), ("nothing behind it", [5000] * 15, 10)):
        relay, svc = scripted(lambda r, n, f: None, times, cap)
        if what.startswith("nothing"):
            relay.events = [e for e in relay.events if e["created_at"] != START]
        try:
            check(wait_until(lambda: history(svc) == "partial"), f"15 in one second from a relay that gives 10, {what}: never complete (got {history(svc)})")
            want = 10 + (4 if what.startswith("older") else 1)
            check(len(texts(svc)) == want, f"{what}: all that it gives is here (got {len(texts(svc))}, not {want})")
        finally:
            end(relay, svc)


def test_way_inside():
    """A relay that gives more when more is asked for."""
    relay, svc = scripted(lambda r, n, f: r.newest(f, 10 if f["limit"] <= K.REQ_LIMIT else 100), [*[100] * 3, *[600] * 25])
    try:
        check(wait_until(lambda: history(svc) == "complete"), f"25 in one second, 10 per answer, more on request: complete (got {history(svc)})")
        check(texts(svc) == everything(28), f"all are here (got {len(texts(svc))})")
    finally:
        end(relay, svc)
    for what, answer in (("refuses it", None), ("answers it with nothing", [])):
        relay, svc = scripted(lambda r, n, f, answer=answer: r.newest(f, 10) if f["limit"] <= K.REQ_LIMIT else answer, [*[100] * 3, *[600] * 15])
        relay.on_page = lambda i, f: "refuse"           # what None leads to: the higher limit is refused
        try:
            check(wait_until(lambda: history(svc) == "partial"), f"a relay that {what}: partial (got {history(svc)})")
            check({f"missed {i}" for i in range(3)} <= texts(svc), "the older ones are here all the same")
        finally:
            end(relay, svc)


def test_single_message_left_behind():
    """A page with one message only, while its second holds more."""
    relay, svc = scripted(lambda r, n, f: r.newest(f, 1) if n == 1 else r.newest(f, 4), [100, 100, 600, 600, 1000, 1010, 1020])
    try:
        check(wait_until(lambda: history(svc) == "complete") and texts(svc) == everything(7), f"asked for again: all are here (got {len(texts(svc))}, {history(svc)})")
    finally:
        end(relay, svc)


def whole_second(what, times, cap, older):
    """-> what was seen, [(as it should be, text)]: checked by the caller, because these run side by side."""
    relay, svc = scripted(lambda r, n, f: None, times, cap or 500, None if older else [])
    # more in the second than in any other answer, and nothing before it: nothing shows that these are all
    want, name = "partial" if cap is None and not older else "complete", f"{what}, {'older ones too' if older else 'nothing else'}"
    try:
        seen = [(wait_until(lambda: history(svc) == want, 30), f"{name}: {want} (got {history(svc)})"),
                (texts(svc) == everything(len(times)), f"{name}: all are here (got {len(texts(svc))})")]
        relay.drop_clients()
        return [*seen, (wait_until(lambda: relay.connection_count() == 3 and history(svc) == want, 30), f"{name}: and after a reconnect")]
    finally:
        end(relay, svc)


def test_whole_seconds_of_an_ordinary_relay():
    """Several messages in the oldest second, with and without anything older on the relay: complete, now and after a reconnect."""
    kinds = (("two and a newer one", [5000, 5000, 5100], 500), ("only two", [5000] * 2, 500), ("only one", [5000], 500),
             ("5 of 30, 20 per answer", [*[5000] * 5, *range(5100, 5125)], 20), ("more in it than are asked for at first", [*[5000] * 25, 5100], None))
    for limit, some in ((K.REQ_LIMIT, kinds[:4]), (10, kinds[4:])):
        keep, K.REQ_LIMIT = K.REQ_LIMIT, limit
        try:
            with concurrent.futures.ThreadPoolExecutor(4) as pool:
                for seen in pool.map(lambda job: whole_second(*job), [(*kind, older) for kind in some for older in (True, False)]):
                    for good, text in seen:
                        check(good, text)
        finally:
            K.REQ_LIMIT = keep


def test_one_message_per_answer():
    """Two in one second from a relay that gives one per answer; what proves the cut lies before the start and is not taken in."""
    relay, svc = scripted(lambda r, n, f: None, [5000, 5000], 1, [message("before the start", START - 5000)])
    try:
        check(wait_until(lambda: history(svc) == "partial"), f"never complete (got {history(svc)})")
        check("before the start" not in texts(svc), "what only serves as a proof is not taken in")
    finally:
        end(relay, svc)


def test_the_last_one_comes_with_the_proof():
    """The proof brings one more of the second and nothing older: with one more asked for, the second is whole."""
    relay, svc = scripted(lambda r, n, f: None if n != 1 else r.newest(f, 2), [5000] * 3)
    try:
        check(wait_until(lambda: history(svc) == "complete"), f"an ordinary relay: complete (got {history(svc)})")
        check(texts(svc) == everything(3), f"all are here (got {len(texts(svc))})")
    finally:
        end(relay, svc)
    keep, K.REQ_LIMIT = K.REQ_LIMIT, 20
    relay, svc = scripted(lambda r, n, f: None, [5000] * 21)
    try:
        check(wait_until(lambda: history(svc) == "complete"), f"one more in a second than is asked for: complete (got {history(svc)})")
        check(texts(svc) == everything(21) and not svc.store.gaps(relay.url, [ROOM_SUB]), f"all are here, and no gap (got {len(texts(svc))})")
    finally:
        K.REQ_LIMIT = keep
        end(relay, svc)


def ends_partial(what, script, times, n, cap=500, before=()):
    relay, svc = scripted(script, times, cap, list(before))
    try:
        check(wait_until(lambda: history(svc) == "partial"), f"{what}: not complete (got {history(svc)})")
        check(len(texts(svc)) == n + 1, f"{what}: what it gave is here, and the first message (got {len(texts(svc))}, not {n + 1})")
        check(svc.store.gaps(relay.url, [ROOM_SUB]) == {ROOM_SUB}, f"{what}: and the gap is written down")
    finally:
        end(relay, svc)


def test_more_in_a_second_than_a_page_holds():
    """Nothing before the second, so nothing shows the cut; what looks like a longer answer must not stand for a proof."""
    keep, K.REQ_LIMIT = K.REQ_LIMIT, 20
    try:
        ends_partial("30 on request, 40 there", lambda r, n, f: None, [5000] * 40, 30, 30)
        ends_partial("the same and a newer one", lambda r, n, f: None, [*[5000] * 40, 5100], 31, 30)
    finally:
        K.REQ_LIMIT = keep
    for what, more in (("a stub", lambda evs: [{"created_at": 0}]), ("one of them twice", lambda evs: evs[:1])):
        ends_partial(f"10 of 15 and {what}", lambda r, n, f, more=more: r.newest(f, 10) + (more(r.newest(f, 10)) if n == 0 else []), [5000] * 15, 10)


def test_cut_by_size_in_the_oldest_second():
    """A relay that gives so many bytes per answer: a longer answer of small messages proves nothing for large ones."""
    def by_size(r, n, f):
        out, left = [], 70_000
        for ev in r.newest(f, f.get("limit", 500)):
            left -= len(json.dumps(ev))
            if left < 0:
                break
            out.append(ev)
        return out
    size = len(json.dumps(message("short 10", START + 5000)))
    full = 69_000 // size                                       # so many short ones, and a long one has no room behind them
    for what, second, newer in (("large ones", ["large " + "x" * 1900] * 40, 30), ("one large one behind many short ones", ["short"] * full + ["x" * 1900], full + 2)):
        relay = Script(by_size).start()
        path = been_there(relay, START)
        relay.events[:] = [message(f"{text} {i}", START + 5000) for i, text in enumerate(second)] + [message(f"newer {i}", START + 5100 + i) for i in range(newer)]
        if len(second) > 40:
            last = max(relay.events[:len(second)], key=lambda e: e["id"])
            while relay.events[len(second) - 1]["id"] < last["id"]:         # the long one comes last in its second
                relay.events[len(second) - 1] = message("x" * 1900 + f" {time.monotonic_ns()}", START + 5000)
        relay.on = True
        svc = visitor(relay, path)
        try:
            check(wait_until(lambda: history(svc) == "partial"), f"{what}, cut by size, nothing before it: not complete (got {history(svc)}, {len(texts(svc))})")
            check(newer + 1 < len(texts(svc)) < len(second) + newer + 1, f"{what}: what it gave is here")
        finally:
            end(relay, svc)


def test_a_proof_must_hold_what_is_known():
    """An answer with an older message, but without what the relay gave before, or with one more of the second, is no proof."""
    old = message("before the start", START - 5000)
    for what, first, n in (("only one of the five known", 0, 5), ("a sixth", 5, 6)):
        ends_partial(what, lambda r, n, f, first=first: [r.newest(f, 9)[first], old] if "since" not in f and f["limit"] > 1 else [old] if "since" not in f else r.newest(f, 5),
                     [5000] * 10, n, 5, [old])
    # it showed an older one and then says that there is none
    ends_partial("an older one shown and denied", lambda r, n, f: r.newest(f, 6 if n == 0 else 5) if "since" in f else [r.newest(f, 9)[0], old] if f["limit"] > 1 else [],
                 [*[5000] * 10, 5200], 6, 5, [old])


# ---------------------------------------------------------------------------------------------------------------
# a login in the middle of an answer
# ---------------------------------------------------------------------------------------------------------------
class Late(Relay):
    """Says something before it asks for a login."""

    def __init__(self, before, takes_login=True):
        super().__init__(500)
        self.auth_required, self.before, self.takes_login = "read", before, takes_login

    def _on_message(self, client, raw):
        msg = json.loads(raw)
        if msg[0] == "REQ" and not client.authed and msg[1] == ROOM_SUB:
            for frame in self.before(self):
                self._send(client, [frame[0], ROOM_SUB, *frame[1:]])
        if msg[0] == "AUTH" and not self.takes_login:
            return self._send(client, ["OK", msg[1]["id"], False, "restricted: no"])
        return super()._on_message(client, raw)


def test_login_starts_the_answer_anew():
    for what, before in (("an end", lambda r: [["EOSE"]]), ("a stub", lambda r: [["EVENT", {"created_at": 0}]]),
                         ("one message and an end", lambda r: [["EVENT", r.events[-1]], ["EOSE"]])):
        for takes in (True, False):
            relay = Late(before, takes).start()
            svc = visitor(relay, start=False)
            try:
                svc.store.update_cursor(relay.url, ROOM_SUB, START)
                relay.events += [message(f"missed {i}", START + 700 + i) for i in range(80)]
                svc.enable(base.PASS)
                if takes:
                    check(wait_until(lambda: len(texts(svc)) == 80), f"{what} before the login: none of 80 is lost (got {len(texts(svc))})")
                    check(wait_until(lambda: history(svc) == "complete"), f"{what} before the login: complete after it (got {history(svc)})")
                else:
                    check(wait_until(lambda: relay.auth_events or svc.relay_health()[0]["auth"] == "failed"), "the login is refused")
                    check(wait_until(lambda: history(svc) == "partial"), f"{what}, then no login: never complete (got {history(svc)})")
            finally:
                end(relay, svc)


class Refuses(Relay):
    """Gives the newest message, and asks for a login once the page before it is asked for. The page ends with nothing, before or
    after the login is refused."""

    def __init__(self, page_first):
        super().__init__(500)
        self.page_first, self.page, self.takes = page_first, "", False

    def _on_message(self, client, raw):
        msg = json.loads(raw)
        if self.takes:
            return super()._on_message(client, raw)
        if msg[0] == "REQ" and msg[1] == ROOM_SUB:
            self._send(client, ["AUTH", "a-challenge"])
            self._send(client, ["EVENT", ROOM_SUB, max(self.events, key=lambda e: e["created_at"])])
            return self._send(client, ["EOSE", ROOM_SUB])
        if msg[0] == "REQ" and msg[1].startswith("pg-"):
            self.page = msg[1]
            return self._send(client, ["CLOSED", ROOM_SUB, "auth-required: log in"])
        if msg[0] == "AUTH":
            answers = [["OK", msg[1]["id"], False, "restricted: no"], ["EOSE", self.page]]
            for frame in reversed(answers) if self.page_first else answers:
                self._send(client, frame)
            return None
        return super()._on_message(client, raw)


def test_login_refused_while_a_page_is_due():
    for page_first in (False, True):
        what = f"the page ends {'before' if page_first else 'after'} the refusal"
        relay = Refuses(page_first).start()
        svc = visitor(relay, start=False)
        try:
            svc.store.update_cursor(relay.url, ROOM_SUB, START)
            relay.events += [message(f"missed {i}", START + 700 + i) for i in range(50)] + [message("the newest", START + 5000)]
            svc.enable(base.PASS)
            check(wait_until(lambda: svc.relay_health()[0]["auth"] == "failed" and history(svc) == "partial"), f"{what}: not complete (got {history(svc)})")
            time.sleep(0.3)
            check(cursor(svc, relay) == START, f"{what}: the relay's place is kept")
            relay.takes = True
            relay.drop_clients()
            check(wait_until(lambda: len(texts(svc)) == 51 and history(svc) == "complete"), f"{what}: all are here after the next connection (got {len(texts(svc))}, {history(svc)})")
        finally:
            end(relay, svc)


# ---------------------------------------------------------------------------------------------------------------
# what was given up stays known
# ---------------------------------------------------------------------------------------------------------------
def test_gap_is_remembered():
    relay, svc = scripted(lambda r, n, f: r.newest({k: v for k, v in f.items() if k != "until"}, 4), range(0, 1000, 50))
    path = svc.store.dir
    try:
        check(wait_until(lambda: history(svc) == "partial" and cursor(svc, relay) == START + 1650), "a relay that does not page: partial, its place moves on")
        relay.on = False
        relay.drop_clients()
        check(wait_until(lambda: relay.connection_count() == 3 and base.ended(svc, relay)), "connected again")
        time.sleep(0.3)
        check(history(svc) == "partial", f"still partial after a reconnect (got {history(svc)})")
        svc.shutdown()
        svc = visitor(relay, path)
        check(wait_until(lambda: base.ended(svc, relay)) and wait_until(lambda: history(svc) != "loading") and history(svc) == "partial", "and after a restart")
        svc.store.delete_room_history(GLOBAL, ROOM_SUB, "read_seq:room")
        svc.shutdown()
        svc = visitor(relay, path)
        check(wait_until(lambda: history(svc) == "complete"), "a room forgotten with its history starts anew")
    finally:
        end(relay, svc)


def test_more_than_asked_for():
    """An answer that goes on after its limit is throttled; what was dropped is fetched by the pages, not lost."""
    K.REQ_LIMIT, K.BACKFILL_MARGIN, keep = 10, 5, (K.REQ_LIMIT, K.BACKFILL_MARGIN)
    relay, svc = Relay(None).start(), None
    try:
        path = been_there(relay, START)
        relay.events += [message(f"missed {i}", START + 700 + i * 50) for i in range(60)]
        svc = visitor(relay, path, start=False)
        svc._room_pre_decrypt.allow = lambda *a: False
        svc.enable(base.PASS)
        check(wait_until(lambda: history(svc) == "complete", 20), f"it ends (got {history(svc)})")
        check(texts(svc) == everything(60), f"none of 60 is lost (got {len(texts(svc))})")
    finally:
        K.REQ_LIMIT, K.BACKFILL_MARGIN = keep
        if svc:
            svc.shutdown()
        relay.stop()


# ---------------------------------------------------------------------------------------------------------------
# sending: only the full message we signed proves that a relay has it
# ---------------------------------------------------------------------------------------------------------------
def test_stub_of_our_message():
    relay = FakeRelay(ok_policy=lambda ev: (False, "blocked")).start()
    svc = visitor(relay, start=False)
    svc.update_settings(dms_open=True, sync_devices=False)
    svc.enable(base.PASS)
    try:
        check(wait_until(lambda: svc.relay_health()[0]["eose"] and relay.live_subs() >= {ROOM_SUB, DM_SUB}), "connected")
        for scope, sub in (("room", ROOM_SUB), ("dm", DM_SUB)):
            cid = f"message-{scope}-1"
            if scope == "room":
                svc.send_room_message("refused", client_id=cid)
            else:
                svc.send_dm(PK_B, "refused", client_id=cid)
            row = svc.outbox.get(cid)
            check(row["state"] == "refused", f"{scope}: every relay said no")
            wrap = json.loads(row["wraps_json"])[0]
            for bad in ({"id": wrap["id"]}, {**wrap, "sig": "00" * 64}, {**wrap, "content": wrap["content"][:-4] + "AAA="}, {**wrap, "created_at": wrap["created_at"] + 1},
                        {k: v for k, v in wrap.items() if k != "sig"}):
                relay.push_raw(json.dumps(["EVENT", sub, bad]))
            relay.push_raw(json.dumps(["EVENT", "somewhere", wrap]))
            relay.push_raw(json.dumps(["EVENT", "dm_relays", wrap]))
            relay.add_event(message(f"marker {scope}", NOW - 3))
            check(wait_until(lambda scope=scope: f"marker {scope}" in texts(svc)), "all of it was read")
            now = svc.outbox.get(cid)
            check(now["state"] == "refused" and now["wraps_json"] == row["wraps_json"] and svc.send_state(client_id=cid)["can_retry"],
                  f"{scope}: a stub or a changed copy proves nothing (got {now['state']})")
            if scope == "room":
                relay.push_raw(json.dumps(["EVENT", sub, wrap]))
                check(wait_until(lambda cid=cid: svc.outbox.get(cid)["state"] == "accepted"), "the full message comes back: accepted")
    finally:
        end(relay, svc)


if __name__ == "__main__":
    import os
    for t in [v for k, v in list(globals().items()) if k.startswith("test_") and callable(v)]:
        t0 = time.monotonic()
        t()
        if os.environ.get("CHAT_TEST_TIMES"):
            print(f"{t.__name__} {time.monotonic() - t0:.1f} s")
    done("test_chat_door")
