"""What a name looks like, by Unicode's own data (confusables.txt, written by scripts/build_confusables.py).

A name is read in three ways: with each letter as it is drawn, all in small letters, and with its capitals as they are drawn and
the rest as small letters are read, because a letter may look like one thing as a capital and like another as a small one (Greek
capital NU is an N, the small one a v), and the old long s looks like an f and is an s. Each is done twice: a sign that draws a
letter (the multiplication sign, an x) is that letter, or only a sign. Two names read the same when one of these readings is the
same (alike). A reading undoes: characters that show nothing, compatibility forms, accents, other alphabets, spaces, signs, and
the usual swaps (1, l, I; 0, O; 5, S; rn, m; vv, w). Letters without a double elsewhere stay what they are, vowel signs
included, so different names of one alphabet stay different.
"""

import functools
import unicodedata
from pathlib import Path

from . import blocklist

DATA = Path(__file__).with_name("confusables.txt")
_SAME = str.maketrans({"1": "l", "i": "l", "|": "l", "!": "l", "0": "o", "5": "s", "$": "s"})


def _points(words: list[str]):
    for w in words:
        a, _, b = w.partition("-")
        yield from range(int(a, 16), int(b or a, 16) + 1)


@functools.lru_cache(maxsize=1)
def _tables() -> tuple[dict, dict]:
    """({character that shows nothing: None}, {letter: what it looks like})."""
    hidden, letters = {}, {}
    for line in DATA.read_text(encoding="ascii").splitlines():
        if not line or line.startswith("#"):
            continue
        to, *points = line.split()
        if to == "-":
            hidden = dict.fromkeys(_points(points))
        else:
            letters |= dict.fromkeys(_points(points), "".join(chr(int(c, 16)) for c in to[1:-1].split("+")) if to[0] == "<" else to)
    return hidden, letters | blocklist._LOOKALIKE_TABLE      # the hand-made list wins where the two differ (Greek epsilon: e)


def shown(text: str) -> str:
    """text without the characters that show nothing."""
    return text.translate(_tables()[0])


def _is_accent(ch: str) -> bool:
    return unicodedata.combining(ch) != 0 or unicodedata.category(ch) in ("Me", "Cf")


def _reading(name: str) -> str:
    letters = _tables()[1]
    text = unicodedata.normalize("NFKD", shown(name).translate(letters))
    text = shown("".join(ch for ch in text if not _is_accent(ch))).translate(letters).casefold().translate(letters).translate(_SAME)
    key = "".join(ch for ch in text if ch.isalnum() or unicodedata.category(ch)[0] == "M")
    return key.replace("rn", "m").replace("vv", "w") or "".join(text.split())       # signs only: compared as they are


def _without_signs(name: str) -> str:
    """name without the signs that would be read as letters."""
    return "".join(ch for ch in name if ch.isascii() or ord(ch) not in _tables()[1] or unicodedata.category(ch)[0] not in "SP")


@functools.lru_cache(maxsize=8192)
def readings(name: str) -> tuple[str, ...]:
    """(as drawn, in small letters, capitals as drawn and the rest in small letters), then the same without signs that draw
    letters; empty texts for no name."""
    ways = (name, name.casefold(), "".join(ch if ch.isupper() else ch.casefold() for ch in name))
    return tuple(_reading(w) for w in ways) + tuple(_reading(_without_signs(w)) for w in ways)


def alike(a: str, b: str) -> bool:
    one, two = readings(a), readings(b)
    return any(({one[i], one[i + 3]} & {two[i], two[i + 3]}) - {""} for i in range(3))
