"""The way of a key (terminal/keys_api.py, scripts/apply_keys.py, terminal/redact.py): saved as a mail pasted it, tested
once at a stand-in provider, replaced, cleared for good, and used by the running service only after a real restart.

Made-up keys, stand-in providers on 127.0.0.1 and scratch folders only: no provider is ever asked. Covers: what Save trims
and refuses, only the named key changes, three older backups survive Save, replace, Clear and the start-up apply, Clear
makes no new copy and lists the old ones, removing them is separate and says what did not work, a save killed at every
step leaves whole files, two saves at once (threads and processes) both count, a failed write changes nothing, every
provider answer and failure, no redirect and no second request, pending restarts per key and service, the table of what
needs which key against the installed data packages and the dashboard builder, and a hunt for every key used here in all
answers, logs, errors, thread crashes, file names and files.
"""

import contextlib
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from _common import ROOT, TMP_LOCAL, check, done, make_tmp_dir

SCRATCH_HOME = Path(tempfile.mkdtemp(prefix="home-", dir=TMP_LOCAL))
os.environ["USERPROFILE"] = os.environ["HOME"] = str(SCRATCH_HOME)   # Path.home() -> scratch, never the owner's home
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1"
os.environ["TERMINAL_WITH_V4"] = "0"
for _k in [k for k in os.environ if k.upper().endswith(("API_KEY", "_TOKEN"))]:
    del os.environ[_k]

import keys_api  # noqa: E402
import local_paths  # noqa: E402
import redact  # noqa: E402

HOST = "127.0.0.1:6950"
GOOD = {"Host": HOST, "Origin": "http://" + HOST, "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json"}
check(Path.home().resolve() == SCRATCH_HOME.resolve(), "home is the scratch folder")
local_paths.ensure()
ak = keys_api._apply_keys()
ENV = local_paths.KEYS_FILE
SETTINGS = SCRATCH_HOME / ".openbb_platform" / "user_settings.json"
check(ENV.resolve().is_relative_to(TMP_LOCAL.resolve()), "the key file is a scratch file")

# what the installed data packages ask a key for: read in the background (importing them takes a while). They write settings files
# into their home folder at any moment, so this process gets a home of its own
PACKAGES_HOME = tempfile.mkdtemp(prefix="home-packages-", dir=TMP_LOCAL)
packages = subprocess.Popen([sys.executable, "-B", "-c", """
import json
from openbb_core.app.router import CommandMap
from openbb_core.provider.registry import RegistryLoader
paths = {}
for path, model in CommandMap().commands_model.items():
    paths.setdefault(model, []).append(path.strip('/'))
print('TABLE' + json.dumps([[n, r, bool(f.require_credentials)] for n, p in RegistryLoader.from_extensions().providers.items()
      if p.credentials for m, f in p.fetcher_dict.items() for r in paths.get(m, [])]))
"""], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={**os.environ, "USERPROFILE": PACKAGES_HOME, "HOME": PACKAGES_HOME})

# ---- every answer, printed line and thread crash of this run is kept, and searched for the keys at the end
SEEN: list = []
KEYS: set = set()
_out, _err = sys.stdout, sys.stderr


class Tee(io.TextIOBase):
    def __init__(self, to):
        self.to = to

    def write(self, s):
        SEEN.append(("output", s))
        return self.to.write(s)

    def flush(self):
        self.to.flush()


sys.stdout, sys.stderr = Tee(_out), Tee(_err)
threading.excepthook = lambda a: SEEN.append(("thread crash", "".join(traceback.format_exception(a.exc_type, a.exc_value, a.exc_traceback))))


def key(text):
    text = text.ljust(40, "z")                               # as long as the longest real ones
    KEYS.add(text)
    return text


def call(method="GET", body=None):
    code, headers, obj = keys_api.handle_request(method, "/api/keys", GOOD, HOST, json.dumps(body).encode() if body is not None else b"")
    SEEN.append((f"answer {code}", json.dumps([headers, obj], ensure_ascii=False)))
    return code, obj


def save(**updates):
    return call("POST", {"updates": updates})


def row(obj, name):
    return next(k for k in obj["keys"] if k["env_name"] == name)


RUN = local_paths.RUN_DIR


def start(service, port, at=None, pid=None):
    """A service starts: its supervisor writes this file. The process has to be there, so this test's own stands in."""
    p = RUN / f"{service}.json"
    p.write_text(json.dumps({"supervisor": 1, "child": pid or os.getpid(), "port": port, "start": os.urandom(4).hex()}), encoding="utf-8")
    if at:
        os.utime(p, (at, at))


def creds():
    return json.loads(SETTINGS.read_text(encoding="utf-8"))["credentials"]


# ---------------------------------------------------------------- Save: the shape only, trimmed, nothing sent
start("v5", 1)
asked: list = []
real_ask = keys_api._ask
keys_api._ask = lambda *a: asked.append(1)
EIA = key("eiaMADEUPkey00000000000000000000000001")
for label, pasted in [
    ("a stray space", f" {EIA} "), ("a tab", f"\t{EIA}\t"), ("no-break spaces", f"\u00a0{EIA}\u202f"),
    ("a zero-width space and a BOM", f"\ufeff{EIA}\u200b"), ("a soft hyphen a mail put inside", EIA[:9] + "\u00ad" + EIA[9:]),
    ("a zero-width space inside", EIA[:9] + "\u200b" + EIA[9:]), ("quotes", f'"{EIA}"'), ("curly quotes", f"\u201c{EIA}\u201d"),
    ("angle brackets", f"<{EIA}>"), ("the end of a sentence", f"{EIA}."), ("quotes and a full stop", f' "{EIA}". '),
]:
    code, obj = save(EIA_API_KEY=pasted)
    check(code == 200 and creds()["eia_api_key"] == EIA and f"EIA_API_KEY={EIA}\n" in ENV.read_text(encoding="utf-8"), f"saved without {label}")
    ENV.unlink()
    SETTINGS.unlink()
before = time.time()
for label, bad, says in [("a space inside", EIA[:9] + " " + EIA[9:], "space inside"), ("a whole sentence", f"Your key is {EIA}", "space inside"),
                         ("a line break inside", EIA[:9] + "\n" + EIA[9:], "line break"), ("only spaces", "   ", "no key"),
                         ("letters no key has", EIA + "\u00e9", "not a valid key")]:
    code, obj = save(EIA_API_KEY=bad)
    check(code == 400 and says in obj["detail"], f"{label}: refused, and why ({obj['detail']})")
code, obj = call("POST", {"updates": {EIA: ""}})
check(code == 400 and EIA not in json.dumps(obj), "a key pasted as a name is not repeated in the answer")
code, obj = call("POST", {"ai_updates": {EIA: "x"}})
check(code == 400 and EIA not in json.dumps(obj), "nor in the AI part")
check(not ENV.exists() and not SETTINGS.exists(), "refused values wrote nothing")

# only the named key changes: other lines, comments, line ends and settings keep their bytes
FMP = key("fmpMADEUPkey0000000000000000000002")
OTHER = key("otherOPENBBcredential000000000003")
MIXED = ("\ufeff# my keys \u2028 with an odd character\r\nFRED_API_KEY=\r\n  eia_api_key = old\"\r\n\r\n# note = kept\r\n"
         f"FMP_API_KEY={FMP}\r\nMY_OWN=1").encode()
ENV.write_bytes(MIXED)
SETTINGS.parent.mkdir(exist_ok=True)
SETTINGS.write_text(json.dumps({"credentials": {"other_cred": OTHER}, "preferences": {"table_style": "dark"}, "defaults": {"commands": {"a": 1}}}), encoding="utf-8")
code, obj = save(EIA_API_KEY=EIA)
want = MIXED.replace(b"  eia_api_key = old\"", b"EIA_API_KEY=" + EIA.encode())
check(code == 200 and ENV.read_bytes() == want, "only the line of the named key changed (its name in any case)")
got = json.loads(SETTINGS.read_text(encoding="utf-8"))
check(got == {"credentials": {"other_cred": OTHER, "eia_api_key": EIA}, "preferences": {"table_style": "dark"}, "defaults": {"commands": {"a": 1}}},
      "user_settings.json: only the named key was added")
check(not asked, "saving asked no provider")
check(obj["changed"] == ["EIA_API_KEY"] and obj["needs_restart"] and obj["restart_services"] == ["v5"], "Save says which service must restart")
check(row(obj, "EIA_API_KEY")["restart_services"] == ["v5"] and row(obj, "FRED_API_KEY")["restart_services"] == [], "per key")
check(obj["service_names"]["v5"] == "Main data service", "in words")
# FMP was typed into the file by hand and is not applied yet: saving another key must not mark it as applied
check("fmp_api_key" not in creds() and not keys_api._stamped(ak, ENV), "edits made by hand stay due at the next start")
with contextlib.redirect_stdout(io.StringIO()) as printed:
    check(ak.apply(quiet=True) == 0 and creds()["fmp_api_key"] == FMP, "and are applied then")
SEEN.append(("apply output", printed.getvalue()))
code, obj = save(EIA_API_KEY=EIA)
check(obj["changed"] == [] and obj["needs_restart"] is False, "the same key again changes nothing")
NOT_UTF8 = ENV.read_bytes() + b"# caf\xe9\r\n"
good_env = ENV.read_bytes()
ENV.write_bytes(NOT_UTF8)
code, obj = save(EIA_API_KEY=key("eiaMADEUPneversaved0000000000000004"))
check(code == 409 and "UTF-8" in obj["detail"] and ENV.read_bytes() == NOT_UTF8 and creds()["eia_api_key"] == EIA, "a file in another encoding is refused, not damaged")
ENV.write_bytes(good_env)

# ---------------------------------------------------------------- three older backups survive Save, replace, Clear and apply
CLEARED = key("eiaMADEUPcleared0000000000000000005")
backups = {}
for i, content in enumerate([
    {"credentials": {"eia_api_key": CLEARED, "other_cred": OTHER}, "preferences": {"table_style": "one"}},
    {"credentials": {"fred_api_key": key("fredMADEUPinabackup000000000000006")}, "preferences": {"table_style": "two"}},
    {"credentials": {}, "preferences": {"table_style": "three"}, "defaults": {"commands": {"x": [1, 2]}}},
]):
    p = SETTINGS.with_name(f"user_settings.json.bak-2024010{i + 1}-120000")
    p.write_text(json.dumps(content), encoding="utf-8")
    os.utime(p, (1_700_000_000 + i, 1_700_000_000 + i))
    backups[p] = p.read_bytes()


def backups_kept(what):
    check(all(p.exists() and p.read_bytes() == b for p, b in backups.items()), f"the three older backups survive {what}")


near = lambda: sorted(p.name for p in SETTINGS.parent.iterdir())  # noqa: E731
files_before = near()
save(FRED_API_KEY=key("fredMADEUPkey000000000000000000007"))
backups_kept("Save")
save(EIA_API_KEY=CLEARED)
backups_kept("a replacement")
code, obj = save(EIA_API_KEY="")
backups_kept("Clear")
check(near() == files_before, "Save, replace and Clear made no new copy")
check(code == 200 and obj["cleared"] == ["EIA_API_KEY"] and "eia_api_key" not in creds() and "EIA_API_KEY=\r\n" in ENV.read_bytes().decode(), "Clear removes the active key from both files")
check(CLEARED.encode() not in ENV.read_bytes() + SETTINGS.read_bytes() and creds()["other_cred"] == OTHER, "and nothing else")
check(row(obj, "EIA_API_KEY")["configured"] is False and row(obj, "EIA_API_KEY")["copies"] == 1, "Clear says one older copy still holds it")
held = [c for c in obj["copies"] if "eia_api_key" in c["keys"]]
check(len(held) == 1 and held[0]["file"] == "user_settings.json.bak-20240101-120000" and held[0]["folder"] == "~/.openbb_platform"
      and held[0]["modified"].startswith("2023-11-1") and held[0]["readable"], "which one, where and from when")
check(str(SCRATCH_HOME) not in json.dumps(obj), "without the person's folder names")

# the start-up path (Setup-Keys, launcher start): its own backups rotate, the person's never; a removed key gets no copy
for i in range(5):
    ENV.write_text(f"FRED_API_KEY={key(f'fredMADEUProtation0000000000000{i:03d}')}\nEIA_API_KEY=\n", encoding="utf-8")
    with contextlib.redirect_stdout(io.StringIO()):
        check(ak.apply(quiet=True) == 0, f"apply {i}")
backups_kept("five applies")
autos = sorted(SETTINGS.parent.glob("*-auto"))
check(len(autos) == 3, f"only the backups made here are rotated ({len(autos)})")
LAST = creds()["fred_api_key"]
ENV.write_text("FRED_API_KEY=REMOVE\n", encoding="utf-8")
with contextlib.redirect_stdout(io.StringIO()):
    ak.apply(quiet=True)
new = [p for p in SETTINGS.parent.glob("*-auto") if p not in autos]
check("fred_api_key" not in creds() and len(new) == 1 and LAST not in new[0].read_text(encoding="utf-8") and OTHER in new[0].read_text(encoding="utf-8"),
      "REMOVE: the new backup holds the other settings, not the removed key")
for p in SETTINGS.parent.glob("*-auto"):
    p.unlink()
if os.name != "nt":
    check(all((p.stat().st_mode & 0o077) == 0 for p in (ENV, SETTINGS)), "key files are for their owner only")

# ---------------------------------------------------------------- removing older copies is a separate choice
ENV.write_text(f"# EIA_API_KEY={CLEARED}\nEIA_API_KEY=\nFRED_API_KEY=\n", encoding="utf-8")     # a key kept in a comment
(ENV.parent / "api_keys.env.bak").write_text(f"EIA_API_KEY='{CLEARED}'\nFMP_API_KEY={FMP}\n", encoding="utf-8")
damaged = SETTINGS.with_name("user_settings - Copy.json")
damaged.write_text('{"credentials": {"eia_api_key": "' + CLEARED + '", ', encoding="utf-8")
half = SETTINGS.with_name(".user_settings.json.4242.0123abcd.tmp")
half.write_text('{"credentials": {"eia_api_key": "' + CLEARED, encoding="utf-8")
code, obj = call()
held = {c["file"]: c for c in obj["copies"] if "eia_api_key" in c["keys"]}
check({f: c["kind"] for f, c in held.items()} == {"user_settings.json.bak-20240101-120000": "backup", "api_keys.env": "comment", "api_keys.env.bak": "backup",
      "user_settings - Copy.json": "backup", half.name: "unfinished"}, f"every copy that holds it is listed ({sorted(held)})")
check(not held["user_settings - Copy.json"]["readable"], "a damaged one is marked")
locked = SETTINGS.with_name("user_settings.json.bak-20240101-120000")
real_write = ak.write_atomic


def write_but_locked(path, *a, **k):
    if Path(path) == locked:
        raise PermissionError(13, "in use", str(path))
    return real_write(path, *a, **k)


ak.write_atomic = write_but_locked
code, obj = call("POST", {"remove_copies": {"name": "EIA_API_KEY", "ids": [c["id"] for c in held.values()] + ["0" * 16]}})
ak.write_atomic = real_write
r = obj["removal"]
check(code == 200 and obj["ok"] is False and {x["file"] for x in r["removed"]} == {"api_keys.env", "api_keys.env.bak", half.name}, f"part of it worked, and which ({r})")
check([x["file"] for x in r["failed"]] == ["user_settings.json.bak-20240101-120000", "user_settings - Copy.json", ""] or
      {x["file"] for x in r["failed"]} == {"user_settings.json.bak-20240101-120000", "user_settings - Copy.json", ""}, "and which did not, with the reason")
check(all(x["reason"] for x in r["failed"]) and r["still_in"] == 2, "two copies still hold it")
backups_kept("a removal that failed")
check((ENV.parent / "api_keys.env.bak").read_text(encoding="utf-8") == f"EIA_API_KEY=\nFMP_API_KEY={FMP}\n", "the other key in a cleaned copy stays")
check(ENV.read_text(encoding="utf-8") == "# EIA_API_KEY=\nEIA_API_KEY=\nFRED_API_KEY=\n" and not half.exists(), "the comment is cleaned, the unfinished save is gone")
stat_before = locked.stat().st_mtime
code, obj = call("POST", {"remove_copies": {"name": "EIA_API_KEY", "ids": [held[locked.name]["id"]]}})
check(obj["ok"] is True and json.loads(locked.read_text(encoding="utf-8")) == {"credentials": {"other_cred": OTHER}, "preferences": {"table_style": "one"}}
      and abs(locked.stat().st_mtime - stat_before) < 1, "a cleaned backup keeps its other settings and its date")
damaged.unlink()
code, obj = call()
check(row(obj, "EIA_API_KEY")["copies"] == 0 and CLEARED not in "".join(p.read_text(encoding="utf-8", errors="replace") for d in (ENV.parent, SETTINGS.parent) for p in d.iterdir() if p.is_file()),
      "the key is gone for good")
for label, body in [("an unknown name", {"name": "NOPE", "ids": ["a"]}), ("no list", {"name": "EIA_API_KEY"}), ("a path instead of an id", {"name": "EIA_API_KEY", "ids": 3}),
                    ("an extra field", {"name": "EIA_API_KEY", "ids": ["a"], "all": True})]:
    check(call("POST", {"remove_copies": body})[0] == 400, f"remove_copies with {label}: 400")
code, obj = call("POST", {"remove_copies": {"name": "EIA_API_KEY", "ids": ["../../user_settings.json", key("pastedKEYasid000000000000008")]}})
check(obj["ok"] is False and len(obj["removal"]["failed"]) == 2 and SETTINGS.exists(), "only listed copies can be touched")

# ---------------------------------------------------------------- a write that fails changes nothing
save(EIA_API_KEY=EIA)
files = {p: p.read_bytes() for p in (ENV, SETTINGS)}
waits = ak.read_pending()
for name_, value in (("a replacement", key("eiaMADEUPneverwritten00000000000009")), ("Clear", "")):
    def refuse_settings(path, *a, **k):
        if Path(path) == SETTINGS:
            raise PermissionError(13, "in use", str(path))
        return real_write(path, *a, **k)
    ak.write_atomic = refuse_settings
    code, obj = save(EIA_API_KEY=value)
    ak.write_atomic = real_write
    check(code == 409 and "nothing was changed" in obj["detail"] and all(p.read_bytes() == b for p, b in files.items()), f"{name_} that cannot be written: both files as before")
    check(ak.read_pending() == waits and row(call()[1], "EIA_API_KEY")["last4"] == EIA[-4:], "and the old key is still the one shown")

# ---------------------------------------------------------------- killed at every step: whole files, old or new
CHILD = """
import os, sys
sys.path[:0] = [sys.argv[1], sys.argv[2]]
import keys_api, local_paths
step, value = int(sys.argv[3]), sys.argv[4]
n = [0]
def tick():
    n[0] += 1
    if n[0] == step:
        os._exit(9)
real_fsync, real_replace = os.fsync, local_paths.replace_file
def fsync(fd):
    tick(); real_fsync(fd)
def replace(*a, **k):
    tick(); real_replace(*a, **k); tick()
os.fsync, local_paths.replace_file = fsync, replace
real_open = os.open
class Half:
    # the first write of a file stops halfway
    def __init__(self, f): self.f = f
    def write(self, b):
        self.f.write(b[:len(b)//2]); self.f.flush(); tick(); self.f.write(b[len(b)//2:])
    def __getattr__(self, k): return getattr(self.f, k)
    def __enter__(self): self.f.__enter__(); return self
    def __exit__(self, *a): return self.f.__exit__(*a)
real_fdopen = os.fdopen
os.fdopen = lambda *a, **k: Half(real_fdopen(*a, **k))
keys_api.save_keys({"EIA_API_KEY": value})
os._exit(0)
"""


def child(code, *args, **kw):
    return subprocess.Popen([sys.executable, "-B", "-c", code, str(ROOT / "terminal"), str(ROOT / "scripts"), *map(str, args)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **kw)


def kill_run(home, value, step):
    """One save in a process of its own, ended at `step`, in its own copy of the two files."""
    local = home / "local"
    (home / ".openbb_platform").mkdir(parents=True)
    (local / "run").mkdir(parents=True)
    (local / "api_keys.env").write_bytes(files[ENV])
    (home / ".openbb_platform" / "user_settings.json").write_bytes(files[SETTINGS])
    env = dict(os.environ, USERPROFILE=str(home), HOME=str(home), TERMINAL_LOCAL_DIR=str(local))
    p = child(CHILD, step, value, env=env)
    out = p.communicate(timeout=60)
    SEEN.append(("killed save", "".join(out)))
    return p.returncode


NEW = key("eiaMADEUPafterthekill000000000000010")
old_env, old_set = files[ENV], json.loads(files[SETTINGS])
for what, value in (("replace", NEW), ("clear", "")):
    homes = [make_tmp_dir(f"kill-{what}-") for _ in range(24)]
    codes, workers = {}, []

    def work(todo, value=value, codes=codes, homes=homes):
        for i in todo:
            codes[i] = kill_run(homes[i], value, i + 1)
    for w in range(6):
        workers.append(threading.Thread(target=work, args=(range(w, 24, 6),)))
        workers[-1].start()
    for w in workers:
        w.join()
    killed = sorted(i for i, c in codes.items() if c == 9)
    check(len(killed) >= 12 and 0 in codes.values(), f"{what}: killed at {len(killed)} different steps, and run to the end ({sorted(set(codes.values()))})")
    new_env = old_env.replace(EIA.encode(), value.encode())
    marker = old_env.replace(EIA.encode(), b"REMOVE")
    new_set = {**old_set, "credentials": {k: v for k, v in {**old_set["credentials"], "eia_api_key": value}.items() if v}}
    states = set()
    for i in range(24):
        e = (homes[i] / "local" / "api_keys.env").read_bytes()
        s = json.loads((homes[i] / ".openbb_platform" / "user_settings.json").read_text(encoding="utf-8"))
        check(e in (old_env, new_env, marker) and s in (old_set, new_set), f"{what}, step {i + 1}: each file is whole, old or new")
        states.add((e == old_env, s == old_set))
        if e != old_env:                                # the next start finishes a save that was cut in two
            env = dict(os.environ, USERPROFILE=str(homes[i]), HOME=str(homes[i]), TERMINAL_LOCAL_DIR=str(homes[i] / "local"))
            if s == old_set and len([x for x in states if x == (False, True)]) == 1:
                p = subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / "apply_keys.py"), "--quiet"], env=env, capture_output=True, text=True, timeout=60)
                SEEN.append(("apply after a kill", p.stdout + p.stderr))
                s = json.loads((homes[i] / ".openbb_platform" / "user_settings.json").read_text(encoding="utf-8"))
                check(p.returncode == 0 and s == new_set, f"{what}, step {i + 1}: the next start finishes it")
    check(states == {(True, True), (False, True), (False, False)}, f"{what}: before, between and after the two files were all seen ({states})")

# ---------------------------------------------------------------- two saves at once: both count
names = ["FRED_API_KEY", "BLS_API_KEY", "EIA_API_KEY", "CONGRESS_GOV_API_KEY", "CFTC_APP_TOKEN", "FMP_API_KEY", "TIINGO_TOKEN", "POLYGON_API_KEY"]
vals = {n: key(f"parallelMADEUP{i}000000000000000000{i}") for i, n in enumerate(names)}
gate = threading.Barrier(len(names))


def one(n):
    gate.wait()
    keys_api.save_keys({n: vals[n]})


ts = [threading.Thread(target=one, args=(n,)) for n in names]
[t.start() for t in ts]
[t.join() for t in ts]
check(all(creds().get(n.lower()) == v for n, v in vals.items()), "eight threads: every key is in user_settings.json")
check(all(f"\n{n}={v}\n" in "\n" + ENV.read_text(encoding="utf-8") for n, v in vals.items()), "and in the key file")
SAVER = "import sys\nsys.path[:0] = sys.argv[1:3]\nimport keys_api\nfor i in range(6):\n    keys_api.save_keys({sys.argv[3]: sys.argv[4] + str(i)})\n"
procs = [child(SAVER, n, key(f"processMADEUP000000000000000{i}")) for i, n in enumerate(names[:4])]
for p in procs:
    SEEN.append(("parallel save", "".join(p.communicate(timeout=60))))
check(all(p.returncode == 0 for p in procs) and all(creds()[n.lower()] == key(f"processMADEUP000000000000000{i}") + "5" for i, n in enumerate(names[:4])), "four programs at once: every last save counts")
check(all(creds()[n.lower()] == vals[n] for n in names[4:]) and not ak.temp_files(SETTINGS) and not ak.temp_files(ENV), "the other keys stay, no temporary file is left")

# ---------------------------------------------------------------- Test: a stand-in provider
CANNED: dict = {}
hits: list = []


class Provider(BaseHTTPRequestHandler):
    def answer(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode()
        hits.append((self.command, self.path, body))
        status, headers, out = CANNED["now"]
        if status == "drop":
            self.close_connection = True
            return
        if status == "slow":
            time.sleep(headers)
            status, headers = 200, {}
        out = (out if isinstance(out, str) else json.dumps(out)).replace("{key}", TESTED[0]).encode()
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        with contextlib.suppress(OSError):
            self.wfile.write(out)

    do_GET = do_POST = answer

    def log_message(self, *a):
        """Quiet: the test's own output is searched for keys."""


srv = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_port}"
keys_api._ask = real_ask
real_urls = dict(keys_api.TEST_URLS)
check(set(real_urls) == {"EIA_API_KEY", "BLS_API_KEY", "FRED_API_KEY", "CONGRESS_GOV_API_KEY"} and all(
    u.startswith("https://" + h + "/") for u, h in zip(real_urls.values(), ("api.eia.gov", "api.bls.gov", "api.stlouisfed.org", "api.congress.gov"), strict=True)),
    "each key is only sent to its own provider, encrypted")
check([n for n, u in real_urls.items() if keys_api._agent(u).startswith("Python-urllib/")] == ["EIA_API_KEY"],
      "EIA is asked under the name it lets in, the others under the terminal's own")
for n, u in real_urls.items():
    keys_api.TEST_URLS[n] = re.sub(r"^https://[^/]+", BASE, u)
TESTED = [""]
GOV = {"error": {"code": "API_KEY_INVALID", "message": "An invalid api_key was supplied: {key}. Get one at https://api.data.gov"}}
OVER = {"error": {"code": "OVER_RATE_LIMIT", "message": "{key} has been used too much"}}
CASES = {
    "EIA_API_KEY": [("works", 200, {"response": {"id": "", "routes": []}, "request": {"params": {"api_key": "{key}"}}}), ("refused", 403, GOV),
                    ("limited", 429, OVER), ("unreachable", 200, {"error": "{key}", "code": 1}), ("unreachable", 200, {"unexpected": "{key}"})],
    "BLS_API_KEY": [("works", 200, {"status": "REQUEST_SUCCEEDED", "message": [], "Results": {"series": []}}),
                    ("refused", 200, {"status": "REQUEST_NOT_PROCESSED", "message": ["The key:{key} provided by the User is invalid."], "Results": {}}),
                    ("unreachable", 200, {"status": "REQUEST_NOT_PROCESSED", "message": []}),
                    ("refused", 200, {"status": "REQUEST_SUCCEEDED", "message": ["The key:{key} provided by the User is invalid."]}),
                    ("limited", 200, {"status": "REQUEST_NOT_PROCESSED", "message": ["Request could not be serviced, as the daily threshold for total number of requests allocated to the user with registration key {key} has been reached."]}),
                    ("unreachable", 200, {"status": "REQUEST_FAILED", "message": ["The server is busy {key}"]}), ("unreachable", 200, {"message": ["{key}"]})],
    "FRED_API_KEY": [("works", 200, {"categories": [{"id": 0, "name": "Categories"}]}),
                     ("refused", 400, {"error_code": 400, "error_message": "Bad Request.  The value for variable api_key is not registered. {key}"}),
                     ("refused", 400, {"error_code": 400, "error_message": "Bad Request.  The value for variable api_key is not a 32 character alpha-numeric lower-case string."}),
                     ("limited", 429, {"error_code": 429, "error_message": "Too Many Requests.  Exceeded Rate Limit {key}"}), ("unreachable", 400, {"error_message": "Bad Request. {key}"})],
    "CONGRESS_GOV_API_KEY": [("works", 200, {"congress": {"number": 119}}), ("refused", 403, GOV), ("limited", 429, OVER), ("limited", 429, "slow down {key}")],
}
FAILURES = [(500, {}, "Internal error {key}"), (503, {}, {"message": "{key}"}), (403, {}, "<html>Blocked by the firewall {key}</html>"), (401, {}, "{key}"),
            (200, {}, "<html>Sign in to the hotel network {key}</html>"), (200, {}, ""), (200, {}, "[1, 2"), ("drop", {}, ""),
            (302, {"Location": BASE + "/elsewhere?api_key={key}"}, ""), (307, {"Location": "/again"}, "")]
files = {p: p.read_bytes() for p in (ENV, SETTINGS, ak.PENDING)}
n_key = 0


def test(name, value):
    TESTED[0] = value
    hits.clear()
    code, obj = call("POST", {"test": {"name": name, "value": value}})
    check(code == 200 and set(obj) == {"ok", "test"}, f"{name}: answered")
    return obj["test"]


secret_first = []
real_open = keys_api._ask
keys_api._ask = lambda url, data: secret_first.append(redact.contains_secret("v " + TESTED[0])) or real_open(url, data)
for name, cases in CASES.items():
    provider = {"EIA_API_KEY": "EIA", "BLS_API_KEY": "BLS", "FRED_API_KEY": "FRED", "CONGRESS_GOV_API_KEY": "Congress.gov"}[name]
    for want, status, body in cases:
        n_key += 1
        value = key(f"test{n_key:04d}+/MADEUP=key{n_key:04d}")           # signs that must be encoded in an address
        CANNED["now"] = (status, {}, body)
        t = test(name, value)
        check(t["outcome"] == want and t["is_saved"] is False and provider in t["message"], f"{name}, {status} {str(body)[:60]}: {want} (got {t['outcome']})")
        check(len(hits) == 1, f"{name}, {status}: asked exactly once ({len(hits)})")
    method, path, body = hits[-1]
    if name == "BLS_API_KEY":
        j = json.loads(body)
        check(method == "POST" and value not in path and j["registrationkey"] == value and len(j["seriesid"]) == 1 and j["startyear"] == j["endyear"], "BLS: one series, one year, the key in the body only")
    else:
        check(method == "GET" and "%2B%2F" in path, f"{name}: the key is encoded in the address")
for f in FAILURES:
    for name in CASES:
        n_key += 1
        CANNED["now"] = f
        check(test(name, key(f"fail{n_key:04d}MADEUPkey{n_key:04d}"))["outcome"] == "unreachable" and len(hits) == 1, f"{name}: {f[0]} {str(f[2])[:30]} is no answer about the key, asked once")
check(secret_first and all(secret_first), "the value is registered as a secret before anything is sent")
keys_api._ask = real_open
keys_api.TEST_TIMEOUT, slow = 0.6, time.monotonic()
CANNED["now"] = ("slow", 3, "{}")
check(test("EIA_API_KEY", key("slowMADEUPkey0000000000000011"))["outcome"] == "unreachable" and time.monotonic() - slow < 2.5, "a provider that hangs is given up")
keys_api.TEST_TIMEOUT = 8.0
srv.shutdown()
srv.server_close()
check(test("FRED_API_KEY", key("downMADEUPkey0000000000000012"))["outcome"] == "unreachable" and not hits, "a provider that is down")
check(all(p.read_bytes() == b for p, b in files.items()), "no test wrote anything")
sent = []
keys_api._ask = lambda url, data: sent.append((url, data)) or (200, b'{"response": {}}')
code, obj = call("POST", {"test": {"name": "EIA_API_KEY"}})
check(obj["test"]["outcome"] == "works" and obj["test"]["is_saved"] and creds()["eia_api_key"] in sent[0][0], "without a value the saved key is tested")
code, obj = call("POST", {"test": {"name": "FMP_API_KEY", "value": key("fmpMADEUPuntestable00000000000013")}})
check(obj["test"]["outcome"] == "unsupported" and len(sent) == 1, "a provider without a test: said so, nothing sent")
for label, body in [("a bad shape", {"test": {"name": "EIA_API_KEY", "value": "two words"}}), ("a word too short", {"test": {"name": "EIA_API_KEY", "value": "abc"}}),
                    ("an empty value", {"test": {"name": "EIA_API_KEY", "value": ""}}), ("an unknown name", {"test": {"name": "NOPE", "value": EIA}}),
                    ("a test mixed with a save", {"test": {"name": "EIA_API_KEY", "value": EIA}, "updates": {"EIA_API_KEY": EIA}}), ("a list", {"test": ["EIA_API_KEY"]}),
                    ("an address", {"test": {"name": "EIA_API_KEY", "value": EIA, "url": "http://127.0.0.1/"}})]:
    check(call("POST", body)[0] == 400 and len(sent) == 1, f"{label}: 400, nothing sent")
check(all(p.read_bytes() == b for p, b in files.items()), "and nothing written")

# ---------------------------------------------------------------- pending restarts: per key, per service, until it is true
def waiting():
    obj = call()[1]
    rows = {k["env_name"]: k["restart_services"] for k in obj["keys"] if k["needs_restart"]}
    check({p["env_name"]: p["services"] for p in obj["pending"]} == rows and obj["restart_needed"] is bool(rows), "the list, the rows and the flag agree")
    return rows


check(ak.PENDING.suffix != ".json", "`launcher.py stop` deletes local/run/*.json: the list of waiting changes outlives it")
ak.write_pending({})
live = socket.create_server(("127.0.0.1", 0))
PORT = live.getsockname()[1]
start("v5", PORT, time.time() - 60)
check(waiting() == {}, "nothing pending at first")
save(EIA_API_KEY=key("eiaMADEUPpending0000000000000014"))
check(waiting() == {"EIA_API_KEY": ["v5"]}, "EIA waits, FRED does not")
save(FRED_API_KEY="")
check(waiting() == {"EIA_API_KEY": ["v5"], "FRED_API_KEY": ["v5"]}, "a cleared key waits too: the service still uses it")
check({p["env_name"]: p["change"] for p in call()[1]["pending"]} == {"EIA_API_KEY": "saved", "FRED_API_KEY": "cleared"}, "and which change it was")
keys_api.clear_restart_needed()
check(len(waiting()) == 2, "being told of a restart clears nothing while the old process runs")
fresh = subprocess.run([sys.executable, "-B", "-c", "import sys, json\nsys.path[:0] = sys.argv[1:]\nimport keys_api\nprint(json.dumps(sorted(keys_api._apply_keys().pending())))",
                        str(ROOT / "terminal"), str(ROOT / "scripts")], capture_output=True, text=True, timeout=60)
check(json.loads(fresh.stdout) == ["eia_api_key", "fred_api_key"], "a restart of the page's own server does not forget them")
dead = socket.create_server(("127.0.0.1", 0))
dead_port = dead.getsockname()[1]
dead.close()
time.sleep(0.05)
start("v5", dead_port)
check(len(waiting()) == 2, "a new process that does not answer yet (or crashed) proves nothing")
start("v5", PORT)
check(waiting() == {}, "a process started after the change that answers uses it")
(RUN / "v5.json").unlink()
check(waiting() == {}, "and that is not forgotten when the service stops")
start("v5", PORT)
time.sleep(0.05)
save(EIA_API_KEY=key("eiaMADEUPpending0000000000000015"))
check(waiting() == {"EIA_API_KEY": ["v5"]}, "saved while the service was coming up: it waits again")
future = time.time() + 500
os.utime(RUN / "v5.json", (future, future))
check(waiting() == {"EIA_API_KEY": ["v5"]}, "a clock that was set back does not turn the old process into a new one")

os.environ["TERMINAL_WITH_V4"] = "1"
ak.write_pending({})
start("v5", PORT, time.time() - 60)
start("v4", PORT, time.time() - 60)
save(BLS_API_KEY=key("blsMADEUPpending0000000000000016"), FMP_API_KEY=key("fmpMADEUPpending0000000000000017"))
check(waiting() == {"BLS_API_KEY": ["v5", "v4"], "FMP_API_KEY": ["v4"]}, "with the legacy service: each key names the services that read it")
time.sleep(0.05)
start("v5", PORT)
check(waiting() == {"BLS_API_KEY": ["v4"], "FMP_API_KEY": ["v4"]}, "one service restarted: the other still waits")
os.environ["TERMINAL_WITH_V4"] = "0"
check(waiting() == {}, "a service that is no longer used is not waited for")
code, obj = save(FMP_API_KEY=key("fmpMADEUPnoservice00000000000018"))
check(obj["changed"] == ["FMP_API_KEY"] and obj["needs_restart"] is False and row(obj, "FMP_API_KEY")["services"] == [], "a key only the legacy service reads: no restart without it")
ENV.write_text(ENV.read_text(encoding="utf-8").replace(f"BLS_API_KEY={creds()['bls_api_key']}", "BLS_API_KEY=" + key("blsMADEUPbyhand00000000000000019")), encoding="utf-8")
with contextlib.redirect_stdout(io.StringIO()):
    ak.apply(quiet=True)
check(waiting() == {"BLS_API_KEY": ["v5"]}, "Setup-Keys while the service runs: pending too")
live.close()

# ---------------------------------------------------------------- what needs which key
needs = {n["id"]: n for n in call()[1]["needs"]}
import build_dashboards as B  # noqa: E402

check({v for v in B.KEYS.values()} <= set(needs) and all(p in needs[k]["providers"] for p, k in B.KEYS.items()), "every key the dashboards ask for is in the table, BLS too")
check(set(needs) == {k["id"] for k in keys_api.allowlist() if k["is_secret"]}, "and every key of the page")
check(set(needs["fred_api_key"]["required"]) == set(B.FRED_KEY_ONLY), "FRED: the same cards as the dashboard builder")
check(needs["eia_api_key"]["views"]["macro_chart"]["preset"] == sorted(p for p in B.composite.MACRO_SETS if B.macro_key_provider(p) == "eia"), "EIA: the same curated charts")
F = keys_api.key_for
check(F("bls", "economy/survey/bls_series")["label"] == "BLS" and F("bls", "bls/cpi/average_prices") is None and F("bls", "economy/survey/bls_search") is None, "BLS: the series need it, the release tables and the search do not")
check(F("eia", "eia/coal/reserves_capacity")["id"] == "eia_api_key" and F("eia", "commodity/petroleum_status_report") is None and F("congress_gov", "uscongress/bills") is None, "EIA and Congress.gov")
check(F(name="bls_api_key")["signup_url"].startswith("https://data.bls.gov/") and F(name="eia_api_key")["testable"], "found by the name in a message")
check(F(name="nonsense_api_key") is None and F("nonsense", "a/b") is None and F(name=EIA) is None, "an unknown name gets no advice")
check(needs["nasdaq_api_key"]["backends"] == ["v4"] and F("nasdaq", "equity/search") is None and needs["econdb_api_key"]["required"] == [], "Nasdaq and EconDB cards are never locked")
packages_out, packages_err = packages.communicate(timeout=120)
if "TABLE" in packages_out:
    table = json.loads(packages_out.split("TABLE", 1)[1])
    wrong = [(p, r) for p, r, need in table if p != "fred" and bool(F(p, r)) != need]
    check(len(table) > 300 and {p for p, _, _ in table} == {"bls", "cftc", "congress_gov", "eia", "fred"} and not wrong, f"the table agrees with the installed data packages ({len(table)} routes, {wrong[:3]})")
else:
    check("No module named" in packages_err, "data packages not installed here: " + packages_err[-200:])

# ---------------------------------------------------------------- over HTTP, with the real server and its log
import server  # noqa: E402

httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()


def http(body):
    import http.client
    c = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=20)
    c.request("POST", "/api/keys", json.dumps(body), {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{httpd.server_port}"})
    r = c.getresponse()
    text = r.read().decode()
    SEEN.append((f"HTTP {r.status}", str(r.headers) + text))
    c.close()
    return r.status, json.loads(text)


os.environ["TERMINAL_DEBUG"] = "1"
HTTPKEY = key("httpMADEUPkey00000000000000000020")
check(http({"updates": {"EIA_API_KEY": f" {HTTPKEY}\u00a0"}})[0] == 200 and creds()["eia_api_key"] == HTTPKEY, "saved through the real server")
keys_api._ask = real_ask
keys_api.TEST_URLS["EIA_API_KEY"] = f"http://127.0.0.1:{dead_port}/v2/?api_key={{key}}"
check(http({"test": {"name": "EIA_API_KEY", "value": key("httpMADEUPtest0000000000000000021")}})[1]["test"]["outcome"] == "unreachable", "tested through the real server")


def boom(*a, **k):
    raise ValueError(f"cannot open https://api.eia.gov/v2/?api_key={HTTPKEY} or {HTTPKEY}")


real_list, keys_api.list_copies = keys_api.list_copies, boom
status, obj = http({"updates": {"EIA_API_KEY": HTTPKEY}})
check(status == 500 and obj["detail"].endswith("ValueError"), "an unexpected error is named by its kind only")
keys_api.list_copies = real_list
server.log(f"the source said: The key:{HTTPKEY} provided by the User is invalid; {HTTPKEY}")
save(EIA_API_KEY="")
server.log(f"late answer for the cleared key {HTTPKEY}")
check(any("REDACTED" in s for w, s in SEEN if w == "output"), "the log line is there, without the key")
httpd.shutdown()

# ---------------------------------------------------------------- the hunt
sys.stdout, sys.stderr = _out, _err
found = [(w, k[:4]) for w, s in SEEN for k in KEYS if k in s or json.dumps(k)[1:-1] in s or k.replace("+", "%2B").replace("/", "%2F").replace("=", "%3D") in s]
check(len(SEEN) > 150 and len(KEYS) >= 90 and not found, f"no key in {len(SEEN)} answers, log lines, errors and crashes, {len(KEYS)} keys ({found[:3]})")
allowed = {ENV, SETTINGS}
leaks, looked = [], 0
for p in TMP_LOCAL.rglob("*"):
    looked += 1
    if any(k in p.name for k in KEYS):
        leaks.append("a key in a file or folder name")
    if p.is_file() and p not in allowed and p.name not in ("api_keys.env", "user_settings.json") and ".bak" not in p.name and not p.name.endswith(".tmp"):
        raw = p.read_bytes()
        if any(k.encode() in raw for k in KEYS):
            leaks.append(p.name)
check(looked > 200 and not leaks, f"no key in the names and texts of {looked} files and folders ({leaks[:3]})")
print(f"  {len(SEEN)} outputs searched for {len(KEYS)} made-up keys")
done("test_keys_api_flow")
