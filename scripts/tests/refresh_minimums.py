"""Refresh selected minimums from successful clean-checkout runs on this OS.

Example: python scripts/tests/refresh_minimums.py test_units test_viewing
Review the diff before committing. A reduced count requires a public justification.
"""

import argparse
import os
import sys
import tempfile

from run_all import HERE, MINIMUMS, OPTIONAL, PLATFORMS, _run_one, audit, strict_plan


def main():
    plan = strict_plan(sys.platform, "all")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suites", nargs="+", choices=sorted(plan))
    args = parser.parse_args()
    counts = {}
    with tempfile.TemporaryDirectory() as local:
        os.environ["TERMINAL_LOCAL_DIR"] = local
        for name in args.suites:
            _, rc, count, out, _, _ = _run_one(HERE / (name + ".py"), strict=True)
            errors = audit(plan[name], out, rc, OPTIONAL.get(name))
            if errors:
                raise SystemExit(f"{name}: {errors}\n{out[-500:]}")
            # Count only the portable parts of these suites.
            if name == "test_backend_wrapper" and (HERE.parents[1] / "local/tools/render_check.py").is_file():
                count -= 1
            if name == "test_install_guard" and sys.platform == "win32" and OPTIONAL[name] not in out:
                count -= 5
            counts[name] = str(count)
    lines = MINIMUMS.read_text(encoding="ascii").splitlines()
    for i, line in enumerate(lines):
        fields = line.split()
        if fields[0] in counts:
            fields[1 + PLATFORMS.index(sys.platform)] = counts[fields[0]]
            lines[i] = " ".join(fields)
            print(lines[i])
    temp = MINIMUMS.with_suffix(".tmp")
    temp.write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")
    temp.replace(MINIMUMS)


if __name__ == "__main__":
    main()
