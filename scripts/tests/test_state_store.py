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
import server
import state_store

server.log = lambda *_: None
srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
file = server.STATE_FILE
assert file.is_relative_to(TMP_LOCAL)


def request(data=None, base="", operation="a", action="save", path="/api/state", delta=False):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=6)
    headers = {"Content-Type": "application/json", "X-State-Base": base, "X-State-Op": operation, "X-State-Action": action}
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
path_open = server.Path.open


def read_only(path, mode="r", *args, **kwargs):
    if path.name == ".state-lock" and mode == "a+b":
        raise PermissionError(13, "Access is denied.")
    return path_open(path, mode, *args, **kwargs)


with patch.object(server.Path, "open", read_only):
    check(request()[2] == first and request()[1]["groups"] == draft["groups"], "read-only lock still allows viewing")
    denied = request({**draft, "_rev": 1}, first)
    check(denied[0] == 503 and "read-only" in denied[1]["detail"] and ".." not in denied[1]["detail"],
          "read-only writes explain how to retry")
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
    check(request()[2] == original_token, "copied root keeps identity")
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
check(sum(r.get("kind") in ("update", "newer") for r in rows) == 3 and
      sum(r.get("kind") in ("delete", "layout") for r in rows) == 25 and
      any(r.get("kind") == "layout" for r in rows), "keep 3 updates and 25 operations including rare kinds")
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

srv.shutdown()
srv.server_close()
done("test_state_store")
