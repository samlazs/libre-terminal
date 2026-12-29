"""Run offline checks (the single entry point; also `launcher.py test`). Exit code 1 if any fails.

  .venv-v5\\Scripts\\python.exe scripts\\tests\\run_all.py [--fast] [-j N] [pattern ...]

Each test_*.py runs in its own isolated Python process with a temporary local/ folder; none needs the network or
the running backends. test_generator.py replays the last dashboard build from the backend catalogs recorded in
local/cache/ (skipped before the first start). test_frontend.py runs frontend_checks.js in headless Edge/Chrome.
"""

from __future__ import annotations

import argparse
from collections import Counter
import concurrent.futures
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from _browser import browser_version, find_browser

HERE = Path(__file__).resolve().parent
MINIMUMS = HERE / "minimums.txt"
PLATFORMS = ("win32", "darwin", "linux")


def minimums(platform):
    """The recorded floors also define the inventory. A dash means not assigned on that OS."""
    column = PLATFORMS.index(platform)
    result = {}
    seen = set()
    for line in MINIMUMS.read_text(encoding="ascii").splitlines():
        if line.startswith("#"):
            continue
        name, *counts = line.split()
        if name in seen or len(counts) != len(PLATFORMS) or not name.startswith("test_"):
            raise ValueError(f"duplicate or invalid suite row: {line}")
        seen.add(name)
        count = counts[column]
        if count != "-":
            result[name] = int(count)
            if result[name] < 1:
                raise ValueError(f"missing check minimum: {line}")
    return result


BROWSER = {
    "test_frontend": ("page", "migration"),
    "test_viewing": ("first-launch", "legacy"),
    "test_demo": ("static", "desktop", "mobile"),
    "test_chart_drawings": ("browser",),
    "test_legend_change": ("browser",),
}
BROWSER_TESTS = {name + ".py" for name in BROWSER}
# Optional replays need complete locally recorded metadata, beyond the minimal public layouts.
OPTIONAL = {
    "test_columns": "test_columns: catalog unit replay skipped (no recorded catalogs yet: start the terminal once)",
    "test_generator": "test_generator: build replay skipped (no recorded catalogs yet: start the terminal once)",
    "test_install_guard": "long paths are enabled on this machine: the refusal run is skipped (the guard lets the install go on)",
}


def strict_plan(platform, group):
    core = {name: () for name in minimums(platform) if name not in BROWSER}
    core["test_uid_moves"] = ("layout", "legacy")
    if set(core) | BROWSER.keys() != minimums(platform).keys():
        raise ValueError(f"missing required suite minimum on {platform}")
    return {"core": core, "browser": BROWSER, "all": core | BROWSER}[group]


def audit(expected, out, rc, optional=None, *, minimum=1):
    """Exactly one successful suite summary and one completion per required subcase."""
    errors = []
    if rc or out == "TIMEOUT":
        errors.append("TIMEOUT" if out == "TIMEOUT" else f"exit {rc}")
    counts = re.findall(r"^.+: (\d+) checks passed$", out, re.M)
    if len(counts) != 1 or not int(counts[0]):
        errors.append("missing, duplicate or zero suite result")
    elif int(counts[0]) < minimum:
        errors.append(f"only {counts[0]} checks, minimum {minimum}")
    cases = Counter(re.findall(r"^CASE (.*)$", out, re.M))
    for case in sorted(set(expected) | cases.keys()):
        if case not in expected:
            errors.append("unknown " + case)
        elif cases[case] != 1:
            errors.append(("duplicate " if cases[case] else "missing ") + case)
    errors.extend(line.strip() for line in out.splitlines()
                  if re.search(r"\bskip(?:ped)?\b", line, re.I) and line.strip() != optional)
    return errors


def select_tests(all_tests: list[Path], patterns: list[str] | None = None, fast: bool = False) -> list[Path]:
    """Filter test_*.py paths by substring patterns (case-insensitive) and optional --fast (skipping BROWSER_TESTS)."""
    selected = list(all_tests)
    if fast:
        selected = [p for p in selected if p.name not in BROWSER_TESTS]
    if patterns:
        needles = [str(x).lower() for x in patterns if str(x).strip()]
        if needles:
            selected = [p for p in selected if any(n in p.stem.lower() for n in needles)]
    return selected


LIVE_TIMEOUT = 1800                  # seconds for a test that drives a live isolated instance (--live)


def _run_one(test: Path, live: bool = False, strict=False) -> tuple[Path, int, int, str, list[str], float]:
    t = time.time()
    env = dict(os.environ, TERMINAL_LIVE_TESTS="1") if live else {k: v for k, v in os.environ.items() if k != "TERMINAL_LIVE_TESTS"}
    if strict:
        env["LT_STRICT_CHILD"] = "1"
    try:
        r = subprocess.run([sys.executable, str(test)], cwd=HERE.parents[1], capture_output=True, text=True,
                           timeout=LIVE_TIMEOUT if live else (510 if test.name == "test_demo.py" else
                                                              630 if test.name == "test_viewing.py" else 330 if test.stem in BROWSER else 120), env=env)
    except subprocess.TimeoutExpired:
        return test, 1, 0, "TIMEOUT", [], time.time() - t
    out = (r.stdout or "") + (r.stderr or "")
    m = re.search(r": (\d+) checks passed", out)
    n = int(m.group(1)) if m else 0
    skipped = [ln for ln in out.splitlines() if "skipped" in ln.lower()]
    return test, r.returncode, n, out, skipped, time.time() - t


def main(argv=None):
    all_tests = sorted(HERE.glob("test_*.py"))
    ap = argparse.ArgumentParser(description="Run offline checks in isolated subprocesses.")
    ap.add_argument("patterns", nargs="*", help="optional substring filters on test filenames (e.g. numbers sources)")
    ap.add_argument("-j", "--jobs", type=int, default=min(6, os.cpu_count() or 4), help="parallel worker processes")
    ap.add_argument("--fast", action="store_true", help="skip all headless browser suites")
    ap.add_argument("--fail-fast", action="store_true", help="stop queuing new tests after the first failure")
    ap.add_argument("--live", action="store_true", help="also run the live suites (isolated instance on spare ports; minutes)")
    ap.add_argument("--strict", choices=("core", "browser", "all"), default=os.getenv("LT_STRICT_TESTS"),
                    help="require the full named group (set LT_STRICT_TESTS=all for the final gate)")
    a = ap.parse_args(argv)
    plan = {}
    floors = {}
    if a.strict:
        if a.patterns or a.fast or a.live or a.fail_fast or not __debug__:
            ap.error("strict groups require assertions and cannot be filtered, live or fail-fast")
        plan = strict_plan(sys.platform, a.strict)
        floors = minimums(sys.platform)
        inventory = {p.stem for p in all_tests} - {"test_lifecycle"}
        declared = strict_plan("win32", "all")  # superset of all platforms
        if inventory != declared.keys():
            print("FAILED missing suites", sorted(declared.keys() - inventory), "unknown suites", sorted(inventory - declared.keys()))
            return 1
        all_tests = [p for p in all_tests if p.stem in plan]
        print(f"Strict {a.strict} on {sys.platform}: {len(plan)} required suites")
        if a.strict != "core":
            browser = find_browser()
            version = browser_version(browser) if browser else None
            if not version:
                for suite, cases in BROWSER.items():
                    print(f"FAILED {suite}: skipped {', '.join(cases)} (missing browser or version)")
                return 1
            print("Browser:", version)
            os.environ["TERMINAL_TEST_BROWSER"] = browser

    tests = select_tests(all_tests, a.patterns, fast=a.fast)
    if not tests:
        avail = ", ".join(p.stem for p in all_tests)
        print(f"No test files matched {a.patterns!r}. Available: {avail}")
        return 2
    if a.fast and any(p.name in BROWSER_TESTS for p in all_tests):
        print("  (--fast: skipping the headless browser checks: " + ", ".join(sorted(BROWSER_TESTS)) + ")")

    t0 = time.time()
    results = {}
    failed = []
    jobs = max(1, min(a.jobs, len(tests)))
    if jobs == 1:
        for test in tests:
            res = _run_one(test, a.live, a.strict)
            results[test] = res
            if res[1] and a.fail_fast:
                break
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as ex:
            futs = {ex.submit(_run_one, test, a.live, a.strict): test for test in tests}
            for fut in concurrent.futures.as_completed(futs):
                res = fut.result()
                results[res[0]] = res
                if res[1] and a.fail_fast:
                    for pending in futs:
                        pending.cancel()
                    break

    total = skips = 0
    for test in tests:
        if test not in results:
            continue
        _, rc, n, out, skipped, dt_s = results[test]
        total += n
        if plan:
            problems = audit(plan[test.stem], out, rc, OPTIONAL.get(test.stem), minimum=floors[test.stem])
            skips += len(skipped)
            for line in skipped:
                print("  skipped:", line.strip())
            if problems:
                print(f"  {test.stem} failed: " + ", ".join(problems))
                rc = 1
            elif plan[test.stem]:
                print(f"  {test.stem} executed: " + ", ".join(plan[test.stem]))
        if rc:
            failed.append(test.name)
            print(f"  {test.stem:<24} FAILED  {dt_s:4.1f} s")
            tail = "TIMEOUT" if out == "TIMEOUT" else "\n    ".join(out.strip().splitlines()[-6:])
            print("    " + tail)
        else:
            note = f"  ({skipped[0].split(': ', 1)[-1]})" if skipped else ""
            print(f"  {test.stem:<24} {n:>5} checks  {dt_s:4.1f} s{note}")
    if plan:
        print(f"Suites executed {len(results)}/{len(plan)}, skipped subcases {skips}, failed suites {len(failed)}")
    print(("ALL PASSED" if not failed else "FAILED: " + ", ".join(failed)) + f"  ({total} checks, {time.time() - t0:.1f} s)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
