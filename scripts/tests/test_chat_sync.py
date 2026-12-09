"""Multi-device sync of Libre Chat (terminal/chat/sync.py and the sync parts of service.py), offline, against the
in-process fake relay of scripts/tests/nostr_fake_relay.py.

Covers: the per-entry merge table (newer wins, older ignored, a newer tombstone deletes, an older tombstone is
ignored, ties settle the same way on every device, unknown keys and malformed entries ignored, far-future stamps
refused); the bundle codec (NIP-44 under the self conversation key, chunks small enough to look like a DM self-copy,
another key cannot open it); the debounce / 24 h schedule with an injected clock, alone and inside the service; two
devices of one key converging over the relay (contacts, mutes, rooms with private room secrets and their owner,
dm_strangers, card_epoch, then tombstones); a sync rumor sealed by another key refused; sync_devices off ignores
bundles; relays only ever see kind 1059 self wraps; room secrets never in a plaintext file, log line or answer.
"""

import hashlib
import json
import logging
import os
import threading
import time
from pathlib import Path

from _common import check, done, make_tmp_dir

os.environ["TERMINAL_CHAT_ALLOW_LOCAL_WS"] = "1"   # the fake relay listens on ws://127.0.0.1

import local_paths  # noqa: E402,F401  (temporary local/ folder)

from chat import constants as K  # noqa: E402
from chat import crypto, dm, sync  # noqa: E402
from chat import events as E  # noqa: E402
from chat import room as R  # noqa: E402
from chat.service import ChatService  # noqa: E402

from nostr_fake_relay import FakeRelay  # noqa: E402

BASELINE_THREADS = set(threading.enumerate())
SK_A = hashlib.sha256(b"sync test alice").digest()
SK_B = hashlib.sha256(b"sync test bob").digest()
SK_C = hashlib.sha256(b"sync test carol").digest()
PK_A = crypto.get_public_key(SK_A).hex()
PK_B = crypto.get_public_key(SK_B).hex()
PK_C = crypto.get_public_key(SK_C).hex()
PASS = None if os.name == "nt" else "test passphrase"


class _Capture(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.lines = []

    def emit(self, record):
        try:
            self.lines.append(record.getMessage())
        except Exception:
            self.lines.append(str(record.msg))


def wait_until(fn, timeout=8.0, step=0.02):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


def make_service(relays, sk, **settings):
    svc = ChatService(make_tmp_dir("chat-sync-"), backoff_base=0.05, backoff_max=0.2)
    svc.update_settings(relays=[r.url for r in relays], **settings)
    svc.import_identity(sk.hex(), PASS)
    return svc


def connected(svc, urls, timeout=8.0):
    def ok():
        h = {x["url"]: x for x in svc.relay_health()}
        return all(h.get(u, {}).get("connected") and h.get(u, {}).get("eose") for u in urls)
    return wait_until(ok, timeout)


def by_text(svc, scope, text):
    return next((x for x in svc.wait_for_events(0, scope=scope, limit=1000)["events"] if x["content"] == text), None)


def secret_forms(secret: bytes, name: str, owner: str | None) -> list[bytes]:
    """Every plain spelling of a room secret: hex (both cases) and the invite codes that carry it."""
    codes = [R.encode_invite(secret, ""), R.encode_invite(secret, name)]
    if owner:
        codes += [R.encode_invite(secret, name, owner=owner), R.encode_invite(secret, "", owner=owner)]
    forms = [secret.hex(), secret.hex().upper()] + codes + [c.upper() for c in codes]
    return [f.encode("utf-8") for f in forms] + [secret]


def files_free_of(folder, forms) -> list[str]:
    """Files under folder holding one of the forms (raw bytes, WAL and journal files included)."""
    bad = []
    for root, _dirs, files in os.walk(folder):
        for f in files:
            p = os.path.join(root, f)
            try:
                data = Path(p).read_bytes()
            except OSError:
                continue
            if any(x in data for x in forms):
                bad.append(f)
    return bad


# ---------------------------------------------------------------------------------------------- pure library
def test_merge_table():
    now = 1_800_000_000
    v1 = {"nickname": "Bob", "note": "", "origin": ""}
    v2 = {"nickname": "Robert", "note": "desk", "origin": ""}
    local = {
        "contact:" + "a" * 64: sync.ledger_entry(v1, 100),
        "contact:" + "b" * 64: sync.ledger_entry(v1, 100),
        "contact:" + "c" * 64: sync.ledger_entry(v1, 100),
        "contact:" + "d" * 64: sync.ledger_entry(v1, 100),
        "contact:" + "e" * 64: sync.ledger_entry(None, 200, deleted=True),
        "contact:" + "f" * 64: sync.ledger_entry(None, 200, deleted=True),
        "setting:dm_strangers": sync.ledger_entry("requests", 0),
    }
    incoming = {
        "contact:" + "a" * 64: sync.wire_entry(v2, 200),                    # newer value: wins
        "contact:" + "b" * 64: sync.wire_entry(v2, 50),                     # older value: ignored
        "contact:" + "c" * 64: sync.wire_entry(None, 200, deleted=True),    # newer tombstone: deletes
        "contact:" + "d" * 64: sync.wire_entry(None, 50, deleted=True),     # older tombstone: ignored
        "contact:" + "e" * 64: sync.wire_entry(v2, 150),                    # older than the local tombstone: ignored
        "contact:" + "f" * 64: sync.wire_entry(v2, 250),                    # newer than the local tombstone: back
        "contact:" + "1" * 64: sync.wire_entry(v1, 10),                     # unknown here: taken
        "frobnicate:x": sync.wire_entry("y", 300),                          # unknown section: ignored
        "setting:colour": sync.wire_entry("red", 300),                      # unknown setting: ignored
        "contact:not-a-key": sync.wire_entry(v1, 300),                      # malformed key: ignored
        "contact:" + "2" * 64: {"value": v1, "updated_at": "soon", "deleted": False},   # malformed entry
        "contact:" + "3" * 64: {"value": v1, "updated_at": 100},                         # missing field
        "contact:" + "4" * 64: sync.wire_entry(v1, now + 3600),             # far future: refused
        "setting:dm_strangers": sync.wire_entry("drop", 1),
    }
    got = sync.merge(local, incoming, now)
    check(set(got) == {"contact:" + "a" * 64, "contact:" + "c" * 64, "contact:" + "f" * 64, "contact:" + "1" * 64,
                       "setting:dm_strangers"}, f"merge picks exactly the winning entries (got {sorted(got)})")
    check(got["contact:" + "a" * 64]["value"] == v2 and not got["contact:" + "a" * 64]["deleted"], "newer value wins")
    check(got["contact:" + "c" * 64]["deleted"] and got["contact:" + "c" * 64]["updated_at"] == 200,
          "newer tombstone deletes")
    check(got["contact:" + "f" * 64]["value"] == v2, "a value newer than a tombstone brings the entry back")
    check(got["setting:dm_strangers"]["value"] == "drop", "a deliberate setting beats an untouched default (stamp 0)")

    # ties settle identically whichever device merges
    ka = "contact:" + "5" * 64
    x, y = {"nickname": "X", "note": "", "origin": ""}, {"nickname": "Y", "note": "", "origin": ""}
    one = sync.merge({ka: sync.ledger_entry(x, 300)}, {ka: sync.wire_entry(y, 300)}, now)
    two = sync.merge({ka: sync.ledger_entry(y, 300)}, {ka: sync.wire_entry(x, 300)}, now)
    winner = y if one else x
    check(bool(one) != bool(two) and (one or two)[ka]["value"] == winner, "an equal stamp resolves the same everywhere")
    tomb = sync.merge({ka: sync.ledger_entry(x, 300)}, {ka: sync.wire_entry(None, 300, deleted=True)}, now)
    check(ka in tomb, "on an equal stamp the tombstone wins")
    same = sync.merge({ka: sync.ledger_entry(x, 300)}, {ka: sync.wire_entry(x, 300)}, now)
    check(same == {}, "the same entry again changes nothing")

    # values are checked per section
    bad = sync.merge({}, {"room:" + "6" * 64: sync.wire_entry({"kind": "private", "name": "x", "secret": "zz"}, 5),
                          "setting:card_epoch": sync.wire_entry(-1, 5),
                          "setting:dm_strangers": sync.wire_entry("everyone", 5),
                          "mute:pubkey:" + "7" * 64: sync.wire_entry({"reason": "r"}, 5),
                          "mute:colour:red": sync.wire_entry({"reason": ""}, 5)}, now)
    check(set(bad) == {"mute:pubkey:" + "7" * 64}, f"bad values and unknown mute kinds ignored (got {sorted(bad)})")


def test_codec():
    conv = sync.self_conversation_key(SK_A)
    base = dm.dm_conversation_key(SK_A, PK_A)
    check(conv != base and len(conv) == 32 and conv == sync.crypto.hkdf_expand(sync.crypto.hkdf_extract(b"libre-terminal/sync/v1", base), b"sync-bundle", 32),
          "the bundle key is derived from the self conversation key under its own label (never the self-DM key)")
    entries = {f"contact:{i:064x}": sync.wire_entry({"nickname": f"Friend {i} ✓", "note": "n" * 200, "origin": ""},
                                                     1_700_000_000 + i) for i in range(60)}
    entries["setting:card_epoch"] = sync.wire_entry(3, 1_700_000_100)
    chunks = sync.encode_chunks(entries, conv)
    check(len(chunks) > 1, f"a large bundle is split into chunks (got {len(chunks)})")
    back = {}
    for c in chunks:
        back.update(sync.decode_payload(c, conv, now=1_800_000_000))
    check(back == entries, "chunks decode back to the whole bundle")
    for c in chunks:
        rumor, wrap = sync.wrap_sync(SK_A, c)
        ok, why = E.validate_event(wrap)
        check(ok and wrap["kind"] == K.KIND_GIFT_WRAP and wrap["tags"] == [["p", PK_A]], f"a valid self wrap ({why})")
        check(len(json.dumps(wrap)) <= 8192, f"a sync wrap stays DM-sized (got {len(json.dumps(wrap))} bytes)")
        check(rumor["kind"] == K.KIND_SYNC and rumor["pubkey"] == PK_A, "the rumor is a sync rumor by the owner")
        opened = dm.unwrap_dm(SK_A, wrap, kinds=(K.KIND_DM, K.KIND_SYNC))
        check(opened["seal_pubkey"] == PK_A and opened["rumor"]["content"] == c, "the owner's devices open it")
        try:
            dm.unwrap_dm(SK_A, wrap)
            check(False, "a plain DM reader (and every earlier version) refuses a sync rumor")
        except dm.DMInvalidError:
            check(True, "a plain DM reader (and every earlier version) refuses a sync rumor")
    try:
        sync.decode_payload(chunks[0], dm.dm_conversation_key(SK_B, PK_A), now=1_800_000_000)
        check(False, "another key cannot open a bundle")
    except sync.SyncError:
        check(True, "another key cannot open a bundle")
    for junk in ("", "x" * 40, crypto.nip44_encrypt("[]", conv), crypto.nip44_encrypt('{"v":2,"e":{}}', conv)):
        try:
            sync.decode_payload(junk, conv, now=1_800_000_000)
            check(False, "a malformed bundle is refused")
        except sync.SyncError:
            check(True, "a malformed bundle is refused")


def test_schedule():
    t0 = 1_800_000_000
    s = sync.SyncSchedule(debounce=10, max_delay=60, full_every=86400, retry=30, last_full=t0)
    check(s.due(t0 + 5) is None, "nothing due right after a full publish")
    s.changed(t0 + 100)
    check(s.due(t0 + 105) is None, "a change waits for the debounce")
    s.changed(t0 + 108)
    check(s.due(t0 + 115) is None, "a later change restarts the debounce")
    check(s.due(t0 + 118) == "delta", "quiet for the debounce: a delta is due")
    s.published("delta", t0 + 118)
    check(s.due(t0 + 200) is None, "nothing pending after the delta")
    for i in range(0, 70, 5):                      # steady typing: the max delay still publishes
        s.changed(t0 + 300 + i)
    check(s.due(t0 + 360) == "delta", "a stream of changes publishes after max_delay")
    s.failed(t0 + 360)
    check(s.due(t0 + 370) is None and s.due(t0 + 390) == "delta", "a failed publish retries after the retry delay")
    s.published("delta", t0 + 390)
    check(s.due(t0 + 86399) is None, "no full publish before 24 h")
    check(s.due(t0 + 86400) == "full", "a full publish once every 24 h")
    s.changed(t0 + 86400)
    s.published("full", t0 + 86401)
    check(s.due(t0 + 86500) is None, "a full publish also clears pending changes")
    check(s.due(t0 + 86401 + 86400) == "full", "the next full one 24 h after the last")
    fresh = sync.SyncSchedule(debounce=10, max_delay=60, full_every=86400, retry=30, last_full=0)
    check(fresh.due(t0) == "full", "a device that never published sends a full bundle first")


def test_service_clock():
    """The service's tick with an injected clock: debounce, max delay and the 24 h full bundle."""
    svc = ChatService(make_tmp_dir("chat-sync-clock-"))
    try:
        svc.import_identity(SK_A.hex(), PASS)
        clock = [1_800_000_000.0]
        sent = []
        svc._clock = lambda: clock[0]
        svc._sync_send = lambda kind, now: sent.append((kind, now)) or True
        svc._sync_ready = lambda: True
        svc._sync_schedule = sync.SyncSchedule(last_full=clock[0])
        check(svc._sync_tick() is None and sent == [], "nothing due at start")
        svc.set_contact(PK_B, "Bob")
        clock[0] += 1
        check(svc._sync_tick() is None, "a change waits for the debounce")
        clock[0] += K.SYNC_DEBOUNCE_SEC
        check(svc._sync_tick() == "delta" and sent[-1][0] == "delta", "after the debounce a delta goes out")
        clock[0] += 5
        check(svc._sync_tick() is None, "nothing more without a change")
        svc.update_settings(dm_strangers="drop")
        clock[0] += K.SYNC_DEBOUNCE_SEC + 1
        check(svc._sync_tick() == "delta", "a synced setting counts as a change")
        svc.update_settings(pow_min=3)
        clock[0] += K.SYNC_DEBOUNCE_SEC + 1
        check(svc._sync_tick() is None, "a device-only setting is not synced")
        delta = svc._sync_entries("delta", sent[1][1] - K.SYNC_DEBOUNCE_SEC - 2)
        check(set(delta) == {"setting:dm_strangers"}, f"a delta carries only what changed (got {sorted(delta)})")
        clock[0] = 1_800_000_000 + K.SYNC_FULL_EVERY_SEC
        check(svc._sync_tick() == "full", "the full bundle once a day")
        clock[0] += 60
        check(svc._sync_tick() is None, "and not again the same day")
        svc.update_settings(sync_devices=False)
        svc.set_contact(PK_C, "Carol")
        clock[0] += K.SYNC_FULL_EVERY_SEC * 2
        check(svc._sync_tick() is None, "sync_devices off: nothing is published")
        check([k for k, _ in sent] == ["delta", "delta", "full"], f"publishes (got {sent})")
        svc.update_settings(sync_devices=True)
        clock[0] += K.SYNC_DEBOUNCE_SEC + 1
        check(svc._sync_tick() == "full", "sync back on after two days: the whole bundle goes out")
        delta = svc._sync_entries("delta", sent[2][1] + 1)
        check(set(delta) == {"contact:" + PK_C}, f"the change made while sync was off (got {sorted(delta)})")
        svc.update_settings(sync_devices=False)
        clock[0] += 60
        svc.remove_contact(PK_C)
        clock[0] += 60
        svc.update_settings(sync_devices=True)
        check(svc._sync_tick() is None, "back on: the debounce applies")
        clock[0] += K.SYNC_DEBOUNCE_SEC
        check(svc._sync_tick() == "delta" and sent[-1][0] == "delta", "back on the same day: a delta goes out")
        gone = svc._sync_entries("delta", sent[-2][1])
        check(set(gone) == {"contact:" + PK_C} and gone["contact:" + PK_C]["deleted"],
              f"it carries the tombstone made while sync was off (got {gone})")
    finally:
        svc.shutdown()


# ---------------------------------------------------------------------------------------------- two devices
def test_two_devices():
    cap = _Capture()
    logging.getLogger().addHandler(cap)
    old_level = logging.getLogger().level
    logging.getLogger().setLevel(logging.DEBUG)
    r = FakeRelay().start()
    a1 = make_service([r], SK_A)
    a2 = make_service([r], SK_A)
    bob = make_service([r], SK_B)
    try:
        for s in (a1, a2, bob):
            s.enable()
        check(all(connected(s, [r.url]) for s in (a1, a2, bob)), "all connected")
        check(a1.status()["settings"]["sync_devices"] is True, "sync_devices is on by default")

        a1.set_contact(PK_B, "Bob", "trading desk")
        a1.add_mute("word", "spamword")
        a1.add_mute("pubkey", PK_C)
        desk = a1.create_private_room("Desk")
        rates = a1.join_named_room("rates")
        a1.update_settings(dm_strangers="drop")
        a1.reset_card()
        secret = a1._room_secrets[desk["id"]]
        check(desk["owner"] == PK_A and desk["is_owner"], "the creator is recorded as the owner")
        res = a1.sync_now()
        check(res["wraps"] >= 1 and res["entries"] >= 6, f"a full bundle goes out (got {res})")

        def synced():
            c = a2.store.get_contacts([PK_B]).get(PK_B)
            mutes = {(m["target_type"], m["target"]) for m in a2.store.list_mutes("self")}
            st = a2.status()["settings"]
            return (c and c["nickname"] == "Bob" and c["note"] == "trading desk"
                    and ("word", "spamword") in mutes and ("pubkey", PK_C) in mutes
                    and a2.room_key(desk["id"]) is not None and a2._room_entry(rates["id"]) is not None
                    and st["dm_strangers"] == "drop" and st["card_epoch"] == 1)
        check(wait_until(synced), "the second device takes contacts, mutes, rooms (+ secret), dm_strangers, card_epoch")
        a2room = next(x for x in a2.list_rooms() if x["id"] == desk["id"])
        check(a2room["owner"] == PK_A and a2room["is_owner"] and not a2room["locked"],
              f"the synced private room opens and keeps its owner (got {a2room})")
        check(a2.my_card()["code"] == a1.my_card()["code"], "both devices hand out the same card")

        # relays saw nothing new: only gift wraps addressed to the owner carry the bundle
        own = [e for e in r.events if e.get("kind") == K.KIND_GIFT_WRAP and e.get("tags") == [["p", PK_A]]]
        check(own and {e.get("kind") for e in r.events} <= {K.KIND_GIFT_WRAP, K.KIND_CHANNEL_MESSAGE,
                                                            K.KIND_DM_RELAYS},
              f"only self wraps and room wraps reach the relay (kinds {sorted({e.get('kind') for e in r.events})})")

        # tombstones
        a1.remove_contact(PK_B)
        a1.remove_mute("word", "spamword")
        a1.leave_room(rates["id"])
        a1.sync_now(full=False)
        check(wait_until(lambda: not a2.store.get_contacts([PK_B])
                         and ("word", "spamword") not in {(m["target_type"], m["target"])
                                                          for m in a2.store.list_mutes("self")}
                         and a2._room_entry(rates["id"]) is None),
              "a newer tombstone removes the contact, the mute and the room on the other device")
        check(a2.room_key(desk["id"]) is not None, "what was not removed stays")

        # the other direction, then an older bundle replayed changes nothing
        a2.set_contact(PK_C, "Carol")
        a2.sync_now(full=False)
        check(wait_until(lambda: (a1.store.get_contacts([PK_C]).get(PK_C) or {}).get("nickname") == "Carol"),
              "a change on the second device reaches the first")
        a1.set_contact(PK_C, "Caroline")
        old_bundle = {"contact:" + PK_C: sync.wire_entry({"nickname": "Carol-old", "note": "", "origin": ""}, 1000)}
        a1._sync_apply(old_bundle)
        check(a1.store.get_contacts([PK_C])[PK_C]["nickname"] == "Caroline", "an older entry is ignored")

        # a sync rumor sealed by someone else is refused
        forged_payload = sync.encode_chunks({"contact:" + PK_B: sync.wire_entry(
            {"nickname": "Mallory", "note": "", "origin": ""}, int(time.time()))},
            dm.dm_conversation_key(SK_B, PK_A))[0]
        forged = {"pubkey": PK_B, "created_at": int(time.time()), "kind": K.KIND_SYNC,
                  "tags": [[K.SYNC_TAG, "1"]], "content": forged_payload}
        forged["id"] = crypto.compute_event_id(PK_B, forged["created_at"], forged["kind"], forged["tags"],
                                               forged["content"])
        bob._publish_to(dm.wrap_dm(SK_B, PK_A, forged), [r.url])
        a1.send_dm(PK_B, "marker one")
        check(wait_until(lambda: by_text(a2, "dm", "marker one")), "the marker after the forged bundle arrives")
        check(not a2.store.get_contacts([PK_B]), "a bundle sealed by another key is refused")
        check(a2.sync_rejected >= 1, "and counted")

        # sync off: bundles are ignored
        a2.update_settings(sync_devices=False)
        a1.set_contact(PK_B, "Bob again")
        a1.sync_now(full=False)
        a1.send_dm(PK_B, "marker two")
        check(wait_until(lambda: by_text(a2, "dm", "marker two")), "the marker after the ignored bundle arrives")
        check(not a2.store.get_contacts([PK_B]), "sync_devices off: a bundle is not applied")
        try:
            a2.sync_now()
            check(False, "sync_now refuses while sync is off")
        except ValueError:
            check(True, "sync_now refuses while sync is off")

        # room secrets: never in a plain file, a log line or an answer
        forms = secret_forms(secret, "Desk", PK_A)
        for s in (a1, a2, bob):
            bad = files_free_of(s.store.dir, forms)
            check(not bad, f"no plain room secret in {bad}")
        check(not any(any(f.decode("utf-8", "replace") in line for f in forms if isinstance(f, bytes) and len(f) > 32)
                      for line in cap.lines), "no room secret in any log line")
        for s in (a1, a2):
            blob = json.dumps(s.status()) + json.dumps(s.list_rooms()) + json.dumps(s.wait_for_events(0, limit=1000))
            check(not any(f.decode("utf-8", "replace") in blob for f in forms if len(f) > 32),
                  "no room secret in status, the room list or the feed")
    finally:
        for s in (a1, a2, bob):
            s.shutdown()
        r.stop()
        logging.getLogger().removeHandler(cap)
        logging.getLogger().setLevel(old_level)


if __name__ == "__main__":
    test_merge_table()
    test_codec()
    test_schedule()
    test_service_clock()
    test_two_devices()
    leaked = wait_until(lambda: not [t for t in threading.enumerate() if t not in BASELINE_THREADS and t.is_alive()]
                        or None, 10)
    check(leaked is not False and not [t for t in threading.enumerate() if t not in BASELINE_THREADS and t.is_alive()],
          "no leaked threads")
    done("test_chat_sync")
