"""Libre Chat sending, with the program really killed in the middle (made-up keys, in-process fake relays).

Covers: killed before a relay is asked, after both were asked and after the answers, with no relay, one or both answering,
in a room and in a private thread. After a restart the state shown is the true one, nothing went out by itself, and one
click sends the same signed event again, which the reader gets once.
"""

import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import test_chat_outbox as base
from _common import check, done
from nostr_fake_relay import FakeRelay
from test_chat_outbox import PASS, TEXT, make, seen_by_reader, send, sent_to, wait_until

from chat.relay import RelayPool  # noqa: E402
from chat.service import ChatService  # noqa: E402


def child(path, moment, scope):
    """Send one message and die without any clean-up at that moment."""
    svc = ChatService(path, backoff_base=0.05, backoff_max=0.1)
    svc.unlock_identity(PASS)
    svc.enable()
    urls = [h["url"] for h in svc.relay_health()]
    assert wait_until(lambda: sum(h["eose"] for h in svc.relay_health()) == len(urls)), "connected"
    if moment == "before asking":
        svc.outbox.asked = lambda *a: os._exit(77)
    elif moment == "after asking":
        left, real = [len(urls)], svc.outbox.asked

        def asked(url, eid):                            # both relays are marked, neither has got it
            real(url, eid)
            left[0] -= 1
            if not left[0]:
                os._exit(77)
        svc.outbox.asked = asked
        RelayPool.publish = asks_all_first(RelayPool.publish)
    send(svc, scope)
    time.sleep(0.4)                                     # the second relay's answer
    os._exit(77)


def asks_all_first(real):
    """publish() that marks every relay before the first one gets the event, so that a kill in between is certain."""
    def publish(self, event, relay_urls=None, timeout=4.0, before=None):
        if before is not None:
            for c in self._targets(relay_urls):
                before(c.url, event["id"])
        return real(self, event, relay_urls, timeout, before)
    return publish


def test_killed():
    trials = []
    for scope in ("room", "dm"):
        for moment in ("before asking", "after asking", "after the answer"):
            for answering in (0, 1, 2) if scope == "room" or moment == "after the answer" else (1,):
                trials.append((scope, moment, answering))
    runs = []
    for scope, moment, answering in trials:
        relays = [FakeRelay(ok_policy=(lambda ev: (True, "")) if i < answering else (lambda ev: None)).start() for i in range(2)]
        svc = make(relays, enable=False)
        d = svc.store.dir
        svc.shutdown()
        p = subprocess.Popen([sys.executable, __file__, "--child", str(d), moment, scope], stderr=subprocess.PIPE)
        runs.append((scope, moment, answering, relays, d, p))
    with ThreadPoolExecutor(4) as pool:
        for found in pool.map(lambda run: look(*run), runs):
            for ok, what in found:
                check(ok, what)


def look(scope, moment, answering, relays, d, p):
    """What the next start finds. -> [(ok, what)]."""
    out, want = [], {"before asking": "waiting", "after asking": "unknown", "after the answer": "accepted"}

    def check(ok, what):
        out.append((bool(ok), what))
    label = f"{scope}, killed {moment}, {answering} of 2 relays answer"
    err = p.communicate(timeout=60)[1]
    check(p.returncode == 77, f"{label}: the program was killed ({p.returncode} {err[-300:]})")
    svc = make(relays, path=d, enable=False)
    state = want[moment] if answering or moment != "after the answer" else "unknown"
    row = svc.store.query_events(0, scope)[0]
    got = svc.send_state(client_id="message-0001")
    check(got["state"] == state and got["id"] == row["id"] and row["content"] == TEXT, f"{label}: shown as {state} (got {got})")
    check([m["client_id"] for m in svc.unsettled_sends()] == ([] if state == "accepted" else ["message-0001"]),
          f"{label}: and listed only while no relay accepted it")
    before = [len(sent_to(r)) for r in relays]
    svc.enable()
    check(wait_until(lambda: all(h["eose"] for h in svc.relay_health())), "connected again")
    time.sleep(0.3)
    check([len(sent_to(r)) for r in relays] == before, f"{label}: nothing goes out by itself")
    for r in relays:
        r.ok_policy = None
    first = svc.retry_send("message-0001")["send"]
    check(first["state"] == "accepted", f"{label}: one click and it arrives (got {first})")
    again = send(svc, scope)["send"]
    check(again["state"] == "accepted" and len({e["id"] for r in relays for e in sent_to(r)}) == 1,
          f"{label}: always the same signed event")
    check(seen_by_reader(relays, scope) == 1, f"{label}: the reader sees it once")
    check(sum(r["content"] == TEXT for r in svc.store.query_events(0, scope)) == 1, f"{label}: and so does the sender")
    svc.shutdown()
    [r.stop() for r in relays]
    return out


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child(Path(sys.argv[2]), *sys.argv[3:])
    check(base.K.PUBLISH_WAIT_SEC == 1.0, "the same quick settings as the other suite")
    test_killed()
    done("test_chat_outbox_kill")
