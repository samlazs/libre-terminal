"""Exercise the changed-lines gate against real zero-context git patches."""
import os
import subprocess
import sys

from _common import ROOT, check, done, make_tmp_dir

repo = make_tmp_dir("changed-lines-")
gate = ROOT / "scripts" / "check_changed_lines.py"


def git(*args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def run():
    return subprocess.run([sys.executable, str(gate), "--base", "HEAD"], cwd=repo, text=True, capture_output=True)


git("init")
test = repo / "test_case.py"
test.write_text("assert count >= 20\nassert x == 10\n", encoding="utf8")
empty = repo / "test_empty.py"
empty.touch()
removed = repo / "test_removed.py"
removed.write_text("assert critical()\n", encoding="utf8")
manifest = repo / "scripts/tests/minimums.txt"
manifest.parent.mkdir(parents=True)
manifest.write_text("test_a 9 9 9\ntest_b 8 8 8\n", encoding="ascii")
git("add", ".")
git("-c", "user.name=Fixture", "-c", "user.email=test@example.invalid", "commit", "-m", "base")
# Split planted examples so this suite doesn't need exemptions from its own gate.
test.write_text("assert count >= 2\n@unittest.skip('later')\ncheck(True, 'ignored')\n", encoding="utf8")
ui = repo / "app.js"
ui.write_text("try { load(); } cat" "ch (err) {}\n// TO" "DO finish\nbutton.dis" "abled = true;\nvalue = null;\n", encoding="utf8")
api = repo / "app.py"
api.write_text("def f():\n    pass\ntry:\n    work()\nexcept Exception:\n    pass\n", encoding="utf8")
git("add", ".")
bad = run()
check(bad.returncode == 1, f"planted defects blocked: {bad.stderr}")
for needle in ("test_case.py:1:", "test_case.py:2:", "test_case.py:3:", "app.js:1:", "app.js:2:",
               "app.js:3:", "app.js:4:", "app.py:2:", "app.py:6:"):
    check(needle in bad.stdout, f"caught {needle} in {bad.stdout}")
test.write_text("assert count >= 30\nassert x == 10\n", encoding="utf8")
api.write_text('return {"value": None, "reason": "No observations"}\n', encoding="utf8")
ui.write_text("button.dis" "abled = true; // lt-allow: unavailable during submission\n", encoding="utf8")
good = run()
check(good.returncode == 0 and "unavailable during submission" in good.stdout, "reasoned blank and visible exception pass")
ui.write_text("button.dis" "abled = true; // lt-allow:\n", encoding="utf8")
check(run().returncode == 1, "empty justification fails")
for line in ('value = "\u2014";', 'return {value: null, reason: ""};', 'price = null; // lt-allow:'):
    ui.write_text(line + "\n", encoding="utf8")
    check(run().returncode == 1, "display blanks need a reason: " + ascii(line))
ui.write_text('return {value: null, reason: "No data"};\n', encoding="utf8")
check(run().returncode == 0, "explicit reason alongside a blank display value")
ui.write_text('const row = {\n value: null,\n reason: "No observations"\n};\nlet price = null;\nel("option", { value: "" });\n', encoding="utf8")
api.write_text('result = None\nvalue = ""\nreturn {\n "value": None,\n "reason": "Market closed"\n}\n', encoding="utf8")
check(run().returncode == 0, "multi-line reasons, locals and default options")
api.write_text('row = {"value": None}\n', encoding="utf8")
check(run().returncode == 1, "a dict assignment is not a local blank initializer")
for reason in ("-", " ", "n/a"):
    api.write_text('return {"value": None, "reason": "' + reason + '"}\n', encoding="utf8")
    check(run().returncode == 1, "empty reason " + repr(reason))
api.write_text("except Exception as exc:\n    log.warning(exc)\n    return None\n", encoding="utf8")
ui.write_text("try { load() } cat" "ch (e) { console.warn(e); }\n", encoding="utf8")
test.write_text("assert x != 0\nassert count >= 20\n", encoding="utf8")
test_js = repo / "test_case.js"
test_js.write_text("if (" "false) { ok(true); }\n", encoding="utf8")
removed.unlink()
empty.unlink()
manifest.write_text("test_a 9 8 9\n", encoding="ascii")
git("add", "-A")
bad = run()
for finding in ("app.py:2:", "app.js:1:", "test_case.js:1:", "test_case.py:1:", "deleted test file", "test_empty.py:1:",
                "removed suite test_b", "lowered minimum test_a"):
    check(finding in bad.stdout, f"should block {finding}: {bad.stdout}")
git("restore", "--source=HEAD", "--staged", "--worktree", ".")
test.write_text("print('only')\n", encoding="utf8")
check("net loss" in run().stdout, "lost assertion")
test.write_text("# lt-allow-loss: test_case.py: covered by the replacement suite\n", encoding="utf8")
os.environ["GITHUB_ACTIONS"] = "true"
notice = run()
check(not notice.returncode and "::notice " in notice.stdout, "reviewable exception for a lost assertion")
done("test_changed_lines")
