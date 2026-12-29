"""Regression tests for strict proof of execution."""
from _common import check, done
from run_all import audit, strict_plan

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
done("test_execution")
