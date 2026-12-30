"""In-app API keys (terminal/keys_api.py), the shared DPAPI helper (terminal/dpapi.py) and redact.invalidate_key_cache().

Covers: strict same-origin guard (cross-site Sec-Fetch-Site, foreign Origin, bad Host refused, TERMINAL_EXTRA_ORIGINS
never honored); 405 on HEAD/OPTIONS, 413 over 16 KiB, 415 without a JSON content type, 400 on unknown names, control
characters and non-string values; Cache-Control: no-store on every answer; no raw secret in any answer; the allowlist
parsed from config/api_keys.example.env; save/remove round trip through api_keys.env (comments and order kept) and
user_settings.json (removed keys and their companions deleted through apply_keys.merge); redact masks a saved key at
once; the sealed AI key store (DPAPI on Windows) never touches api_keys.env, user_settings.json or state.json.
Everything runs in scratch folders: never the real local/ folder or ~/.openbb_platform.
"""

import json
import os
import sys
import tempfile
from pathlib import Path

from _common import ROOT, TMP_LOCAL, check, done, make_tmp_dir

SCRATCH_HOME = Path(tempfile.mkdtemp(prefix="home-", dir=TMP_LOCAL))
os.environ["USERPROFILE"] = str(SCRATCH_HOME)                       # Path.home() -> scratch, never the owner's home
os.environ["HOME"] = str(SCRATCH_HOME)
EVIL = "https://evil.example"
os.environ["TERMINAL_EXTRA_ORIGINS"] = EVIL                          # must never open /api/keys

import dpapi  # noqa: E402
import keys_api  # noqa: E402
import local_paths  # noqa: E402
import redact  # noqa: E402

check(Path.home().resolve() == SCRATCH_HOME.resolve(), "home is the scratch folder")
check(local_paths.LOCAL.resolve().is_relative_to(TMP_LOCAL.resolve()), "local/ is the temporary folder")
check(local_paths.AI_DIR == local_paths.LOCAL / "ai", "AI_DIR is local/ai")
check("ai/" in local_paths.README_TEXT, "README mentions ai/")
local_paths.ensure()
check(not local_paths.AI_DIR.exists(), "ensure() does not create local/ai")

HOST = "127.0.0.1:6950"
GOOD = {"Host": HOST, "Origin": "http://" + HOST, "Sec-Fetch-Site": "same-origin"}
JSONH = dict(GOOD, **{"Content-Type": "application/json"})
OAI, ANT = "open" + "ai", "ant" + "hropic"                          # provider ids, spelled apart

work = make_tmp_dir("keys-")
ENV = work / "api_keys.env"
SETTINGS = work / ".openbb_platform" / "user_settings.json"
AI = work / "ai"
REAL_STATE = local_paths.STATE_FILE
STATE_EXISTED = REAL_STATE.exists()
STATE_BEFORE = REAL_STATE.read_bytes() if STATE_EXISTED else None


def call(method, headers=None, body=b"", path="/api/keys", env=ENV, settings=SETTINGS, ai=AI, host=HOST):
    if isinstance(body, (dict, list)):
        body = json.dumps(body).encode()
    code, h, obj = keys_api.handle_request(method, path, GOOD if headers is None else headers, host, body,
                                           env_file=env, settings_path=settings, ai_dir=ai)
    check(h.get("Cache-Control") == "no-store", f"{method} {path} {code}: Cache-Control no-store")
    check(isinstance(obj, dict), f"{method} {path} {code}: a JSON object")
    return code, h, obj


SEEN_SECRETS: list = []


def no_secret(obj, what):
    text = json.dumps(obj)
    for s in SEEN_SECRETS:
        check(s not in text, f"{what}: raw secret not echoed")


# ---------------------------------------------------------------- allowlist from the template
meta = {k["env_name"]: k for k in keys_api.allowlist()}
for name in ("FRED_API_KEY", "BLS_API_KEY", "EIA_API_KEY", "CONGRESS_GOV_API_KEY", "FMP_API_KEY", "CFTC_APP_TOKEN",
             "POLYGON_API_KEY", "TIINGO_TOKEN", "TRADIER_API_KEY", "TRADIER_ACCOUNT_TYPE", "INTRINIO_API_KEY",
             "BENZINGA_API_KEY", "TRADINGECONOMICS_API_KEY"):
    check(name in meta, f"allowlist has {name}")
check(meta["FRED_API_KEY"]["tier"] == "free" and meta["CFTC_APP_TOKEN"]["tier"] == "other"
      and meta["INTRINIO_API_KEY"]["tier"] == "paid", "tiers from the template sections")
check(meta["FRED_API_KEY"]["id"] == "fred_api_key" and meta["FRED_API_KEY"]["label"] == "FRED", "id and label")
check(meta["FRED_API_KEY"]["signup_url"] == "https://fredaccount.stlouisfed.org/apikeys", "signup url")
check(meta["INTRINIO_API_KEY"]["signup_url"] == "https://intrinio.com" and meta["INTRINIO_API_KEY"]["description"], "same-line url")
check(meta["FRED_API_KEY"]["description"].startswith("800k+"), "description")
check(meta["TRADIER_ACCOUNT_TYPE"]["is_secret"] is False and meta["FRED_API_KEY"]["is_secret"] is True, "is_secret")
check(all(m["signup_url"].startswith("https://") for m in meta.values()), "every key has an https signup url")
bad_tpl = work / "bad.env"
bad_tpl.write_text("# ---------- Free ----------\n# X: y\n#   https://x.example\nfred_api_key=\n", encoding="utf-8")
try:
    keys_api.parse_template(bad_tpl)
    check(False, "a malformed template is refused")
except ValueError:
    check(True, "a malformed template is refused")

# ---------------------------------------------------------------- guards
code, _, _ = call("GET")
check(code == 200, "GET same origin: 200")
code, _, _ = call("GET", {"Host": HOST})
check(code == 200, "GET without Origin (address bar): 200")
for label, hdrs in [
    ("foreign Origin", {"Host": HOST, "Origin": EVIL}),
    ("extra origin listed in TERMINAL_EXTRA_ORIGINS", {"Host": HOST, "Origin": EVIL, "Sec-Fetch-Site": "cross-site"}),
    ("extra origin without Sec-Fetch-Site", {"Host": HOST, "Origin": EVIL}),
    ("Sec-Fetch-Site cross-site", {"Host": HOST, "Sec-Fetch-Site": "cross-site"}),
    ("Sec-Fetch-Site same-site", {"Host": HOST, "Sec-Fetch-Site": "same-site"}),
    ("Origin null", {"Host": HOST, "Origin": "null"}),
    ("Origin of another port", {"Host": HOST, "Origin": "http://127.0.0.1:9999"}),
]:
    for m in ("GET", "POST"):
        hh = dict(hdrs, **{"Content-Type": "application/json"}) if m == "POST" else hdrs
        code, _, obj = call(m, hh, {"updates": {"FRED_API_KEY": "abcdefgh12345678"}} if m == "POST" else b"")
        check(code == 403, f"{m} {label}: 403 (got {code})")
check(not ENV.exists() and not SETTINGS.exists(), "refused POSTs wrote nothing")
code, _, _ = call("GET", {"Origin": "http://" + HOST}, host="")
check(code == 403, "missing Host: 403")
code, _, _ = call("GET", {"Host": "evil.example:6950", "Origin": "http://evil.example:6950"}, host="evil.example:6950")
check(code == 403, "non-loopback Host (DNS rebinding): 403")
code, _, _ = call("GET", {"Host": "evil.example", "Origin": "http://" + HOST}, host=HOST)
check(code == 403, "Host header that disagrees with the server's: 403")
check(keys_api.is_strict_same_origin(GOOD, HOST) and not keys_api.is_strict_same_origin({"Host": HOST, "Origin": EVIL}, HOST),
      "is_strict_same_origin")
for m in ("HEAD", "OPTIONS", "PUT", "DELETE"):
    code, h, _ = call(m)
    check(code == 405 and "GET" in h.get("Allow", ""), f"{m}: 405 with Allow")
code, _, _ = call("GET", path="/api/keys/other")
check(code == 404, "unknown path: 404")
code, _, _ = call("POST", JSONH, b"{" + b" " * (16 * 1024) + b"}")
check(code == 413, "body over 16 KiB: 413")
code, _, _ = call("POST", GOOD, {"updates": {"FRED_API_KEY": "abcdefgh12345678"}})
check(code == 415, "POST without JSON content type: 415")
code, _, _ = call("POST", dict(GOOD, **{"Content-Type": "text/plain"}), {"updates": {"FRED_API_KEY": "abcdefgh12345678"}})
check(code == 415, "POST text/plain: 415")
for label, body in [
    ("unknown key name", {"updates": {"NOT_A_KEY": "abcdefgh12345678"}}),
    ("lower-case name", {"updates": {"fred_api_key": "abcdefgh12345678"}}),
    ("newline injection", {"updates": {"FRED_API_KEY": "abcdefgh\nFMP_API_KEY=evil12345"}}),
    ("trailing newline", {"updates": {"FRED_API_KEY": "abcdefgh12345678\n"}}),
    ("carriage return", {"updates": {"FRED_API_KEY": "abcd\refgh12345678"}}),
    ("NUL", {"updates": {"FRED_API_KEY": "abcd\x00efgh12345678"}}),
    ("unicode line separator", {"updates": {"FRED_API_KEY": "abcd efgh12345678"}}),
    ("non-string value", {"updates": {"FRED_API_KEY": 12345678}}),
    ("list value", {"updates": {"FRED_API_KEY": ["a"]}}),
    ("REMOVE keyword", {"updates": {"FRED_API_KEY": "REMOVE"}}),
    ("account type outside the enum", {"updates": {"TRADIER_ACCOUNT_TYPE": "production"}}),
    ("updates not an object", {"updates": ["FRED_API_KEY"]}),
    ("unknown field", {"updatez": {}}),
    ("nothing to do", {}),
    ("not an object", ["x"]),
    ("unknown AI provider", {"ai_updates": {"mistral": "abcdefgh12345678"}}),
    ("AI newline", {"ai_updates": {OAI: "sk-abc\ndef12345"}}),
]:
    code, _, obj = call("POST", JSONH, body)
    check(code == 400, f"{label}: 400 (got {code})")
code, _, _ = call("POST", JSONH, b"{not json")
check(code == 400, "malformed JSON: 400")
code, _, _ = call("POST", JSONH, b"\xff\xfe")
check(code == 400, "not UTF-8: 400")
check(not ENV.exists() and not SETTINGS.exists() and not AI.exists(), "rejected POSTs wrote nothing")

# ---------------------------------------------------------------- save round trip
template = local_paths.KEYS_TEMPLATE.read_text(encoding="utf-8")
FRED = "fredSECRETvalue0001".ljust(32, "x")
EIA = "eiaSECRETvalue0002".ljust(32, "x")
TRAD = "tradierSECRETvalue0003".ljust(32, "x")
SHORT = "ab12"
SEEN_SECRETS += [FRED, EIA, TRAD]
(local_paths.RUN_DIR / "v5.json").write_text(json.dumps({"child": os.getpid(), "port": 1, "start": "a"}), encoding="utf-8")   # a service that runs
check(not redact.contains_secret(FRED), "the FRED value is not masked before it is saved")
code, _, obj = call("POST", JSONH, {"updates": {"FRED_API_KEY": FRED, "EIA_API_KEY": "  " + EIA + "  ",
                                                "TRADIER_API_KEY": TRAD, "BLS_API_KEY": ""}})
check(code == 200, f"save: 200 (got {code} {obj})")
no_secret(obj, "POST answer")
check(obj.get("needs_restart") is True and obj.get("restart_needed") is True, "save: a restart is needed")
check(redact.contains_secret(FRED) and redact.contains_secret(EIA) and redact.contains_secret(TRAD),
      "saved keys are masked at once")
check(FRED not in redact.redact(f"GET https://api.example/x?q={FRED}"), "redact() hides a saved key")
by = {k["env_name"]: k for k in obj["keys"]}
check(by["FRED_API_KEY"]["configured"] and by["FRED_API_KEY"]["last4"] == FRED[-4:], "FRED configured, last4")
check(by["FRED_API_KEY"]["needs_restart"] and not by["BLS_API_KEY"]["needs_restart"], "per-key needs_restart")
check(not by["BLS_API_KEY"]["configured"] and by["BLS_API_KEY"]["last4"] == "", "BLS not configured")
check(set(by["FRED_API_KEY"]) >= {"id", "env_name", "label", "description", "signup_url", "tier", "configured", "last4",
                                  "needs_restart"}, "key metadata fields")
env_text = ENV.read_text(encoding="utf-8")
check(f"FRED_API_KEY={FRED}\n" in env_text and f"EIA_API_KEY={EIA}\n" in env_text and f"TRADIER_API_KEY={TRAD}\n" in env_text,
      "api_keys.env has the saved keys (trimmed)")
tpl_lines, env_lines = template.splitlines(), env_text.splitlines()
check(len(tpl_lines) == len(env_lines), "api_keys.env keeps the template's line count")
check(all(a == b for a, b in zip(tpl_lines, env_lines) if not a[:1].isalpha()), "comments and blank lines kept in place")
check([ln.split("=")[0] for ln in tpl_lines if ln[:1].isalpha()] == [ln.split("=")[0] for ln in env_lines if ln[:1].isalpha()],
      "key order kept")
check("\r" not in env_text and not env_text.startswith("﻿"), "LF, no BOM")
creds = json.loads(SETTINGS.read_text(encoding="utf-8"))["credentials"]
check(creds.get("fred_api_key") == FRED and creds.get("eia_api_key") == EIA and creds.get("tradier_api_key") == TRAD,
      "user_settings.json has the saved keys")
check(creds.get("tradier_account_type") == "sandbox", "the companion account type is written with the Tradier key")
check(not SETTINGS.with_name(SETTINGS.name + ".tmp").exists() and not list(work.glob("*.tmp")), "no temp files left")
import apply_keys  # noqa: E402  (terminal/keys_api.py loaded it)
check(apply_keys.STAMP.exists(), "the apply stamp is updated")
check(json.loads(apply_keys.STAMP.read_text(encoding="utf-8"))["env_mtime"] >= ENV.stat().st_mtime - 0.001,
      "stamp matches api_keys.env")

code, _, obj = call("GET")
check(code == 200, "GET after save: 200")
no_secret(obj, "GET answer")
by = {k["env_name"]: k for k in obj["keys"]}
check(by["EIA_API_KEY"]["configured"] and by["EIA_API_KEY"]["last4"] == EIA[-4:] and obj["restart_needed"], "GET masked")
check(by["TRADIER_ACCOUNT_TYPE"].get("value") == "sandbox" and by["TRADIER_ACCOUNT_TYPE"]["last4"] == "", "enum shown as is")
check(isinstance(obj.get("ai_keys"), list) and {a["provider"] for a in obj["ai_keys"]} >= {"openrouter", OAI, "custom"},
      "GET lists the AI providers")

# a short secret: never even a last4
code, _, obj = call("POST", JSONH, {"updates": {"CONGRESS_GOV_API_KEY": SHORT}})
check(code == 400 and "at least 40 characters" in obj["detail"], "too short to be a key: refused, and how long one is")
ENV.write_text(ENV.read_text(encoding="utf-8").replace("CONGRESS_GOV_API_KEY=", "CONGRESS_GOV_API_KEY=" + SHORT), encoding="utf-8")   # typed into the file
code, _, obj = call("GET")
by = {k["env_name"]: k for k in obj["keys"]}
check(code == 200 and by["CONGRESS_GOV_API_KEY"]["configured"] and by["CONGRESS_GOV_API_KEY"]["last4"] == "",
      "a key under 8 characters: configured, no last4")

# ---------------------------------------------------------------- removal round trip
before_settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
before_settings["preferences"] = {"keep": "me"}
before_settings["credentials"]["other_cred"] = "untouched-value-123"
SETTINGS.write_text(json.dumps(before_settings), encoding="utf-8")
code, _, obj = call("POST", JSONH, {"updates": {"TRADIER_API_KEY": "", "EIA_API_KEY": None}})
check(code == 200, f"remove: 200 (got {code})")
no_secret(obj, "remove answer")
env_text = ENV.read_text(encoding="utf-8")
check("\nTRADIER_API_KEY=\n" in env_text and "\nEIA_API_KEY=\n" in env_text, "removed keys written as KEY=")
check(f"FRED_API_KEY={FRED}\n" in env_text and "TRADIER_ACCOUNT_TYPE=sandbox\n" in env_text, "other lines kept")
after = json.loads(SETTINGS.read_text(encoding="utf-8"))
creds = after["credentials"]
check("tradier_api_key" not in creds and "eia_api_key" not in creds, "user_settings.json: removed keys deleted")
check("tradier_account_type" not in creds, "user_settings.json: the Tradier companion deleted with its key")
check(creds.get("fred_api_key") == FRED and creds.get("other_cred") == "untouched-value-123"
      and after.get("preferences") == {"keep": "me"}, "user_settings.json: everything else kept")
check(len(list(SETTINGS.parent.glob("user_settings.json.bak-*"))) <= 3, "at most three backups")
by = {k["env_name"]: k for k in obj["keys"]}
check(not by["EIA_API_KEY"]["configured"] and not by["TRADIER_API_KEY"]["configured"], "removed keys not configured")

# ---------------------------------------------------------------- invalid user_settings.json is never overwritten
bad_settings = work / "bad" / "user_settings.json"
bad_settings.parent.mkdir()
bad_settings.write_text("{oops", encoding="utf-8")
env2 = work / "env2.env"
code, _, obj = call("POST", JSONH, {"updates": {"FRED_API_KEY": FRED}}, env=env2, settings=bad_settings)
check(code == 409 and bad_settings.read_text(encoding="utf-8") == "{oops" and not env2.exists(),
      "unreadable user_settings.json: 409, nothing written")

# ---------------------------------------------------------------- invalidate_key_cache (default local/api_keys.env)
FILEVAL = "fileONLYvalue0004xyz"
redact.redact("prime the cache")
local_paths.KEYS_FILE.write_text(f"FRED_API_KEY={FILEVAL}\n", encoding="utf-8")
check(redact.contains_secret(FILEVAL), "a value another program wrote is masked at once")
seen_files = redact._files_sig
redact._files_sig = lambda: redact._seen_files[0]                    # a change that cannot be seen from outside
local_paths.KEYS_FILE.write_text(f"FRED_API_KEY={FILEVAL}2\nEIA_API_KEY=onlyAFTERinvalidate05\n", encoding="utf-8")
check(not redact.contains_secret("onlyAFTERinvalidate05"), "the cache is used while nothing changed")
redact.invalidate_key_cache()
check(redact.contains_secret("onlyAFTERinvalidate05"), "invalidate_key_cache(): re-read at once")
redact._files_sig = seen_files
local_paths.KEYS_FILE.write_text(f"FRED_API_KEY={FILEVAL}\n", encoding="utf-8")
redact.redact("read again")
code, _, obj = keys_api.handle_request("POST", "/api/keys", JSONH, HOST, json.dumps({"updates": {"FRED_API_KEY": ""}}).encode(),
                                       settings_path=SETTINGS, ai_dir=AI)
check(code == 200 and "FRED_API_KEY=\n" in local_paths.KEYS_FILE.read_text(encoding="utf-8"), "default env file: removed")
check(redact.contains_secret(FILEVAL), "a removed key stays masked: it still works, and a running service still uses it")
check(FILEVAL not in redact._known, "removal refreshes the key cache at once")

# ---------------------------------------------------------------- AI key vault
env_snapshot = ENV.read_bytes()
settings_snapshot = SETTINGS.read_bytes()
ai_dir = work / "ai-vault"
OR_KEY = "sk-or-v1-0123456789abcdefSECRET"
OA_KEY = "sk-proj-abcdefghijklmnopSECRET"
SEEN_SECRETS += [OR_KEY, OA_KEY]
check(keys_api.load_ai_keys(ai_dir) == {} and not ai_dir.exists(), "empty vault: nothing loaded, nothing created")
res = keys_api.set_ai_key("openrouter", OR_KEY, ai_dir)
no_secret(res, "set_ai_key answer")
check(res.get("provider") == "openrouter" and res.get("configured") and res.get("last4") == OR_KEY[-4:], "set_ai_key: masked")
sealed = ai_dir / "keys.sealed"
if sys.platform == "win32":
    check(sealed.exists() and OR_KEY.encode() not in sealed.read_bytes(), "AI keys file exists and holds no plaintext")
    try:
        dpapi.unprotect(sealed.read_bytes(), b"another-entropy")
        check(False, "the AI vault needs its own entropy")
    except ValueError:
        check(True, "the AI vault needs its own entropy")
else:                                                  # no DPAPI (terminal/dpapi.py): not encrypted, but nobody else may read it
    check((sealed.stat().st_mode & 0o777) == 0o600, "AI keys file is readable by its owner only")
redact._registered.discard(OR_KEY)
redact._registered_snap[0] = tuple(v for v in redact._registered_snap[0] if v != OR_KEY)
check(keys_api.load_ai_keys(ai_dir) == {"openrouter": OR_KEY}, "load_ai_keys round trip")
check(redact.contains_secret(OR_KEY), "load_ai_keys registers every loaded secret")
check(keys_api.get_ai_key("openrouter", ai_dir) == OR_KEY and keys_api.get_ai_key(OAI, ai_dir) is None, "get_ai_key")
try:
    keys_api.set_ai_key("mistral", "abcdefgh12345678", ai_dir)
    check(False, "unknown provider refused")
except ValueError:
    check(True, "unknown provider refused")
code, _, obj = call("POST", JSONH, {"ai_updates": {OAI: OA_KEY}}, ai=ai_dir)
check(code == 200 and obj.get("needs_restart") is False, "POST ai_updates: 200, no restart")
no_secret(obj, "POST ai_updates answer")
ai_by = {a["provider"]: a for a in obj["ai_keys"]}
check(ai_by[OAI]["configured"] and ai_by[OAI]["last4"] == OA_KEY[-4:] and ai_by["openrouter"]["configured"]
      and not ai_by[ANT]["configured"], "AI keys listed masked")
check(redact.contains_secret(OA_KEY), "a saved AI key is masked at once")
lst = keys_api.list_ai_keys(ai_dir)
check([a["provider"] for a in lst] == list(keys_api.AI_PROVIDERS), "list_ai_keys: every provider in order")
no_secret(lst, "list_ai_keys")
code, _, obj = call("POST", JSONH, {"ai_updates": {"openrouter": ""}}, ai=ai_dir)
check(code == 200 and keys_api.load_ai_keys(ai_dir) == {OAI: OA_KEY}, "ai_updates '' removes")
res = keys_api.delete_ai_key(OAI, ai_dir)
check(res.get("configured") is False and keys_api.load_ai_keys(ai_dir) == {}, "delete_ai_key")
check(ENV.read_bytes() == env_snapshot and SETTINGS.read_bytes() == settings_snapshot, "AI keys never touch api_keys.env or user_settings.json")
check(REAL_STATE.exists() == STATE_EXISTED and (not STATE_EXISTED or REAL_STATE.read_bytes() == STATE_BEFORE), "state.json untouched")
check(not (SCRATCH_HOME / ".openbb_platform").exists(), "the default settings path was never written")

# ---------------------------------------------------------------- dpapi helper
blob_path = work / "x.sealed"
dpapi.seal_file(blob_path, b"payload-123", b"test-entropy")
check(dpapi.unseal_file(blob_path, b"test-entropy") == b"payload-123", "seal_file / unseal_file round trip")
check(dpapi.unseal_file(work / "missing.sealed", b"test-entropy") is None, "unseal_file of a missing file: None")
if sys.platform == "win32":
    check(b"payload-123" not in blob_path.read_bytes(), "sealed file holds no plaintext")
    check(dpapi.unprotect(dpapi.protect(b"abc", b"e1"), b"e1") == b"abc", "protect / unprotect")
    check(dpapi.unprotect(dpapi.protect(b"", b"e1"), b"e1") == b"", "empty payload")
    try:
        dpapi.unseal_file(blob_path, b"wrong")
        check(False, "wrong entropy refused")
    except ValueError:
        check(True, "wrong entropy refused")
    try:
        dpapi.unprotect(b"not a dpapi blob", b"e1")
        check(False, "garbage refused")
    except ValueError:
        check(True, "garbage refused")
else:
    check((blob_path.stat().st_mode & 0o777) == 0o600, "owner-only file elsewhere")
    try:
        dpapi.protect(b"abc", b"e1")
        check(False, "protect outside Windows raises OSError")
    except OSError:
        check(True, "protect outside Windows raises OSError")

check(ROOT.exists(), "project root")
done("test_keys_api")
