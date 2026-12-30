"""Inspect added code in a git diff. Use --base REF [--head REF] before integrating.

Review an intentional exception with a trailing '# lt-allow: concrete reason'
(or // for JS). For a removed file, net loss of assertions or minimum change,
add a standalone comment in the diff: # lt-allow-loss: path/to/test.py: reason.
These exceptions print in the log and appear as notices in Actions.

A bounded tripwire, not a parser. It can miss multi-line assertion rewrites,
pytest.approx tolerance changes, docstring-only pass stubs, multi-line empty JS
functions, custom assertion helpers and replacements with equal check counts.
Protocol ellipses and intentional except/return fallbacks can require lt-allow.
"""

import argparse
import os
import re
import subprocess
import sys
from pathlib import PurePosixPath

CODE = {".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".sh", ".ps1", ".yml", ".yaml"}
ALLOW = re.compile(r"(?:#|//|<!--)\s*lt-allow:\s*(.*?)(?:-->)?\s*$")
LIMIT = re.compile(r"^\s*(?:assert\s+|(?:check|ok|expect)\s*\()(.+?)\s*(>=?|<=?|==|!=)\s*(\d+(?:\.\d+)?)\b")
BLANK = re.compile(r"""(?i)(?:(?<!\.)\b(?:value|price|amount|rate|result|displayValue)["']?\s*[:=]|\.(?:price|amount|displayValue)\s*=)\s*(?:null|None|NaN|undefined|["'](?:[\u2014\u2013?-])?["'])(?=\s*[,;}\)]|\s*$)""")
REASON = re.compile(r"""(?i)\b(?:reason|error|detail|unavailable|missing_reason|blankReason)\b["']?\s*[:=]\s*(?:"([^"]*)"|'([^']*)'|([\w.]+))""")
CHECK = re.compile(r"^\s*(?:assert\b|(?:check|ok|expect|self\.assert\w+)\s*\()")
LOSS = re.compile(r"^\+\s*(?:#|//)\s*lt-allow-loss:\s*([^:]+):\s*(.+)$", re.M)


def is_test(path):
    return "tests" in path.parts or path.name.startswith("test_") or path.stem.endswith(("_checks", ".test", ".spec"))


def reasoned(window):
    # Neighbouring rows are separate objects. Only look within the closest braces.
    before, line, after = window
    block = before.rsplit("{", 1)[-1] + "\n" + line + "\n" + after.split("}", 1)[0]
    for match in REASON.finditer(block):
        value = next(g for g in match.groups() if g is not None)
        if value.strip().lower() not in ("", "-", "n/a", "null", "none", "undefined"):
            return True
    return False


def logged_only(line, previous, following):
    if re.search(r"\bcatch\s*(?:\([^)]*\))?\s*\{\s*console\.(?:log|error|warn)\(.*?\);?\s*\}", line):
        return True
    if re.match(r"^\s*(?:logger|logging|log|console)\.(?:info|warn|warning|error|exception|debug|log)\(", line):
        if re.search(r"\bcatch\s*(?:\([^)]*\))?\s*\{\s*$", previous):
            return following.strip().startswith("}")
        if re.match(r"^\s*except\b.*:\s*$", previous):
            return (len(following) - len(following.lstrip()) < len(line) - len(line.lstrip())
                    or following.strip() in ("return None", "return", "pass", "continue"))
    return False


def weakened(line, removed):
    if CHECK.match(line) and "!=" in line and line.replace("!=", "==", 1) in removed:
        return True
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


def problem(path, line, previous, removed, before, after):
    test = is_test(path)
    if test:
        if re.search(r"^\s*(?:@?(?:pytest\.mark\.|pytest\.|unittest\.)?(?:skip(?:If|Unless|if)?|xfail)\b|(?:it|test|describe)\.skip\b|(?:self\.)?skipTest\(|(?:sys\.)?exit\(0\)|if\s+(?:False|0):|if\s*\(\s*false\s*\)|raise (?:unittest\.)?SkipTest\b)", line):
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
    following = next((x for x in after if x.strip() and not x.lstrip().startswith(("#", "//"))), "")
    if logged_only(line, previous, following):
        return "logged and ignored exception"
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
    local = re.match(r"^\s*(?:const|let|var)\s+\w+\s*=\s*(?:null|undefined|NaN|['\"]{2})\s*;?\s*$", line) or (
        path.suffix == ".py" and re.match(r"^\s*\w+\s*=\s*(?:None|['\"]{2})\s*$", line))
    if (not test and not local and BLANK.search(line)
            and not re.search(r"""\b(?:paramName|label|placeholder)\b|^\s*def\s|["']option["']""", line)
            and not reasoned(("\n".join(before), line, "\n".join(after)))):
        return "blank without a reason"
    return None


def report(path, number, issue, reason=""):
    allowed = bool(re.search(r"\w.{4,}", reason))
    label = "allowed: " + reason if allowed else "FAIL"
    message = f"{issue} ({label})"
    print(f"{path}:{number}: {message}")
    if allowed and os.getenv("GITHUB_ACTIONS") == "true":
        def escape(value):
            return str(value).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        filename = escape(path).replace(":", "%3A").replace(",", "%2C")
        print(f"::notice file={filename},line={number}::{escape(message)}")
    return int(not allowed)


def inventory(lines):
    return {fields[0]: fields[1:4] for line in lines if (fields := line.split()) and fields[0].startswith("test_")}


def losses(path, removed, added, deleted):
    if path.as_posix() == "scripts/tests/minimums.txt":
        old, new = inventory(removed), inventory(added)
        for name, counts in old.items():
            if name not in new:
                yield "removed suite " + name
            elif any(a != "-" and (b == "-" or int(b) < int(a)) for a, b in zip(counts, new[name])):
                yield "lowered minimum " + name
    elif is_test(path):
        if deleted:
            yield "deleted test file"
        else:
            delta = sum(bool(CHECK.match(s)) for s in removed) - sum(bool(CHECK.match(s)) for s in added)
            if delta > 0:
                yield f"net loss of {delta} checks"


def inspect(diff):
    failures = 0
    justifications = dict(LOSS.findall(diff))
    for patch in re.split(r"(?m)^diff --git ", diff)[1:]:
        header, *hunks = re.split(r"(?m)^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@[^\n]*\n", patch)
        deleted = "deleted file mode" in header
        filename = re.search(r"(?m)^--- a/(.*)$" if deleted else r"(?m)^\+\+\+ b/(.*)$", header)
        if not filename and deleted:  # Empty files have no ---/+++ headers.
            filename = re.match(r"a/(.+) b/\1\n", header)
        if not filename:
            continue
        path = PurePosixPath(filename[1].rstrip("\t"))
        if path.suffix not in CODE and path.name != "minimums.txt":
            continue
        removed, added = [], []
        for start, hunk in zip(hunks[::2], hunks[1::2]):
            lines = hunk.splitlines()
            old = [line[1:] for line in lines if line.startswith("-")]
            removed.extend(old)
            rows = [line for line in lines if line.startswith((" ", "+"))]
            code = [row[1:] for row in rows]
            previous = ""
            for i, row in enumerate(rows):
                line = code[i]
                if row.startswith("+"):
                    added.append(line)
                    allow = ALLOW.search(line)
                    issue = problem(path, line[:allow.start()].rstrip() if allow else line,
                                    previous, old, code[max(0, i - 3):i], code[i + 1:i + 4])
                    if issue:
                        failures += report(path, int(start) + i, issue, allow[1].strip() if allow else "")
                if line.strip() and not line.lstrip().startswith(("#", "//")):
                    previous = line
        for issue in losses(path, removed, added, deleted):
            failures += report(path, 1, issue, justifications.get(str(path), ""))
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
                                    "--no-color", "--no-renames", "--unified=3", *commits, "--"], encoding="utf8", errors="replace")
    failures = inspect(diff)
    print(f"Changed lines: {failures} finding(s)")
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
