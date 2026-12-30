"""What the Keys page says is what is so (terminal/keys_api.py, scripts/apply_keys.py, terminal/redact.py, build_dashboards).

Made-up keys and scratch folders only; no provider is asked. Covers: the shortest key per provider; "remove from copies" takes
out exact values of the named key and nothing else, also after a key of one letter; a key listed twice in the file (what the
page shows, what Clear removes and what the next start applies are the same); a key from an environment variable or OpenBB's
.env is in use, can be tested and stays after Clear; a restart counts whatever the clock says; BLS answers in either word
order; which cards are locked without keys; a POST names its page and sends no header twice; two processes mask a replaced
key at once, percent-encoded in any way; copy names; long blank lines; a save that fails on a full disk or without a lock.
"""

import contextlib
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

from _catalogs import catalog
from _common import ROOT, TMP_LOCAL, check, done

SCRATCH_HOME = Path(tempfile.mkdtemp(prefix="home-", dir=TMP_LOCAL))
os.environ["USERPROFILE"] = os.environ["HOME"] = str(SCRATCH_HOME)   # Path.home() -> scratch, never the owner's home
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
ENV, RUN = local_paths.KEYS_FILE, local_paths.RUN_DIR
OPENBB = SCRATCH_HOME / ".openbb_platform"
SETTINGS = OPENBB / "user_settings.json"
check(ENV.resolve().is_relative_to(TMP_LOCAL.resolve()), "the key file is a scratch file")
OPENBB.mkdir()
n_keys = [0]


def key(word="made"):
    n_keys[0] += 1
    return f"{word}UP{n_keys[0]:04d}".ljust(40, "k")


def call(method="GET", body=None, headers=GOOD):
    code, _, obj = keys_api.handle_request(method, "/api/keys", headers, HOST, json.dumps(body).encode() if body is not None else b"")
    return code, obj


def save(**updates):
    return call("POST", {"updates": updates})


def row(name, obj=None):
    return next(k for k in (obj or call()[1])["keys"] if k["env_name"] == name)


def files(env="", creds=None, **settings):
    """Start over with these two files and nothing else."""
    for d in (ENV.parent, OPENBB):
        for p in d.iterdir():
            if p.is_file():
                p.unlink()
    ENV.write_bytes(env.encode())
    SETTINGS.write_text(json.dumps({"credentials": creds or {}, **settings}), encoding="utf-8")
    keys_api._gone.clear()
    ak._pending_mem[0] = None
    ak.PENDING.unlink(missing_ok=True)
    (RUN / "v5.json").unlink(missing_ok=True)


def creds():
    return json.loads(SETTINGS.read_text(encoding="utf-8"))["credentials"]


def next_start():
    with contextlib.redirect_stdout(io.StringIO()):
        check(ak.apply(quiet=True) == 0, "the next start applies the file")
    return creds()


def remove_copies(name, obj):
    ids = [c["id"] for c in obj["copies"] if name.lower() in c["keys"]]
    return call("POST", {"remove_copies": {"name": name, "ids": ids}})[1] if ids else obj


def start(port, start_id=None, pid=None):
    (RUN / "v5.json").write_text(json.dumps({"supervisor": 1, "child": pid or os.getpid(), "port": port, **({"start": start_id} if start_id else {})}), encoding="utf-8")


def waiting():
    return [p["env_name"] for p in call()[1]["pending"]]


# ---------------------------------------------------------------- 1. short keys: refused by Save, cleared, never cut out of other text
files()
for m in keys_api.allowlist():
    if m["is_secret"]:
        n = {"FRED_API_KEY": 32, "BLS_API_KEY": 32, "EIA_API_KEY": 32, "CONGRESS_GOV_API_KEY": 40, "FMP_API_KEY": 32, "POLYGON_API_KEY": 32, "TIINGO_TOKEN": 40,
             "TRADIER_API_KEY": 28, "TRADINGECONOMICS_API_KEY": 11}.get(m["env_name"], 16)
        code, obj = save(**{m["env_name"]: "k" * (n - 1)})
        check(code == 400 and f"at least {n} characters" in obj["detail"], f"{m['env_name']}: {n - 1} characters are refused, and it says how long a key is")
        check(save(**{m["env_name"]: "k" * n})[0] == 200, f"{m['env_name']}: {n} are taken")

FRED, FMP = "fredSECRETaValue00001".ljust(32, "b"), "fmpAlphaBeta12345".ljust(32, "c")
for short, name in (("a", "CONGRESS_GOV_API_KEY"), ("ab12", "EIA_API_KEY"), ("dark", "BLS_API_KEY")):
    for how in ("cleared", "replaced"):
        files(f"{name}={short}\nFRED_API_KEY={FRED}\n# a dark note about ab12\n", {name.lower(): short, "fred_api_key": FRED})
        other = OPENBB / "user_settings.json.bak-20250101-120000"
        other.write_text(json.dumps({"credentials": {"fred_api_key": FRED, "eia_api_key" if name != "EIA_API_KEY" else "bls_api_key": f"x_{short}_y"},
                                     "preferences": {"table_style": "dark", "note": f"tab{short}3", "word": short}}), encoding="utf-8")
        text = ENV.with_name("api_keys.env.bak")
        text.write_text(f"FRED_API_KEY={FRED}\nFMP_API_KEY={FMP}\nMY_OWN={short}\n# {short} dark a ab12\n", encoding="utf-8")
        held = OPENBB / "user_settings.json.bak-20250202-120000"
        held.write_text(json.dumps({"credentials": {name.lower(): short, "fred_api_key": FRED}, "preferences": {"word": short}}), encoding="utf-8")
        before = {p: p.read_bytes() for p in (other, text)}
        code, obj = save(**{name: "" if how == "cleared" else key()})
        check(code == 200, f"a key of {len(short)} letters is {how}")
        check([c["file"] for c in obj["copies"] if name.lower() in c["keys"]] == [held.name], f"{how} {short!r}: only the copy that has it under its name is listed")
        done_ = remove_copies(name, obj)
        check(done_["ok"] and all(p.read_bytes() == b for p, b in before.items()), f"{how} {short!r}: every other key, setting and comment is as it was")
        check(json.loads(held.read_text(encoding="utf-8")) == {"credentials": {"fred_api_key": FRED}, "preferences": {"word": short}}, f"{how} {short!r}: the copy lost that key only")
        check(name not in ENV.read_text(encoding="utf-8").replace(f"{name}=", "", 1) and creds()["fred_api_key"] == FRED and creds().get(name.lower()) != short, "and the files are right")

LONG = key("long")
files(f"EIA_API_KEY={LONG}\n# my key: {LONG}, from the mail\n# was {LONG}9 once\n# old backup: EIA_API_KEY={LONG}\n# CONGRESS_GOV_API_KEY={LONG}\n",
      {"eia_api_key": LONG, "congress_gov_api_key": LONG})
bak = OPENBB / "user_settings - Copy (2).json"
bak.write_text(json.dumps({"credentials": {"eia_api_key": LONG, "congress_gov_api_key": LONG}, "preferences": {"note": LONG, "x": 1}}), encoding="utf-8")
code, obj = save(EIA_API_KEY="")
obj = remove_copies("EIA_API_KEY", obj)
check(json.loads(bak.read_text(encoding="utf-8")) == {"credentials": {"congress_gov_api_key": LONG}, "preferences": {"note": "", "x": 1}}, "the same value under another key's name stays")
check(ENV.read_text(encoding="utf-8") == f"EIA_API_KEY=\n# my key: , from the mail\n# was {LONG}9 once\n# old backup: EIA_API_KEY=\n# CONGRESS_GOV_API_KEY={LONG}\n",
      "comments lose the exact value; a longer word and another key's line stay")
check(not obj["ok"] and "by hand" in obj["removal"]["failed"][0]["reason"] and obj["removal"]["still_in"] == 1, "and it says that a longer word still has it in it")

# ---------------------------------------------------------------- 2. the same key twice in the file
A, B, OTHER = key("first"), key("second"), key("other")
for lines, counts in [((A, ""), A), (("", A), A), ((A, B), B), ((A, "REMOVE"), ""), (("REMOVE", A), A), ((A, A), A), (('"' + A + '"', ""), A), ((A, B, ""), B)]:
    what = " then ".join("first" if A in v else "second" if v == B else v or "blank" for v in lines)
    text = "# mine\n" + f"\nFRED_API_KEY={OTHER}\n".join(f"{'eia_api_key ' if i else 'EIA_API_KEY'}={v}" for i, v in enumerate(lines)) + "\nMY_OWN=1"
    files(text)
    shown = row("EIA_API_KEY")
    check(shown["configured"] is bool(counts) and shown["last4"] == counts[-4:], f"{what}: the page shows the one that counts")
    check(next_start().get("eia_api_key", "") == counts, f"{what}: the next start applies the same one")
    files(text)
    code, obj = save(EIA_API_KEY="")
    left = ENV.read_text(encoding="utf-8")
    check(code == 200 and A not in left and B not in left and left.lower().count("eia_api_key") == 1 and "MY_OWN=1" in left and OTHER in left, f"{what}: Clear leaves one blank line and the rest")
    check(not row("EIA_API_KEY", obj)["configured"] and "eia_api_key" not in next_start(), f"{what}: cleared, and the next start has nothing to apply")
    check(all(redact.contains_secret(f"v {v}") for v in lines if v in (A, B)) and all(v in keys_api._gone.get("eia_api_key", ()) for v in lines if v in (A, B)),
          f"{what}: every old value is a secret and is looked for in copies")
    files(text)
    save(EIA_API_KEY=LONG)
    check(ENV.read_text(encoding="utf-8").lower().count("eia_api_key") == 1 and next_start().get("eia_api_key") == LONG, f"{what}: a new value replaces all of them")
files(f"# odd\u2028EIA_API_KEY={A}\nFRED_API_KEY={B}\n")
check(row("EIA_API_KEY")["configured"] is False and next_start() == {"fred_api_key": B}, "the page and the next start agree on what a line is")

# ---------------------------------------------------------------- 3. a key from the environment
OUT = key("outside")
files()
os.environ["EIA_API_KEY"] = OUT
r = row("EIA_API_KEY")
check(r["configured"] and r["last4"] == OUT[-4:] and r["source"] == "environment", "a key from an environment variable is in use, not 'Not set'")
check("environment variable EIA_API_KEY" in r.get("source_text", "") and r.get("in_environment"), "and where it comes from")
sent = []
real_ask, keys_api._ask = keys_api._ask, lambda url, data: sent.append(url) or (200, b'{"response": {}}')
code, obj = call("POST", {"test": {"name": "EIA_API_KEY"}})
keys_api._ask = real_ask
check(code == 200 and obj["test"]["outcome"] == "works" and obj["test"]["is_saved"] and OUT in sent[0], "Test works on it")
for step in ("with a saved key too", "alone"):
    if step != "alone":
        save(EIA_API_KEY=A)
        check(row("EIA_API_KEY")["last4"] == A[-4:] and row("EIA_API_KEY")["source"] == "terminal", "a saved key goes first")
    code, obj = save(EIA_API_KEY="")
    still = obj.get("still_active", [{}])
    check(code == 200 and [s.get("env_name") for s in still] == ["EIA_API_KEY"] and "stays active until you remove it" in still[0]["message"]
          and "environment variable EIA_API_KEY" in still[0]["message"], f"Clear, {step}: it says that the key stays active and until when")
    check(row("EIA_API_KEY", obj)["configured"] and OUT not in json.dumps(obj), f"Clear, {step}: still shown as in use, the key itself is not")
check(save(FRED_API_KEY="")[1].get("still_active") == [], "a key that is nowhere else is just cleared")
del os.environ["EIA_API_KEY"]
check(not row("EIA_API_KEY")["configured"], "without the variable it is not set")
DOT = key("dotenv")
(OPENBB / ".env").write_text(f"export FRED_API_KEY='{DOT}' # mine\nEIA_API_KEY= # none\nOTHER=1\n", encoding="utf-8")
r = row("FRED_API_KEY")
check(r["configured"] and r["last4"] == DOT[-4:] and ".env" in r.get("source_text", "") and not row("EIA_API_KEY")["configured"], "OpenBB's own .env file counts the same way")
(OPENBB / ".env").unlink()

# ---------------------------------------------------------------- 4. a restart counts whatever the clock says
files()
live = socket.create_server(("127.0.0.1", 0))
PORT = live.getsockname()[1]
now = time.time()
real_time = time.time
for ids in (("one", "two"), (None, None)):                   # a supervisor that names each start, and an older one
    files()
    start(PORT, ids[0])
    os.utime(RUN / "v5.json", (now - 60, now - 60))
    save(EIA_API_KEY=key())
    check(waiting() == ["EIA_API_KEY"], "saved while the service runs: it waits")
    start(PORT, ids[1])
    os.utime(RUN / "v5.json", (now - 115, now - 115))        # the clock went back two minutes before the restart
    check(waiting() == [], "a real restart ends the wait, also after the clock was set back")
files()
start(PORT, "one")
save(EIA_API_KEY=key())
os.utime(RUN / "v5.json", (now + 900, now + 900))
check(waiting() == ["EIA_API_KEY"], "the same process with a later date is no restart")
gone = subprocess.Popen([sys.executable, "-c", ""])
gone.wait()
start(PORT, "two", gone.pid)
check(waiting() == ["EIA_API_KEY"], "nor is a new process that is gone again, whoever answers on the port")
# saved while the service is stopped: nothing to restart
files()
code, obj = save(EIA_API_KEY=key())
check(obj["changed"] == ["EIA_API_KEY"] and not obj["needs_restart"] and not obj["restart_needed"] and obj["restart_services"] == [], "saved while the data service is stopped: no restart is claimed")
start(PORT, "old", gone.pid)
code, obj = save(EIA_API_KEY=key())
check(not obj["needs_restart"] and not obj["restart_needed"], "nor when it died and left its file")
start(PORT, "new")
check(waiting() == [], "and none when it starts later")

# ---------------------------------------------------------------- 5. what BLS says about a key
K = key("bls")
for want, state, message in [
    ("refused", "REQUEST_SUCCEEDED", ["Invalid registration key"]), ("refused", "REQUEST_NOT_PROCESSED", ["Invalid registration key"]),
    ("refused", "REQUEST_FAILED", "Invalid registration key."), ("refused", None, [f"The key:{K} provided by the User is invalid."]),
    ("refused", "REQUEST_SUCCEEDED", [f"The key:{K.upper()} provided by the User is invalid."]), ("refused", "REQUEST_NOT_PROCESSED", ["Your registration key has expired"]),
    ("refused", "REQUEST_NOT_PROCESSED", ["Invalid or missing API registration key"]), ("refused", "REQUEST_NOT_PROCESSED", ["The registrationkey is not valid"]),
    ("unreachable", "REQUEST_NOT_PROCESSED", []), ("unreachable", "REQUEST_NOT_PROCESSED", [""]), ("unreachable", "REQUEST_NOT_PROCESSED", None),
    ("unreachable", "REQUEST_NOT_PROCESSED", [f"Something else about key {K}"]), ("unreachable", "REQUEST_NOT_PROCESSED", ["Invalid year in the request with registration key"]),
    ("unreachable", "REQUEST_NOT_PROCESSED", ["Invalid series for the user with key"]), ("unreachable", "REQUEST_NOT_PROCESSED", ["The request of this key has an invalid start year"]),
    ("limited", "REQUEST_NOT_PROCESSED", [f"Request could not be serviced, as the user with registration key {K} has exceeded the max number of requests."]),
    ("limited", "REQUEST_NOT_PROCESSED", ["Request could not be serviced, as the daily threshold for total number of requests allocated to the user with registration key has been reached."]),
    ("limited", "REQUEST_FAILED", ["Daily request limit reached"]), ("works", "REQUEST_SUCCEEDED", []), ("works", "REQUEST_SUCCEEDED", ["No Data Available for Series CUUR0000SA0 Year: 2025"]),
]:
    got = keys_api._judge("BLS_API_KEY", 200, json.dumps({"status": state, "message": message}).encode(), K)
    check(got == want, f"BLS, {state}: {str(message)[:60]!r} is {want} (got {got})")

# ---------------------------------------------------------------- 6. which cards are locked without keys
files()
import build_dashboards as bd  # noqa: E402
import xwidgets  # noqa: E402

FREE = [("eia", "commodity/petroleum_status_report"), ("bls", "bls/cpi/t3_special_aggregates"), ("bls", "bls/ppi/detailed_report"), ("bls", "bls/employment_situation/summary_establishment"),
        ("bls", "bls/productivity/by_sector"), ("bls", "bls/jolts/beveridge_curve"), ("bls", "economy/survey/bls_search"), ("fred", "fixedincome/rate/ecb")]
defs = {"x": xwidgets.widgets(), "v5": json.loads(catalog("v5").read_text(encoding="utf-8")), "v4": {}}
defs["v5"].setdefault("fixedincome_rate_ecb_fred_obb", {"name": "ECB rates", "endpoint": "/api/v1/fixedincome/rate/ecb", "type": "table",      # not in the
                                                         "params": [{"paramName": "provider", "value": "fred"}]})                               # public layout
bd.load = lambda: defs
builds = {}
for keyed in (False, True):
    bd.credentials = lambda keyed=keyed: set(bd.KEYS.values()) if keyed else set()
    with contextlib.redirect_stdout(io.StringIO()):
        builds[keyed] = bd.build()
bare = builds[False]


def endpoint(b, w):
    return str(defs[b].get(w, {}).get("endpoint", "")).replace("/api/v1/", "").strip("/")


locks, cards = [], {}
for keyed, out in builds.items():
    for d in out["dashboards"]:
        for t in d["tabs"]:
            for it in t["items"]:
                cards.setdefault(keyed, []).append((d["id"], t["id"], it["uid"]))
                if not keyed:
                    locks.append((bd.provider_of(defs[it["backend"]].get(it["widgetId"], {})), endpoint(it["backend"], it["widgetId"]), it.get("needsKey"), "card"))
                    locks += [(bd.provider_of(defs[c["b"]][c["w"]]), endpoint(c["b"], c["w"]), c.get("k"), "choice") for c in it.get("choices", [])]
locks += [(bd.provider_of(defs[m["b"]][m["w"]]), endpoint(m["b"], m["w"]), m.get("k"), "source") for c in bare["concepts"].values() for m in c["members"]]
wrong = [x for x in locks if x[1] and x[0] in bd.KEYS and x[2] != (keys_api.key_for(x[0], x[1]) or {}).get("id")]
check(not wrong, f"cards, library choices and source pickers are locked as the key table says ({len(wrong)} are not: {wrong[:3]})")
for prov, ep in FREE:
    mine = [x for x in locks if x[:2] == (prov, ep)]
    check(mine and not any(x[2] for x in mine) and bd.needs_key(prov, ep) is None, f"{ep} opens without a key")
check(any(x[2] == "bls_api_key" for x in locks) and any(x[2] == "eia_api_key" for x in locks) and any(x[2] == "fred_api_key" for x in locks), "those that need one stay locked")
check(sorted(cards[True]) == sorted(cards[False]), "the same cards with the same ids, with and without keys")
os.environ["EIA_API_KEY"] = OUT
import importlib  # noqa: E402

check("eia_api_key" in importlib.reload(bd).credentials(), "a key from the environment opens the cards too")
del os.environ["EIA_API_KEY"]

# ---------------------------------------------------------------- a POST names its page, no header twice
files()
bare_post = {k: v for k, v in GOOD.items() if k not in ("Origin", "Sec-Fetch-Site")}
check(call("POST", {"updates": {"EIA_API_KEY": key()}}, bare_post)[0] == 403 and not creds(), "a POST without an Origin is refused")
check(call("GET", None, bare_post)[0] == 200, "a GET without one is fine")
import server  # noqa: E402

httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
SITE = f"127.0.0.1:{httpd.server_port}"


def raw(*extra, path="/api/keys", method="POST", body=b'{"updates": {"EIA_API_KEY": ""}}'):
    lines = [f"{method} {path} HTTP/1.1", f"Host: {SITE}", f"Origin: http://{SITE}", "Content-Type: application/json", f"Content-Length: {len(body)}", "Connection: close", *extra]
    with socket.create_connection(("127.0.0.1", httpd.server_port), timeout=20) as c:
        c.sendall("\r\n".join(lines).encode() + b"\r\n\r\n" + body)
        c.settimeout(20)
        answer = b""
        while chunk := c.recv(65536):
            answer += chunk
    return int(answer.split()[1])


check(raw() == 200, "one of each header: answered")
for extra in (f"Origin: http://{SITE}", "Origin: https://evil.example", f"Host: {SITE}", "Content-Type: text/plain", "content-type: application/json"):
    check(raw(extra) == 403, f"twice, {extra.split(':')[0]}: refused")
os.environ["TERMINAL_DEBUG"] = "1"
PASTED = "pastedINTOtheADDRESS0123456789"
with contextlib.redirect_stderr(io.StringIO()) as log:
    raw(path=f"/api/keys?{PASTED}", method="GET", body=b"")
    raw(path=f"/x/none?api_key={PASTED}", method="GET", body=b"")
    raw(path=f"/x/none?v={OUT}", method="GET", body=b"")
    for _ in range(50):
        if log.getvalue().count("\n") >= 3:
            break
        time.sleep(0.02)
del os.environ["TERMINAL_DEBUG"]
check(log.getvalue().count("GET /") == 3 and PASTED not in log.getvalue() and OUT not in log.getvalue(), "the debug log has the requests, without what was put into the address")
httpd.shutdown()

# ---------------------------------------------------------------- both processes know a replaced key at once
files(f"EIA_API_KEY={A}\n", {"eia_api_key": A})
SERVICE = "import sys\nsys.path.insert(0, sys.argv[1])\nimport redact\nredact.redact('starts')\nprint('ready', flush=True)\nfor line in sys.stdin:\n    print(redact.redact(line), end='', flush=True)\n"
service = subprocess.Popen([sys.executable, "-B", "-c", SERVICE, str(ROOT / "terminal")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
check(service.stdout.readline() == "ready\n", "a data service runs")
C1 = key("replaced")
save(EIA_API_KEY=C1)
service.stdin.write(f"registration {C1} and {A} reached\n")
service.stdin.flush()
check(service.stdout.readline() == "registration REDACTED and REDACTED reached\n", "the data service masks the new key and the old one at once")
C2 = key("elsewhere")
redact.redact("the page has just looked at the files")
subprocess.run([sys.executable, "-B", "-c", "import sys\nsys.path[:0] = sys.argv[1:3]\nimport keys_api\nkeys_api.save_keys({'EIA_API_KEY': sys.argv[3]})", str(ROOT / "terminal"), str(ROOT / "scripts"), C2], check=True, timeout=60)
check(redact.redact(f"v {C2} {C1}") == "v REDACTED REDACTED", "so does the page when another program replaced it")
service.stdin.close()
service.wait(20)

# percent-encoded in any way
SIGNS = "ab+cd/ef=gh~12345"
redact.register_secret(SIGNS)
for text in ("ab%2bcd%2fef%3dgh~12345", "ab%2Bcd/ef=gh~12345", "ab+cd%2fef=gh%7e12345", "ab%2bcd%2Fef%3Dgh~12345", "ab%252Bcd%252fef%253Dgh~12345", "%61b+cd/ef=gh~12345"):
    check(redact.redact(f"GET /x/{text} 404") == "GET /x/REDACTED 404" and redact.redact_obj([text]) == ["REDACTED"], f"masked as {text}")
check(redact.redact("rose 5%, see /a%20b") == "rose 5%, see /a%20b", "other text with a percent sign stays")

# ---------------------------------------------------------------- the list of copies: real backups only
files(f"EIA_API_KEY={A}\n", {"eia_api_key": A})
copies = ["user_settings.json.bak", "user_settings.json.bak-20250101-120000", "user_settings.json.bak-20250101-120000-123456-auto", "user_settings - Copy.json",
          "Copy of user_settings.json", "user_settings (1).json", "user_settings_backup.json", "user_settings.json.old", "user_settings.json~", "backup_user_settings_20250101.json"]
others = ["user_settings_work.json", "user_settings_notes.json", "user_settings2go.json", "my_user_settings.json", "user_settings.schema.json", "user_settings_old_ideas.json"]
for f in copies + others:
    (OPENBB / f).write_text(json.dumps({"credentials": {"eia_api_key": A}}), encoding="utf-8")
for f in ("api_keys.env.bak", "api_keys_notes.md", "api_keys.example.env"):
    ENV.with_name(f).write_text(f"EIA_API_KEY={A}\n", encoding="utf-8")
listed = {c["file"] for c in call()[1]["copies"]}
check(listed == {*copies, "api_keys.env.bak"}, f"copies are listed, other files are not (extra {sorted(listed - set(copies))}, missing {sorted(set(copies) - listed)})")

# ---------------------------------------------------------------- a long blank line costs no time
files("EIA_API_KEY=\n#" + " " * 30_000 + "!\n" + " " * 30_000 + "!\nEIA_API_KEY" + " " * 30_000 + "!\nMY=x" + " " * 30_000 + "!\n")
ENV.with_name("api_keys.env.bak").write_bytes(ENV.read_bytes() + f"EIA_API_KEY={A}\n".encode())
t0 = time.perf_counter()
obj = remove_copies("EIA_API_KEY", call()[1])
check(obj["ok"] and time.perf_counter() - t0 < 1.5, f"long blank lines are read at once ({time.perf_counter() - t0:.2f} s)")

# ---------------------------------------------------------------- a save that fails: no mark, a clear sentence
real_write = ak.write_atomic
for earlier in ([], ["FRED_API_KEY"]):
    for good in (0, 1, 2):
        files(f"EIA_API_KEY={A}\n", {"eia_api_key": A})
        start(PORT, "one")
        if earlier:
            save(FRED_API_KEY=B)
        before = {p: p.read_bytes() for p in (ENV, SETTINGS)}
        calls = [0]

        def full(path, *a, good=good, calls=calls, **k):
            calls[0] += 1
            if calls[0] > good:
                raise OSError(28, "No space left on device")
            return real_write(path, *a, **k)
        ak.write_atomic = full
        code, obj = save(EIA_API_KEY=B)
        ak.write_atomic = real_write
        check(code == 409 and waiting() == earlier, f"a disk that is full after {good} files: not saved, {earlier or 'nothing'} waits")
        ak._pending_mem[0] = None
        check(sorted(ak.read_pending()) == [e.lower() for e in earlier], "and another program reads the same list")
        if good < 2:
            check(all(p.read_bytes() == b for p, b in before.items()), "both files as before")
files(f"EIA_API_KEY={A}\n", {"eia_api_key": A})
ak.LOCK.unlink(missing_ok=True)
ak.LOCK.mkdir()                                              # cannot be opened as a file, as in a folder without rights
for what, body in (("Save", {"updates": {"EIA_API_KEY": B}}), ("Clear", {"updates": {"EIA_API_KEY": ""}}), ("removing copies", {"remove_copies": {"name": "EIA_API_KEY", "ids": ["0" * 16]}})):
    code, obj = call("POST", body)
    check(code == 409 and "keys.lock" in obj["detail"] and "nothing was changed" in obj["detail"], f"{what} without a lock file: said so ({code})")
check(call()[0] == 200 and creds() == {"eia_api_key": A}, "the page still opens, nothing was saved")
with contextlib.redirect_stdout(io.StringIO()) as said:
    check(ak.apply(quiet=True) == 2 and "keys.lock" in said.getvalue(), "Setup-Keys says it too")
ak.LOCK.rmdir()
live.close()
done("test_keys_rules")
