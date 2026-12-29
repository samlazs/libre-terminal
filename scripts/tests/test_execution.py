"""Regression tests for strict proof of execution."""
import re

from pathlib import Path
from unittest import mock

import _catalogs
from _common import ROOT, browser_server, check, done, make_tmp_dir
from run_all import audit, minimums, strict_plan, select_tests

proof = "test_demo: 12 checks passed\nCASE static\nCASE desktop\nCASE mobile\n"
expected = ("static", "desktop", "mobile")
check(not audit(expected, proof, 0), "all required cases executed")
for fault, output in [
    ("missing", proof.replace("CASE desktop", "")),
    ("duplicate", proof + "CASE desktop\n"),
    ("unknown", proof + "CASE bogus\n"),
    ("skipped", proof + "test_demo: skipped: missing browser\n"),
    ("TIMEOUT", "TIMEOUT"),
    ("zero", proof.replace("12", "0")),
]:
    check(fault in " ".join(audit(expected, output, 0)), fault + " fails strict coverage")
check(audit(expected, proof, 1), "an unsuccessful child fails even with complete output")
for platform in ("win32", "darwin", "linux"):
    core, browser = (strict_plan(platform, group) for group in ("core", "browser"))
    check(("test_installer" in core) == (platform == "win32"), "Windows installer assignment")
    check(not core.keys() & browser.keys(), "disjoint groups")
    check("test_legend_change" in browser and "test_uid_moves" in core, "legend and migration assigned")
    check(set(core) | set(browser) == set(strict_plan(platform, "all")), "complete assignment")

    check(not select_tests([Path(k + ".py") for k in browser], fast=True), "fast omits every browser suite")
    floors = minimums(platform)
    check(floors.keys() == core.keys() | browser.keys() and min(floors.values()) > 0, "one positive floor per suite")
    for wording in ("skipping", "omitted", "not run", "bypassed"):
        short = f"CASE browser\ntest_legend_change: {wording}\ntest_legend_change: 1 checks passed\n"
        check(audit(("browser",), short, 0, minimum=floors["test_legend_change"]), "early exit below floor")
sample = make_tmp_dir("register-") / "minimums.txt"
sample.write_text("test_new 4 5 6 browser ready\ntest_plain 3 3 3\n", encoding="ascii")
with mock.patch("run_all.MINIMUMS", sample):
    check(strict_plan("linux", "browser") == {"test_new": ("ready",)}, "one browser row registers suite and cases")
    check(strict_plan("win32", "core") == {"test_plain": ()}, "new suites default to core")
    check(minimums("darwin")["test_new"] == 5, "same row supplies the OS minimum")

listener = mock.Mock(request_queue_size=5)
browser_server(listener, object())
check(listener.call_args.args[0][0] == "127.0.0.1", "browser fixtures bind only IPv4 loopback")

cache = make_tmp_dir("v5-only-")
(cache / "cache").mkdir()
(cache / "cache/catalog-v5.json").write_text("{}", encoding="ascii")
with mock.patch.object(_catalogs, "REAL_LOCAL", cache), mock.patch.dict(_catalogs.os.environ, LT_STRICT_CHILD=""):
    check(_catalogs.catalog("v4").is_file() and _catalogs.catalog("v5").parent != cache / "cache", "paired public fallback")

workflows = ROOT / ".github" / "workflows"
ci = (workflows / "ci.yml").read_text(encoding="utf8")
check("contents: read" in ci and "secrets." not in ci and ": write" not in ci, "CI requires no secrets or write permissions")
check(all("--strict " + group in ci for group in ("core", "browser")), "both strict groups run in CI")
triage = (workflows / "triage.yml").read_text(encoding="utf8")
check(re.findall(r"uses: (.+)", triage) == ["actions/github-script@v7"] * 2 and "run:" not in triage,
      "triage runs only github-script")
check(triage.count("types: [opened]") == 2 and "push:" not in triage, "triage only on newly opened items")
check("permissions: {}" in triage and "contents:" not in triage and triage.count(": write") == 2,
      "each event gets one write permission")
for event in ("issue", "pull_request"):
    check(all(f"github.event.{event}.number != {n}" in triage for n in (20, 22)), "excluded issues and pull requests")
for script in triage.split("script: |")[1:]:
    script = script.split("\n  pull-request:")[0]
    check("$" + "{{" not in script and "require(" not in script and "eval(" not in script, "no execution of input")
    check(script.index('const THANK_YOU = "";') < script.index("if (!THANK_YOU) return;") < script.index("issues.createComment"),
          "unapproved thank-you is disabled")
    check("<!-- lt-welcome-v1 -->" in script and "issues.listComments" in script, "welcome marker checked")
prepare = (ROOT / ".github/actions/prepare/action.yml").read_text(encoding="utf8")
check("actions/cache" not in prepare and "launcher.py install" in prepare, "fresh interpreter environment")
check("merge-base --is-ancestor" in ci and "cat-file -e" in ci and "core.quotePath=false" in ci, "robust push base and paths")
for workflow in (ci, triage):
    check(workflow.count("timeout-minutes:") == workflow.count("runs-on:"), "every job is bounded")
ci_paths = re.search(r'\[/(.+)/, "ci"\]', triage)
check(ci_paths and all(re.match(ci_paths[1], path) for path in (
    "scripts/check_changed_lines.py", "scripts/project_check.py", "scripts/check_sources.py",
    ".github/actions/prepare/action.yml", "scripts/tests/run_all.py", "scripts/tests/minimums.txt")),
    "CI changes get the ci label")
done("test_execution")
