"""What a name looks like, by Unicode's own data (confusables.txt, written by scripts/build_confusables.py).

A name is read in three ways: with each letter as it is drawn, all in small letters, and with its capitals as they are drawn and
the rest as small letters are read, because a letter may look like one thing as a capital and like another as a small one (Greek
capital NU is an N, the small one a v), and the old long s looks like an f and is an s. Two names read the same when one of these
readings is the same (alike). A reading undoes: characters that show nothing, compatibility forms, accents, other alphabets,
spaces, signs, and the usual swaps (1, l, I; 0, O; 5, S; rn, m; vv, w). Letters without a double elsewhere stay what they are,
vowel signs included, so different names of one alphabet stay different.

A sign may be meant as a letter or as a sign, each one for itself. One that draws a letter (the multiplication sign, an x) is that
letter or nothing. Any other one between two letters, with no space, is any letter, two (an m is read as r and n), or nothing;
but for what usually stands inside a name (dashes, dots, apostrophes and the like), which is nothing.
"""

import functools
import unicodedata
from pathlib import Path

from . import blocklist

DATA = Path(__file__).with_name("confusables.txt")
_SAME = str.maketrans({"1": "l", "i": "l", "|": "l", "!": "l", "0": "o", "5": "s", "$": "s"})
_ANY, _MAYBE = "\0", "\n"         # marks in a reading: neither is ever a part of a name
_IN_NAMES = frozenset("._,:;&@'\"\u2018\u2019\u201b\u02bc\u00b7\u30fb\u2027\u2022\u05f3\u05f4\u060c\u0640")
_LONGEST = 8                    # letters one character may stand for (some ligatures spell out a sentence)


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


@functools.lru_cache(maxsize=8192)
def _letters(ch: str) -> str:
    """What one character reads as; "" for what is not read."""
    letters = _tables()[1]
    text = unicodedata.normalize("NFKD", shown(ch).translate(letters))
    text = shown("".join(c for c in text if not _is_accent(c))).translate(letters).casefold().translate(letters).translate(_SAME)
    return "".join(c for c in text if c.isalnum() or unicodedata.category(c)[0] == "M").replace("m", "rn").replace("w", "vv")[:_LONGEST]


def _reading(name: str) -> str:
    """The letters of a name one after the other. _MAYBE after one: it may be left out; _ANY stands for any letter."""
    out, words = [], shown(name).split()
    for word in words:
        inside = [i for i, ch in enumerate(word) if ch.isalnum()]
        for i, ch in enumerate(word):
            read, sign = _letters(ch), unicodedata.category(ch)[0] in "SP"
            if sign and read:
                out += [c + _MAYBE for c in read]
            elif sign and ch not in _IN_NAMES and unicodedata.category(ch) != "Pd" and inside and inside[0] < i < inside[-1]:
                out += [_ANY + _MAYBE] * 2
            else:
                out.append(read)
    return "".join(out) or "".join(words)               # signs only: compared as they are


@functools.lru_cache(maxsize=8192)
def readings(name: str) -> tuple[str, ...]:
    """(as drawn, in small letters, capitals as drawn and the rest in small letters); empty texts for no name."""
    return tuple(_reading(w) for w in (name, name.casefold(), "".join(ch if ch.isupper() else ch.casefold() for ch in name)))


def _same(a: str, b: str) -> bool:
    """Two readings can be read as one text, and not as nothing."""
    if _MAYBE not in a + b:
        return a == b != ""
    one, two = ([(ch, text[i + 1:i + 2] == _MAYBE) for i, ch in enumerate(text) if ch != _MAYBE] for text in (a, b))
    if any(sum(not maybe for _, maybe in x) > len(y) for x, y in ((one, two), (two, one))):
        return False                                    # more letters than the other can have
    # row[j]: how the letters of `one` so far and the first j of `two` can be read as one text: 0 not, 1 only as nothing, 2 yes
    row = [1]
    for ch, maybe in two:
        row.append(row[-1] if maybe else 0)
    for ch, maybe in one:
        new = [row[0] if maybe else 0]
        for j, (other, other_maybe) in enumerate(two):
            meet = 2 if row[j] and (ch == other or _ANY in (ch, other)) else 0
            new.append(max(meet, row[j + 1] if maybe else 0, new[j] if other_maybe else 0))
        row = new
    return row[-1] == 2


def alike(a: str, b: str) -> bool:
    return any(_same(x, y) for x, y in zip(readings(a), readings(b), strict=True))
