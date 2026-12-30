"""Real HTTP, only an isolated root. Keep tagged compatibility and fault checks here."""
import http.client
import json
import os
import shutil
import sys
import threading
from unittest.mock import DEFAULT
from unittest.mock import patch

from _common import TMP_LOCAL, check, done
import project_check
import server
import state_store

server.log = lambda *_: None
srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
file = server.STATE_FILE
assert file.resolve().is_relative_to(TMP_LOCAL.resolve())


def request(data=None, base="", operation="a", action="save", path="/api/state", delta=False):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=6)
    headers = {"Content-Type": "application/json", "X-State-Base": base, "X-State-Op": operation, "X-State-Action": action, "X-Dashboards": "built"}
    if delta:
        headers["X-State-Delta"] = "1"
    c.request("PUT" if data is not None else "GET", path, json.dumps(data) if data is not None else None, headers)
    response = c.getresponse()
    body = json.loads(response.read())
    c.close()
    return response.status, body, response.getheader("X-State-Base")


code, initial, base = request()
check(code == 200 and base and not initial, "fresh root has a write identity")
with state_store.locked(file.parent.parent / "other" / "state", server._state_lock) as other:
    check(other != base.split(".")[0], "different data roots have different opaque profile identities")
draft = {"v": 4, "uidrev": "1.9.2", "groups": {"one": {"Symbol": "A"}}}
check(request({**draft, "_rev": 9}, base)[0] == 409, "reject stale revision against empty store")
real = server.atomic_write


def interrupt(path, *args, **kw):
    if path == file:
        raise OSError(28, "full")
    real(path, *args, **kw)


with patch.object(server, "atomic_write", interrupt):
    check(request(draft, base)[0] == 503 and request() == (200, {}, base), "failed first save stays fresh")
code, receipt, first = request(draft, base)
check(code == 200 and receipt["rev"] == 1 and first != base, "bound save returns next token")
lock = file.parent.parent / ".state-lock"
lock.chmod(0o444)  # really read-only: a refusal that shows no such mark is a busy file, see test_state_holds
try:
    check(request()[2] == first and request()[1]["groups"] == draft["groups"], "read-only lock still allows viewing")
    denied = request({**draft, "_rev": 1}, first)
    check(denied[0] == 503 and "read-only" in denied[1]["detail"] and ".." not in denied[1]["detail"],
          "read-only writes explain how to retry")
finally:
    lock.chmod(0o666)
for path in (["_generation"], ["private", "__proto__"], ["dashboards", "bad"]):
    patch_doc = {"_rev": 1, "changes": [[path, "bad"]]}
    check(request(patch_doc, first, delta=True)[0] == 400 and request()[2] == first, "delta validates paths and shape")
check(request(draft, base)[0] == 409 and request()[1]["_op"] == "a", "lost reply identified on readback")
second = {**draft, "_rev": 1, "ui": {"addr": False}}
check(request(second, base, "b")[0] == 409, "reject token mismatch even at same revision")
check(request(second, "", "b")[0] != 200, "unbound page cannot overwrite bound state")
with patch.object(state_store, "WAIT", 0.05), server._state_lock:
    check(request(second, first, "b")[0] == 503, "busy writer times out")
code, receipt, token = request(second, first, "b")
check(code == 200 and receipt["rev"] == 2 and token != first, "lock released")
candidate = {**draft, "_rev": 2, "ui": {"addr": True}, "private": {"v": 1, "notes": {"bad": "no"}}}
check(request(candidate, token, "x", "import")[0] == 400, "layout import cannot smuggle private fields or consent")
candidate.pop("private")
check(request(candidate, token, "x", "import")[0] == 400, "import cannot change consent alone")
check(request({**candidate, "ui": {"addr": 1}}, token)[0] == 400, "history setting must be boolean")
candidate["ui"]["addr"] = False
with patch.object(state_store, "preserve", side_effect=OSError(28, "full")):
    check(request(candidate, token, "x", "import")[0] == 503 and request()[2] == token, "missing preimage aborts import")
file.write_bytes(b"{")
with patch.object(server, "atomic_write", side_effect=OSError(28, "full")):
    check(request()[0] == 503 and file.read_bytes() == b"{", "repair failure keeps damaged file in place")
check(request()[1]["groups"] == draft["groups"], "repair remains possible")
file.unlink()
check(request()[0] == 503 and request(second, token)[0] == 503 and not file.exists(), "missing state blocks defaults")

missing = request()
check(missing[1]["missing"] and missing[2], "missing file offers a scoped recovery")
code, reply, restored = request({}, missing[2], "restore", "recover")
check(code == 200 and request()[1]["groups"] == draft["groups"], "latest good copy recovered")
check(request({}, missing[2], "erase", "fresh")[0] == 409, "stale fresh start cannot clear recovered work")
file.unlink()
daily = list(server._backups())
check(request({}, request()[2], "new", "fresh")[0] == 200 and not request()[1].get("groups")
      and daily == server._backups(), "fresh start keeps recovery sources")

extras = ("chart-drawings.json", "update-prefs.json", "state.20260102.bak.json",
          "state.corrupt-123456789.json", "chart-drawings.corrupt-20260102-030405.json")
for name in (*extras, "api_keys.env", "unknown.json"):
    (file.parent / name).write_bytes(json.dumps({"file": name}).encode())
old = {**draft, "_rev": 11, "_generation": "fresh", "private": {"v": 1, "notes": {"ONE": "prior"}},
       "dashboards": {"user:one": {"id": "user:one", "name": "One", "source": "user", "groups": [],
                                  "tabs": [{"id": "t", "name": "Main", "items": []}]}}}
file.write_text(json.dumps(old), encoding="utf-8")
key = server.snapshot_before_update()
old_bytes = file.read_bytes()
new = {k: v for k, v in old.items() if k != "_generation"}
new.update(ui={"addr": False}, groups={"two": {"Symbol": "B"}},
           private={"v": 1, "notes": {"ONE": "newer"}, "watchlists": [{"id": "w", "name": "One", "symbols": ["XYZ"]}]})
check(request(new, request()[2], "next")[0] == 200, "first bound save of old state")
latest = request()
prior, newer = server.rollback_19(key, latest[2])
check((prior / "state/state.json").read_bytes() == old_bytes
      and (newer / "state/state.json").read_bytes() == file.read_bytes()
      and all((folder / "state" / name).read_bytes() == (file.parent / name).read_bytes()
              for folder in (prior, newer) for name in extras)
      and not any((folder / "state" / name).exists() for folder in (prior, newer)
                  for name in ("api_keys.env", "unknown.json")), "rollback keeps matching data and newer work apart, excludes keys")
if "--tagged" in sys.argv:
    # CI can be shallow. Run this additional rehearsal in a checkout with release tags.
    import subprocess
    import zipfile

    tag = file.parent.parent / "tag"
    archive = tag.with_suffix(".zip")
    subprocess.run(["git", "archive", "-o", str(archive), "v1.9.0", "terminal", "scripts"], check=True)
    with zipfile.ZipFile(archive) as z:
        z.extractall(tag)
    reader = """import sys,json,os
sys.path[:0] = ["terminal", "scripts"]
import server
obj, notice = server.load_state()
assert obj == json.loads(sys.stdin.read()) and not notice
assert server.validate_state(obj, stored=True) is None
assert server.STATE_FILE.parent.parent.resolve() == server.Path(os.environ["TERMINAL_LOCAL_DIR"]).resolve()
"""
    assert latest[1]["_generation"] == "fresh" and latest[1]["_op"] == "next" and latest[1]["_savedRev"] == 12
    for root in (file.parent.parent, prior, newer):
        raw = (root / "state/state.json").read_bytes()
        subprocess.run([sys.executable, "-B", "-c", reader], cwd=tag, input=raw, check=True,
                       env=dict(os.environ, TERMINAL_LOCAL_DIR=str(root.resolve())))
        check(raw == (root / "state/state.json").read_bytes(), "tagged reader retains every field")
    print("Tagged 1.9 opened live, rollback and newer trees")
listing = request(path="/api/state/snapshots")[1]
check(any(item["id"] == key for item in listing), "snapshot is listed")
layout = request(path="/api/state/snapshots/" + key)[1]
check("private" not in layout and layout["groups"] == old["groups"], "preview is layout only")
work = request(path="/api/state/snapshots/" + newer.name + "/work")[1]
check(work.get("private") == new["private"] and work["groups"] == new["groups"] and
      "addr" not in work.get("ui", {}), "newer copy offers both parts without consent")
proposal = {**layout, "private": new["private"], "_rev": latest[1]["_rev"]}
before = file.read_bytes()
with patch.object(server, "atomic_write", interrupt):
    check(request(proposal, latest[2], "apply", "layout")[0] == 503 and file.read_bytes() == before,
          "interrupted restore retains old live bytes")
check(request(proposal, latest[2], "apply", "layout")[0] == 200, "layout restore")
for _ in range(2):
    reopened = request()[1]
    check(reopened["ui"]["addr"] is False, "restore of layout without preferences keeps history disabled")
    check(reopened["_rev"] == 13 and reopened["private"] == new["private"] and reopened["groups"] == old["groups"],
          "reopen only sees restored layout with latest private work")
check(request(proposal, latest[2], "again", "layout")[0] == 409, "stale restore cannot replay")
(prior / "state/chart-drawings.json").write_bytes(b"damaged")
check(request(path="/api/state/snapshots/" + key)[0] == 404, "corrupt snapshot cannot be used")

# Only known direct children are ours. Nested and similarly named files are user data.
foreign = [file.parent / "notes.tmp.keep", file.parent / "state.202612311.bak.json",
           file.parent / "state.20260230.bak.json", file.parent / "folder/state.json.20.30.tmp"]
owned = file.parent / "state.json.20.30.tmp"
for p in foreign + [owned]:
    p.parent.mkdir(exist_ok=True)
    p.write_bytes(b"abc")
    os.utime(p, (1, 1))
server.local_paths.prune_local()
server.prune_backups(keep=0)
check(not owned.exists() and all(p.exists() for p in foreign), "pruning requires a recognized owned file")

legacy = {**draft, "extra": float("nan"), "_rev": 5, "colsel": {"d:markets": {"c1": ["Price"]}},
          "private": {"v": 1, "watchlist": "clear"}, "srcsel": {"gone": {}}, "ui": {"addr": False}}
file.write_text(json.dumps(legacy))
check(request({**draft, "_rev": 5, "private": {"v": 1}}, request()[2])[0] == 200
      and b"NaN" not in file.read_bytes() and b"NaN" not in server._backups()[0].read_bytes(),
      "non-finite values become null on save and daily backup")
legacy["extra"] = "opaque"
file.write_text(json.dumps(legacy))
check(request({**draft, "_rev": 5, "private": {"v": 1}}, request()[2])[0] == 200
      and request()[1]["extra"] == "opaque" and not ({"colsel", "srcsel"} & request()[1].keys())
      and request()[1]["private"] == {"v": 1} and request()[1]["ui"]["addr"] is False,
      "absent page fields stay cleared while opaque data and consent survive")
bak = file.parent / "state.20990101.bak.json"
bak.write_bytes(b'{"_rev":9,"dashboards":{},"x":Infinity,"y":-Infinity}')
file.write_bytes(b"{")
offer = request()
check(offer[0] == 503 and offer[1]["repair"] and not offer[1]["missing"] and offer[1]["copy"]["rev"] > 9
      and offer[1]["copy"]["holds"]["dashboards"] and file.read_bytes() == b"{", "a copy newer than the daily one is offered, never skipped")
check(request({}, offer[2], "damaged", "recover")[0] == 200 and request()[1]["_op"] == "damaged"
      and any(p.read_bytes() == b"{" for p in file.parent.glob("state.corrupt-*.json")), "a damaged file is kept aside when a copy replaces it")
bak.write_bytes(b'{"_rev":99999999999998,"dashboards":{},"x":Infinity,"y":-Infinity}')
file.write_bytes(b"{")
check(request()[1].get("_generation") and b"Infinity" not in file.read_bytes(), "old daily repair changes generation")
file.unlink()
bak.write_bytes(b'{"_rev":99999999999999,"dashboards":{},"x":NaN}')
check(request({}, request()[2], "daily", "recover")[0] == 200 and request()[1]["x"] is None,
      "missing file recovered from non-finite daily backup")
mapped = OSError("mapped")
mapped.winerror = 1224
with patch.object(state_store, "replace", wraps=state_store.replace, side_effect=[mapped, DEFAULT]) as move:
    target = file.parent / "mapping-test"
    server.atomic_write(target, "{}")
    check(move.call_count == 2 and target.read_bytes() == b"{}", "retry a mapped file on Windows")

root = file.parent.parent
original_token = request()[2]
moved = root / "moved"
for name in ("state", "recovery"):
    shutil.copytree(root / name, moved / name)
shutil.copyfile(root / ".state-lock", moved / ".state-lock")
with patch.object(server, "STATE_DIR", moved / "state"), patch.object(server, "STATE_FILE", moved / "state/state.json"):
    update = next(row["id"] for row in server._snapshot_list("") if row["kind"] == "update" and row["id"] != key)
    copied = request()
    before = server.STATE_FILE.read_bytes()
    check(copied[2].split(".")[0] != original_token.split(".")[0]
          and request({"v": 4, "_rev": copied[1]["_rev"]}, original_token, "cross")[0] == 409
          and server.STATE_FILE.read_bytes() == before, "a page of the first folder cannot write into its copy")
    check(not any(row.get("earlier") for row in server._snapshot_list("")), "copies belong to the moved folder too")
    prior_copy, later_copy = server.rollback_19(update, request()[2])
    check(prior_copy.exists() and later_copy.exists(), "rollback after moving local")
    (moved / ".state-lock").unlink()
    with patch.object(state_store, "_inventory", side_effect=AssertionError("hashed on list")):
        check(all(row.get("earlier") or row.get("damaged") for row in server._snapshot_list("")),
              "list manifests only and flag earlier folder after secret loss")
    server.STATE_FILE.unlink()
    check(request({}, request()[2], "move", "recover")[0] == 200 and request()[1]["_op"] == "move"
          and request()[1]["_rev"] > 100000000000000, "recover verified earlier snapshot after move")

copies = state_store.recovery(file.parent)
orphan = copies / "1-1234567890abcdef"
orphan.mkdir()
os.utime(orphan, (1, 1))
foreign = copies / "2-1234567890abcdef"
foreign.mkdir()
(foreign / "manifest.json").write_text("{}")
fresh = copies / "3-1234567890abcdef"
fresh.mkdir()
for i in range(29):
    doc = state_store.snapshot_before_update(file.parent, base.split(".")[0], {}, real, kind="delete")
    state_store.prune(file.parent, {doc})
for i in range(4):
    server.snapshot_before_update()
rows = server._snapshot_list("")
check(sum(r.get("kind") == "update" for r in rows) == 3 + 2 and key in {r["id"] for r in rows} and sum(r.get("kind") == "newer" for r in rows) == 1 and
      sum(r.get("kind") in ("delete", "layout") for r in rows) == 25 and
      any(r.get("kind") == "layout" for r in rows), "keep 3 updates, the newest of each version, the oldest one, and 25 operations including rare kinds")
check(not orphan.exists() and fresh.exists() and foreign.exists() and
      any(r["id"] == foreign.name and r.get("damaged") for r in rows), "name damaged copies and prune old orphans only")
with patch.object(state_store, "COPY_BYTES", 1):
    state_store.prune(file.parent, {doc})
check(sum(r.get("kind") == "delete" for r in server._snapshot_list("")) == 1 and (copies / doc).exists(),
      "byte cap keeps newest of kind")
before = set(copies.iterdir())
with patch.object(state_store.os, "fsync", side_effect=OSError(28, "no space")):
    try:
        server.snapshot_before_update()
    except OSError:
        failed = True
    else:
        failed = False
    check(failed and set(copies.iterdir()) == before, "failed snapshot leaves no partial files")



# Clean-up never takes the only other version, whatever the clock said when a copy was made.
def installed(name):
    base = root / name / "state"
    base.mkdir(parents=True)
    return patch.multiple(server, STATE_DIR=base, STATE_FILE=base / "state.json")


def kinds():
    return {row["id"]: row["kind"] for row in server._snapshot_list("")}


def bound(operation, action="save", **fields):
    now = request()
    doc = {k: v for k, v in now[1].items() if not k.startswith("_") or k == "_rev"}
    return request({**doc, **fields}, now[2], operation, action)


with installed("versions"):
    server.STATE_FILE.write_text(json.dumps({**draft, "_rev": 3}), encoding="utf-8")
    upd19 = server.snapshot_before_update()
    check(bound("work", groups={"two": {"Symbol": "B"}})[0] == 200, "work in the new version")
    newer20 = server.rollback_19(upd19, request()[2])[1].name
    for i in range(5):
        bound(f"more{i}", groups={"two": {"Symbol": f"N{i}"}})
        last = server.snapshot_before_update()
    left = kinds()
    prior = [k for k in left if request(path="/api/state/snapshots/" + k)[1]["groups"] == draft["groups"]]
    # Two of the older version: the oldest copy of all and the newest one, which the first save here made.
    check({newer20, last, upd19} <= left.keys() and [left[k] for k in prior] == ["update"] * 2 and list(left.values()).count("update") == 5,
          "repeated updates keep the older and the only newer copy")
    old = json.loads(server.STATE_FILE.read_text(encoding="utf-8"))
    old["_rev"] += 1  # the older program saved again and left our receipt as it was
    server.STATE_FILE.write_text(json.dumps(old), encoding="utf-8")
    known = set(kinds())
    bound("return", "delete")
    returned = next(k for k, kind in kinds().items() if k not in known and kind == "delete")
    for i in range(27):
        bound(f"del{i}", "delete")
    check(returned in kinds() and sum(v == "delete" for v in kinds().values()) == 25,
          "operations keep the last copy of work done in the older version")

# The copy of the older program outlives every repair: the stamp of 2.0 moves with the work, and work that never had one gets none.
def stamp():
    now = json.loads(server.STATE_FILE.read_text(encoding="utf-8"))
    return now.get("_savedRev") == now["_rev"] and now.get("_app")


def outlived(name, prepare, stamped):
    with installed(name):
        server.STATE_FILE.write_text(json.dumps({**draft, "_rev": 5}), encoding="utf-8")
        k19 = server.snapshot_before_update()
        prepare(k19)
        check(stamp() == (server.VERSION if stamped else False), f"{name}: stamped only when 2.0 saved it")
        for _ in range(5):
            key = server.snapshot_before_update()
        rows = {row["id"]: row for row in server._snapshot_list("")}
        check(k19 in rows and rows[key].get("app") == (server.VERSION if stamped else None), f"{name}: the older program's copy stays")
        check(bound("after", groups={"two": {"Symbol": "C"}})[0] == 200 and stamp() == server.VERSION, f"{name}: the next save stamps it")
        for _ in range(5):
            server.snapshot_before_update()
        check(k19 in kinds(), f"{name}: and it still stays")


def repaired(action, after=()):
    def prepare(_):
        bound("work", groups={"two": {"Symbol": "B"}})
        for op in after:
            bound(op, "delete")
        server.STATE_FILE.unlink()
        check(request({}, request()[2], "fix", action)[0] == 200, f"repair by {action}")
    return prepare


def daily(source):
    def prepare(_):
        bound("work", groups={"two": {"Symbol": "B"}})
        good = json.loads(server.STATE_FILE.read_text(encoding="utf-8"))
        if source == "1.9":  # the older program saved on: it keeps both stamps and only moves the revision
            good["_rev"] += 1
        for path in server._backups():
            path.unlink()
        (server.STATE_DIR / "state.20990101.bak.json").write_text(json.dumps(good), encoding="utf-8")
        server.STATE_FILE.write_bytes(b"{")
        check(request()[0] == 200 and request()[1]["_rev"] > 10**11, f"repair from the daily copy of {source}")
    return prepare


outlived("recovered", repaired("recover", ["del"]), True)
outlived("recovered19", repaired("recover"), False)
outlived("startfresh", repaired("fresh"), True)
outlived("daily20", daily("2.0"), True)
outlived("daily19", daily("1.9"), False)

real_time = state_store.time.time_ns
for label, shift in (("fast", 86400 * 10**9), ("short", 946684800 * 10**9 - real_time())):
    with installed(label):
        server.STATE_FILE.write_text(json.dumps({**draft, "_rev": 1}), encoding="utf-8")
        bound("first")
        with patch.object(state_store.time, "time_ns", lambda: real_time() + shift):
            for i in range(26):
                bound(f"old{i}", "delete")
                if i > 22:
                    server.snapshot_before_update()
        fresh_copies = []
        for i in range(3):
            seen = set(kinds())
            bound(f"new{i}", "delete")
            server.snapshot_before_update()
            fresh_copies += set(kinds()) - seen
        listed = list(kinds())
        check(len(fresh_copies) == 6 and set(fresh_copies) == set(listed[:6]), label + " clock never ranks an old copy ahead")
        folder = state_store.recovery(server.STATE_DIR)
        for i, copy in enumerate(reversed(listed)):  # the two oldest get an unclear place
            if i < 2:
                doc = json.loads((folder / copy / "manifest.json").read_bytes())
                doc.pop("seq", 0) if i else doc.update(seq=10**6)
                (folder / copy / "manifest.json").write_text(json.dumps(doc), encoding="utf-8")
        twin = json.loads((folder / listed[7] / "manifest.json").read_bytes())
        twin["seq"] = 10**6
        (folder / listed[7] / "manifest.json").write_text(json.dumps(twin), encoding="utf-8")
        for i in range(30):
            bound(f"later{i}", "delete")
        check({listed[7], listed[-1], listed[-2]} <= kinds().keys(), label + " clock, unclear order is kept")

# Another process holds the lock, or a scanner holds a copy. Reading goes on, or says busy, and never says damaged.
with installed("held"):
    server.STATE_FILE.write_text(json.dumps({**draft, "_rev": 1}), encoding="utf-8")
    bound("first")
    bound("second", "delete")
    held = next(iter(kinds()))
    quiet = request()
    with patch.object(state_store, "WAIT", 0.05), state_store.locked(server.STATE_DIR, threading.Lock()):
        listing = request(path="/api/state/snapshots")
        check(listing[0] == 200 and not any(row.get("damaged") or row["earlier"] for row in listing[1]), "list while saving")
        check(request(path=f"/api/state/snapshots/{held}/work")[0] == 200, "open a copy while saving")
        check(request() == quiet, "read the saved work while saving")
        writing = request({**draft, "_rev": quiet[1]["_rev"]}, quiet[2], "late")
        check(writing[0] == 503 and writing[1]["busy"], "a second writer is told to wait")
    read_bytes = server.Path.read_bytes

    def scanner(name):
        def read(path):
            if path.name == name:
                raise PermissionError(13, "held")
            return read_bytes(path)
        return patch.object(server.Path, "read_bytes", read)

    with scanner("manifest.json"):
        answers = [request(path="/api/state/snapshots" + rest) for rest in ("", f"/{held}/work")]
        check(all(a[0] == 503 and a[1]["busy"] for a in answers), "a held manifest is busy, not damaged")
    with scanner("state.json"):
        copy = request(path=f"/api/state/snapshots/{held}/work")
        now = request()
        check(copy[0] == 503 and copy[1]["busy"] and now[0] == 503 and now[1]["busy"] and not now[1].get("state_unreadable"),
              "a held file is busy, not unreadable")
    check(request() == quiet and not list(server.STATE_DIR.glob("state.corrupt-*")), "a held file is never replaced")
    server.STATE_FILE.unlink()
    lost = request()
    with scanner("state.json"):
        check(request({}, lost[2], "wait", "recover")[1].get("busy") and not server.STATE_FILE.exists(),
              "recovery waits for a held copy instead of taking an older one")
    away = request(path="/api/state/snapshots/1-1234567890abcdef/work")
    check(away[0] == 404 and away[1]["gone"], "a cleaned away copy is named as such")
    (state_store.recovery(server.STATE_DIR) / held / "state/state.json").write_bytes(b"{")
    broken = request(path=f"/api/state/snapshots/{held}/work")
    check(broken[0] == 404 and not broken[1]["gone"], "a damaged copy is still named damaged")

# The newest copy's manifest is held while another copy is made: its number is not given twice, also by a program that has just started.
with installed("numbers"):
    server.STATE_FILE.write_text(json.dumps({**draft, "_rev": 1}), encoding="utf-8")
    for i in range(3):
        bound(f"copy{i}", "delete")
    root, opened = state_store.recovery(server.STATE_DIR), state_store._manifest

    def numbers():
        return sorted(json.loads(p.read_bytes()).get("seq", 0) for p in root.glob("*/manifest.json"))

    def newest_held(folder):
        doc = opened(folder)
        if doc.get("seq") == held_seq:
            raise state_store.in_use(folder / "manifest.json")
        return doc
    for fresh in (False, True):
        held_seq = numbers()[-1]
        if fresh:
            state_store._numbers.clear()
        with patch.object(state_store, "_manifest", newest_held):
            bound(f"held{fresh}", "delete")
        check(len(set(numbers())) == len(numbers()) and numbers()[-1] > held_seq, f"every copy has a number of its own ({numbers()})")

# A damaged file that cannot be replaced yet is looked at again and again, and kept aside once.
with installed("damage"):
    server.STATE_FILE.write_text(json.dumps({**draft, "_rev": 1}), encoding="utf-8")
    (server.STATE_DIR / "state.20990101.bak.json").write_text(json.dumps({**draft, "_rev": 5}), encoding="utf-8")
    asides = lambda: list(server.STATE_DIR.glob("state.corrupt-*.json"))  # noqa: E731
    for damage in (b"{", b"{ another"):
        had = len(asides())
        server.STATE_FILE.write_bytes(damage)
        with patch.object(server, "atomic_write", side_effect=PermissionError(13, "held")):
            tries = [request()[0] for _ in range(3)]
        check(tries == [503] * 3 and len(asides()) == had + 1, f"one copy per damage ({tries}, {len(asides()) - had})")
        check(request()[0] == 200 and len(asides()) == had + 1, "and none more when the repair goes through")

# ---- the project check takes what this program writes: its own marks beside the sections are no fault
file.write_text(json.dumps({"v": 4, "dashboards": {}, "_rev": 1, "_savedRev": 1, "_app": "2.0.0"}), encoding="utf-8")
check(project_check.check_owner_state() == ("ok", []), "a state file with the program's own marks is in order")
file.write_text(json.dumps({"v": "4"}), encoding="utf-8")
check(project_check.check_owner_state()[0] == "fail", "a damaged one is not")

srv.shutdown()
srv.server_close()
done("test_state_store")
