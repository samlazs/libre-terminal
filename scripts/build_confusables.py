"""Writes terminal/chat/confusables.txt from Unicode's own data: letters, digits and signs that look like letters or digits, letters
that look like a sign, and characters that show nothing. Libre Chat uses it to notice that two names read the same (terminal/chat/people.py).

  python scripts/build_confusables.py             fetches the files of VERSION from unicode.org
  python scripts/build_confusables.py FOLDER      reads confusables.txt, DerivedCoreProperties.txt and license.txt there

Each source character is followed to a plain a-z or 0-9 where Unicode's data leads to one (through accents, small capitals,
strokes, hooks and dotless letters); otherwise it keeps Unicode's own prototype, so that two look-alikes still meet. What
normalisation (NFKD) does by itself is left out. Run it again only for a new Unicode version; the result is committed.
"""

import re
import sys
import unicodedata
import urllib.request
from collections import defaultdict
from pathlib import Path

VERSION = "15.1.0"
BASE = "https://www.unicode.org/"
SOURCES = {"confusables.txt": f"Public/security/{VERSION}/confusables.txt",
           "DerivedCoreProperties.txt": f"Public/{VERSION}/ucd/DerivedCoreProperties.txt", "license.txt": "license.txt"}
OUT = Path(__file__).resolve().parent.parent / "terminal" / "chat" / "confusables.txt"
MAX_BYTES = 60_000
BLANKS = (0x2800, 0x13441, 0x13442, 0x1D159)        # drawn as an empty space, but not among the default ignorables
_PLAIN = re.compile(r"LATIN (?:SMALL LETTER|CAPITAL LETTER|LETTER SMALL CAPITAL)(?: DOTLESS| SCRIPT)? ([A-Z])(?: WITH .+)?")
_ALPHA = {"ɑ": "a", "ʟ": "l"}
# Signs that draw a letter and are not in Unicode's list as one: bars, crosses, circles, wedges, daggers and money
_SIGNS = {chr(c): to for to, points in {
    "l": (*range(0x2758, 0x275B), *range(0x2502, 0x2504), 0x2506, 0x2507, 0x250A, 0x250B, 0x254E, 0x254F, 0x2575, 0x2577, 0x2579, 0x257B, 0x257D, 0x257F,
          0x258E, 0x258F, 0x2595, 0x23D0, 0x23AA, 0x23AE, 0x239C, 0x239F, 0x23A2, 0x23A5, 0x23B8, 0x23B9, 0x2AFE, 0xFE31, 0xFE33, 0xA3,
          0xA1, 0x964, 0x965, 0x2016, 0x5C0),
    "x": (*range(0x2715, 0x2719), 0x2613, 0x274C, 0x2A09, 0x292B, 0x292C, 0x1F5D9, 0x1F5F4, *range(0x1F7A8, 0x1F7AF)),
    "o": (0x25CB, 0x25CC, 0x25CE, 0x25CF, 0x25C9, 0x25E6, 0x25EF, 0x2218, 0x2299, 0x229A, 0x26AA, 0x26AB, 0x26AC, 0x2B24, 0x2B55, 0x2B58, 0x3002, 0xFF61, *range(0x1F785, 0x1F78A)),
    "v": (0x2304, 0x2335, 0x2713, 0x2714), "t": (0x2020, 0x2021, 0x271D, 0x271E, 0x20AE), "e": (0x20AC, 0x2208, 0x220A), "c": (0x20B5, 0x2282, 0x2768, 0x276A, 0x276C, 0x2770), "n": (0x20A6, 0x2229, 0x22C2),
    "b": (0x20BF,), "w": (0x20A9,), "p": (0x20B1,), "a": (0x20B3,), "k": (0x20AD,), "h": (0x20B4,), "s": (0xA7, 0x222B)}.items() for c in points}


def load(folder: str | None) -> dict[str, str]:
    if folder:
        return {name: (Path(folder) / name).read_text(encoding="utf-8-sig") for name in SOURCES}
    out = {}
    for name, path in SOURCES.items():
        with urllib.request.urlopen(BASE + path, timeout=60) as r:  # noqa: S310 - a fixed https address
            out[name] = r.read().decode("utf-8-sig")
    return out


def rows(text: str):
    for line in text.splitlines():
        parts = [p.strip() for p in line.split("#")[0].split(";")]
        if len(parts) >= 2:
            yield parts


def bare(text: str) -> str:
    """Compatibility forms and accents undone."""
    return "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.category(ch).startswith("M"))


def plain(text: str, proto: dict[str, str], depth: int = 0) -> str:
    """Each character followed to a-z and 0-9, as far as the data goes."""
    out = []
    for ch in text:
        name = _PLAIN.fullmatch(unicodedata.name(ch, ""))
        if ch.isascii():
            out.append(ch.lower())
        elif ch in _ALPHA or name:
            out.append(_ALPHA.get(ch) or name.group(1).lower())
        elif ch in proto and depth < 4:
            out.append(plain(proto[ch], proto, depth + 1))
        elif bare(ch) != ch:
            out.append(plain(bare(ch), proto, depth))
        else:
            out.append(ch)
    return "".join(out)


def looks(data: str) -> dict[str, list[int]]:
    proto = {}
    for source, target, *_ in rows(data):
        if " " not in source:
            proto[chr(int(source, 16))] = "".join(chr(int(c, 16)) for c in target.split())
    out = defaultdict(list)
    letters = set(proto) | set(_SIGNS) | {chr(c) for c in range(0x80, 0x3000) if _PLAIN.fullmatch(unicodedata.name(chr(c), ""))}
    for ch in sorted(letters):
        if ch.isascii() or unicodedata.category(ch)[0] not in "LNSP":
            continue
        drawn = _SIGNS.get(ch) or plain(ch, proto)
        to = "".join(c for c in drawn if c.isalnum())
        if unicodedata.category(ch)[0] in "SP":         # a sign counts only where it draws a plain letter or digit
            to = drawn if to == drawn and to.isascii() else ""
        elif not to and drawn.isascii():                # a letter that draws a sign, like the apostrophe U+02BC
            to = drawn
        if to and to != ch and (bare(ch) == ch or plain(bare(ch), proto) != to):    # else NFKD gets there by itself
            out[to].append(ord(ch))
    return out


def nothing_shown(data: str) -> set[int]:
    out = set(BLANKS)
    for source, prop, *_ in rows(data):
        if prop == "Default_Ignorable_Code_Point":
            a, _, b = source.partition("..")
            out.update(range(int(a, 16), int(b or a, 16) + 1))
    return out


def ranges(points) -> str:
    out = []
    for p in sorted(points):
        if out and out[-1][1] == p - 1:
            out[-1][1] = p
        else:
            out.append([p, p])
    return " ".join(f"{a:X}" if a == b else f"{a:X}-{b:X}" for a, b in out)


def main() -> int:
    data = load(sys.argv[1] if len(sys.argv) > 1 else None)
    head = [f"Cut from Unicode {VERSION} (confusables.txt of UTS #39, DerivedCoreProperties.txt) by scripts/build_confusables.py: changed,",
            "what draws a letter or digit, and letters that draw a sign. Each line: what it looks like, then the characters (hexadecimal, ranges);",
            "\"-\": shows nothing.", "",
            *data["license.txt"].replace("\u00a9", "(c)").replace("\u00ae", "(R)").strip().splitlines()]
    lines = [("# " + h).rstrip() for h in head] + ["- " + ranges(nothing_shown(data["DerivedCoreProperties.txt"]))]
    for to, points in sorted(looks(data["confusables.txt"]).items()):
        lines.append((to if to.isascii() and to.isalnum() else "+".join(f"{ord(c):X}" for c in to).join("<>")) + " " + ranges(points))
    text = "\n".join(lines) + "\n"
    if not text.isascii() or len(text) > MAX_BYTES:
        print(f"not written: {len(text)} bytes, ASCII {text.isascii()}")
        return 1
    OUT.write_text(text, encoding="ascii", newline="\n")
    print(f"{OUT.name}: {len(text)} bytes, {len(lines) - len(head)} lines")
    return 0


if __name__ == "__main__":
    sys.exit(main())
