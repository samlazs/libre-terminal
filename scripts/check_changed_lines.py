"""Inspect added code in a git diff. Use --base REF [--head REF] before integrating.

Review an intentional exception with a trailing '# lt-allow: concrete reason'
(or // for JS). Justifications are printed, never inherited by another line.
"""

import argparse
import re
import subprocess
import sys
from pathlib import PurePosixPath

CODE = {".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".sh", ".ps1", ".yml", ".yaml"}
ALLOW = re.compile(r"(?:#|//|<!--)\s*lt-allow:\s*(.*?)(?:-->)?\s*$")
LIMIT = re.compile(r"^\s*(?:assert\s+|(?:check|ok|expect)\s*\()(.+?)\s*(>=?|<=?|==)\s*(\d+(?:\.\d+)?)\b")
BLANK = re.compile(r"""(?i)(?:(?<!\.)\b(?:value|price|amount|rate|result|displayValue)["']?\s*[:=]|\.(?:price|amount|displayValue)\s*=)\s*(?:null|None|NaN|undefined|["'](?:[\u2014\u2013?-])?["'])(?=\s*[,;}\)]|\s*$)""")
REASON = re.compile(r"""(?i)\b(?:reason|error|detail|unavailable|missing_reason|blankReason)\b["']?\s*[:=]\s*(?!null\b|None\b|["']["'])\S""")


def weakened(line, removed):
    match = LIMIT.match(line)
    if not match:
        return False
    expression, op, number = match.groups()
    for old in removed:
        before = LIMIT.match(old)
        if before and before[1].strip() == expression.strip():
            prev, limit, value = before[2], float(before[3]), float(number)
            if prev == "==" and op != "==":
                return True
            if op[0] == prev[0] and (value == limit and len(op) > len(prev)
                                     or op[0] == ">" and value < limit or op[0] == "<" and value > limit):
                return True
    return False


def problem(path, line, previous, removed):
    test = "tests" in path.parts or path.name.startswith("test_") or path.stem.endswith(("_checks", ".test", ".spec"))
    if test:
        if re.search(r"^\s*(?:@?(?:pytest\.mark\.|pytest\.|unittest\.)?(?:skip(?:If|Unless|if)?|xfail)\b|(?:it|test|describe)\.skip\b|(?:self\.)?skipTest\(|(?:sys\.)?exit\(0\)|if\s+(?:False|0):|raise (?:unittest\.)?SkipTest\b)", line):
            return "skipped test"
        if re.search(r"^\s*(?:assert\s+|(?:check|ok|assert)\s*\()\s*(?:True|true|1)\s*(?:$|,|#|\))|(?:\bor True|\|\| true)\s*[,)]|^\s*(?:#|//)\s*(?:assert |check\(|ok\()", line) or weakened(line, removed):
            if not (previous.strip().startswith("except ") and line.strip().startswith("check(True,")):
                return "weakened test"
    if re.search(r"(?:#|//|/\*|<!--)\s*(?:TODO|FIXME|STUB)\b|^\s*raise NotImplementedError\b", line, re.I):
        return "unfinished implementation"
    if re.search(r"\b(?:function\s+\w+\([^)]*\)|=>)\s*\{\s*\}", line) and not test:
        return "stub"
    if re.search(r"\bcatch\s*(?:\([^)]*\))?\s*\{\s*(?:/\*.*?\*/\s*)?\}", line):
        return "empty catch"
    if re.match(r"^\s*except\b.*:\s*(?:pass|return(?: None)?|continue)\s*(?:#.*)?$", line) or (
        re.match(r"^\s*(?:pass|return(?: None)?|continue|\})\s*(?:#.*)?$", line)
        and re.search(r"^\s*except\b.*:\s*$|\bcatch\s*(?:\([^)]*\))?\s*\{\s*$", previous)
    ):
        return "swallowed exception"
    if re.match(r"^\s*(?:async )?def .+:\s*(?:pass|\.\.\.)\s*$", line) or (
        re.match(r"^\s*(?:pass|\.\.\.)\s*$", line) and re.match(r"^\s*(?:async )?def ", previous)
    ):
        return "stub"
    if re.search(r"""(?:\.disabled\s*=\s*true\b|<(?:button|input|select|textarea)\b[^>]*\sdisabled\b|\.setAttribute\(["']disabled["'])""", line, re.I):
        return "disabled control"
    if (not test and not re.search(r"\b(?:paramName|label|placeholder)\b|^\s*def\s", line)
            and BLANK.search(line) and not REASON.search(line)):
        return "blank without a reason"
    return None


def inspect(diff):
    failures = 0
    path = None
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            path = None
        elif path is None and line.startswith("+++ b/"):
            path = PurePosixPath(line[6:].rstrip("\t"))
        elif path and path.suffix in CODE:
            if line.startswith("@@ "):
                number = int(re.search(r"\+(\d+)", line)[1])
                previous, removed = "", []
            elif line.startswith("-"):
                removed.append(line[1:])
            elif line.startswith((" ", "+")):
                code = line[1:]
                if line.startswith("+"):
                    allow = ALLOW.search(code)
                    reason = allow[1].strip() if allow else ""
                    issue = problem(path, code[:allow.start()].rstrip() if allow else code, previous, removed)
                    if issue:
                        label = "allowed: " + reason if re.search(r"\w.{4,}", reason) else "FAIL"
                        print(f"{path}:{number}: {issue} ({label})")
                        failures += label == "FAIL"
                if code.strip() and not code.lstrip().startswith(("#", "//")):
                    previous = code
                number += 1
    return failures


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", required=True)
    ap.add_argument("--head", help="default: tracked working tree, including staged changes")
    args = ap.parse_args()
    refs = [args.base] + ([args.head] if args.head else [])
    commits = [subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options", ref + "^{commit}"],
                                       text=True).strip() for ref in refs]
    diff = subprocess.check_output(["git", "-c", "core.quotePath=false", "diff", "--no-ext-diff", "--no-textconv",
                                    "--no-color", "--unified=2", *commits, "--"], encoding="utf8", errors="replace")
    failures = inspect(diff)
    print(f"Changed lines: {failures} finding(s)")
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
