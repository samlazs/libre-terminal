"""Exercise the changed-lines gate against real zero-context git patches."""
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
test.write_text("assert count >= 20\n", encoding="utf8")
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
test.write_text("assert count >= 30\n", encoding="utf8")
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
done("test_changed_lines")
