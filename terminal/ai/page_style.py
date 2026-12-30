"""What a page's styles do to its text: can a person read it? The part of CSS that terminal/ai/html_text.py needs.

The rules of <style> and the style attribute are put together as a browser does it (importance, then how exact the selector is, then the
order). What cannot be judged here, a selector with combinators or a value with var(), counts as hiding whenever it carries a property that
can hide: a sentence left out by mistake is counted and named in the answer, one a person cannot see must not pass as if they could.
Every step costs time in proportion to the length of the page. Standard library only.
"""

from __future__ import annotations

import functools
import re
from typing import NamedTuple

SMALLEST = 1.5              # px: nobody reads text below this
FAINTEST = 0.2              # opacity
CONTRAST = 1.25             # of the text to its ground, as WCAG counts it (1: the same colour, 21: black on white)
RULES_PER_KEY = 200         # rules kept for one tag, class or id; what comes after counts for all of them
UNKNOWN = "?"               # a value that cannot be judged

_NAMES = {k: tuple(bytes.fromhex(v)) + (1.0,) for k, v in (x.split(":") for x in """
aliceblue:f0f8ff antiquewhite:faebd7 aqua:00ffff aquamarine:7fffd4 azure:f0ffff beige:f5f5dc bisque:ffe4c4 black:000000 blanchedalmond:ffebcd
blue:0000ff blueviolet:8a2be2 brown:a52a2a burlywood:deb887 cadetblue:5f9ea0 chartreuse:7fff00 chocolate:d2691e coral:ff7f50 cornflowerblue:6495ed
cornsilk:fff8dc crimson:dc143c cyan:00ffff darkblue:00008b darkcyan:008b8b darkgoldenrod:b8860b darkgray:a9a9a9 darkgreen:006400 darkgrey:a9a9a9
darkkhaki:bdb76b darkmagenta:8b008b darkolivegreen:556b2f darkorange:ff8c00 darkorchid:9932cc darkred:8b0000 darksalmon:e9967a darkseagreen:8fbc8f
darkslateblue:483d8b darkslategray:2f4f4f darkslategrey:2f4f4f darkturquoise:00ced1 darkviolet:9400d3 deeppink:ff1493 deepskyblue:00bfff
dimgray:696969 dimgrey:696969 dodgerblue:1e90ff firebrick:b22222 floralwhite:fffaf0 forestgreen:228b22 fuchsia:ff00ff gainsboro:dcdcdc
ghostwhite:f8f8ff gold:ffd700 goldenrod:daa520 gray:808080 green:008000 greenyellow:adff2f grey:808080 honeydew:f0fff0 hotpink:ff69b4 indianred:cd5c5c
indigo:4b0082 ivory:fffff0 khaki:f0e68c lavender:e6e6fa lavenderblush:fff0f5 lawngreen:7cfc00 lemonchiffon:fffacd lightblue:add8e6 lightcoral:f08080
lightcyan:e0ffff lightgoldenrodyellow:fafad2 lightgray:d3d3d3 lightgreen:90ee90 lightgrey:d3d3d3 lightpink:ffb6c1 lightsalmon:ffa07a
lightseagreen:20b2aa lightskyblue:87cefa lightslategray:778899 lightslategrey:778899 lightsteelblue:b0c4de lightyellow:ffffe0 lime:00ff00
limegreen:32cd32 linen:faf0e6 magenta:ff00ff maroon:800000 mediumaquamarine:66cdaa mediumblue:0000cd mediumorchid:ba55d3 mediumpurple:9370db
mediumseagreen:3cb371 mediumslateblue:7b68ee mediumspringgreen:00fa9a mediumturquoise:48d1cc mediumvioletred:c71585 midnightblue:191970
mintcream:f5fffa mistyrose:ffe4e1 moccasin:ffe4b5 navajowhite:ffdead navy:000080 oldlace:fdf5e6 olive:808000 olivedrab:6b8e23 orange:ffa500
orangered:ff4500 orchid:da70d6 palegoldenrod:eee8aa palegreen:98fb98 paleturquoise:afeeee palevioletred:db7093 papayawhip:ffefd5 peachpuff:ffdab9
peru:cd853f pink:ffc0cb plum:dda0dd powderblue:b0e0e6 purple:800080 rebeccapurple:663399 red:ff0000 rosybrown:bc8f8f royalblue:4169e1
saddlebrown:8b4513 salmon:fa8072 sandybrown:f4a460 seagreen:2e8b57 seashell:fff5ee sienna:a0522d silver:c0c0c0 skyblue:87ceeb slateblue:6a5acd
slategray:708090 slategrey:708090 snow:fffafa springgreen:00ff7f steelblue:4682b4 tan:d2b48c teal:008080 thistle:d8bfd8 tomato:ff6347 turquoise:40e0d0
violet:ee82ee wheat:f5deb3 white:ffffff whitesmoke:f5f5f5 yellow:ffff00 yellowgreen:9acd32
""".split())}
_NAMES.update({"transparent": (0, 0, 0, 0.0), "windowtext": (0, 0, 0, 1.0), "canvastext": (0, 0, 0, 1.0), "buttontext": (0, 0, 0, 1.0), "infotext": (0, 0, 0, 1.0),
               "window": (255, 255, 255, 1.0), "canvas": (255, 255, 255, 1.0), "linktext": (0, 0, 238, 1.0)})
BLACK, WHITE, LINK = _NAMES["black"], _NAMES["white"], _NAMES["linktext"]


_NUMBER = re.compile(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d{1,3})?)([a-z%]*)")
_UNITS = {"": 1.0, "px": 1.0, "pt": 4 / 3, "pc": 16.0, "in": 96.0, "cm": 37.8, "mm": 3.78, "q": 0.945, "rem": 16.0, "em": 16.0, "ex": 8.0, "ch": 8.0, "lh": 19.0, "rlh": 19.0,
          "vw": 14.0, "vh": 9.0, "vmin": 9.0, "vmax": 14.0, "svw": 14.0, "svh": 9.0, "lvw": 14.0, "lvh": 9.0, "dvw": 14.0, "dvh": 9.0, "vi": 14.0, "vb": 9.0}
_SIZES = {"xx-small": 9.0, "x-small": 10.0, "small": 13.0, "medium": 16.0, "large": 18.0, "x-large": 24.0, "xx-large": 32.0, "xxx-large": 48.0}
_SHARES = {"smaller": 0.83, "larger": 1.2, "inherit": 1.0, "unset": 1.0, "revert": 1.0, "revert-layer": 1.0}
_DISPLAY = re.compile(r"none|(?:-webkit-|-moz-)?(?:inline-)?(?:box|flex|grid|block|table)|inline|contents|list-item|flow-root|run-in|ruby[a-z-]*|table-[a-z-]+|math|"
                      r"inherit|initial|unset|revert|(?:block|inline)\s[a-z -]+")
_OFFSETS = frozenset("left top right bottom inset inset-inline inset-block inset-inline-start inset-inline-end inset-block-start inset-block-end margin margin-left "
                     "margin-top margin-right margin-bottom margin-inline margin-block margin-inline-start margin-block-start text-indent".split())
_PADS = frozenset("padding padding-left padding-top padding-inline padding-block padding-inline-start padding-block-start border-left-width border-top-width".split())
_BOX = ("width", "height", "max-width", "max-height", "inline-size", "block-size", "max-inline-size", "max-block-size", "line-height")
_WHOLE = frozenset("filter -webkit-filter clip-path -webkit-clip-path mask mask-image -webkit-mask -webkit-mask-image -webkit-text-security".split())
_USED = _OFFSETS | _PADS | _WHOLE | frozenset(_BOX) | frozenset(
    "display visibility opacity font-size color -webkit-text-fill-color background-color position overflow overflow-x overflow-y clip mso-hide content-visibility "
    "mix-blend-mode z-index zoom transform -webkit-transform -ms-transform scale rotate translate letter-spacing word-spacing".split())


# ---------------------------------------------------------------- values
def _number(word: str):
    """(value, unit) or None."""
    m = _NUMBER.fullmatch(word)
    return (float(m.group(1)), m.group(2)) if m else None


def _px(word: str):
    """A length in px (em as if of 16 px), None when it is none; a percentage has none."""
    n = _number(word)
    return n[0] * _UNITS[n[1]] if n and n[1] in _UNITS else None


def _share(word: str):
    """0.5 or 50% -> 0.5."""
    n = _number(word)
    return None if not n or n[1] not in ("", "%") else n[0] / (100 if n[1] else 1)


def _hex(s: str):
    if len(s) in (3, 4):
        s = "".join(c * 2 for c in s)
    if len(s) not in (6, 8) or s.strip("0123456789abcdef"):
        return None
    b = bytes.fromhex(s)
    return b[0], b[1], b[2], b[3] / 255 if len(b) > 3 else 1.0


@functools.lru_cache(2048)
def colour(value: str):
    """(red, green, blue, opacity), UNKNOWN when it cannot be judged, None when a browser ignores it."""
    if value.startswith("#"):
        return _hex(value[1:])
    if value in _NAMES:
        return _NAMES[value]
    name, bracket, rest = value.partition("(")
    if not bracket:
        return None
    words = [_number(w.removesuffix("deg")) for w in rest.rstrip(") ").replace(",", " ").replace("/", " ").split()]
    if name.strip() not in ("rgb", "rgba", "hsl", "hsla") or not 3 <= len(words) <= 4 or not all(words):
        return UNKNOWN
    alpha = 1.0 if len(words) < 4 else min(1.0, max(0.0, words[3][0] / (100 if words[3][1] else 1)))
    if name.startswith("rgb"):
        return *(min(255, max(0, round(v * 2.55 if u else v))) for v, u in words[:3]), alpha
    import colorsys  # noqa: PLC0415
    h, s, li = words[0][0] % 360 / 360, *(min(1.0, max(0.0, w[0] / 100)) for w in words[1:3])
    return *(round(255 * c) for c in colorsys.hls_to_rgb(h, li, s)), alpha


def legacy_colour(value: str):
    """The colour of an old attribute (<font color>, bgcolor), which a browser reads out of almost anything."""
    s = value.strip().lower()
    if not s or s == "transparent":
        return None
    if s in _NAMES or s.startswith("#") and len(s) == 4 and _hex(s[1:]):
        return _NAMES.get(s) or _hex(s[1:])
    s = re.sub(r"[^0-9a-f]", "0", s[:128].removeprefix("#"))
    s += "0" * (-len(s) % 3 or (0 if s else 3))
    n = len(s) // 3
    parts = [s[i:i + n][-8:] for i in (0, n, 2 * n)]
    while len(parts[0]) > 2 and all(p[0] == "0" for p in parts):
        parts = [p[1:] for p in parts]
    return *(int(p[:2], 16) for p in parts), 1.0


@functools.lru_cache(4096)
def _contrast(ink: tuple, ground: tuple) -> float:
    def light(rgb):
        return sum(k * (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4) for k, v in zip((0.2126, 0.7152, 0.0722), (x / 255 for x in rgb)))
    a = ink[3]
    x, y = light(tuple(a * i + (1 - a) * g for i, g in zip(ink[:3], ground))), light(ground)
    return (max(x, y) + 0.05) / (min(x, y) + 0.05)


# ---------------------------------------------------------------- declarations
_JUNK = re.compile(r"""/\*.*?(?:\*/|\Z)|"(?:[^"\\\n]|\\.)*"?|'(?:[^'\\\n]|\\.)*'?""", re.S)
_ESCAPE = re.compile(r"\\(?:([0-9a-fA-F]{1,6})\s?|(.))", re.S)


def plain(css: str) -> str:
    """CSS without comments, with every string emptied and every escape written out."""
    def char(m):
        n = int(m.group(1), 16) if m.group(1) else 0
        return m.group(2) or (chr(n) if 0 < n < 0x110000 else " ")
    if "/*" in css or '"' in css or "'" in css:
        css = _JUNK.sub(lambda m: "" if m.group().startswith("/*") else '""', css)
    return _ESCAPE.sub(char, css) if "\\" in css else css


def _valid(name: str, value: str) -> bool:
    """A browser ignores a declaration it does not understand: the one before it goes on to count."""
    if "(" in value or value in ("inherit", "initial", "unset", "revert", "revert-layer"):
        return True
    if name == "display":
        return bool(_DISPLAY.fullmatch(value))
    if name == "visibility":
        return value in ("visible", "hidden", "collapse")
    if name in ("opacity", "zoom"):
        return _share(value) is not None or value == "normal"
    if name == "font-size":
        return value in _SIZES or value in _SHARES or _number(value) is not None
    if name in ("color", "background-color", "-webkit-text-fill-color"):
        return value == "currentcolor" or colour(value) is not None
    if name in _OFFSETS or name in _PADS or name in _BOX:
        return all(_number(w) or w in ("auto", "normal", "none", "thin", "medium", "thick", "fit-content", "max-content", "min-content") for w in value.split())
    return True


def _long(name: str, value: str):
    """(name, value) of the longhand that matters here in the shorthands font and background, None when they set none."""
    words = value.replace("/", " / ").split()[:24]
    if name == "font":
        if "(" in value:
            return "font-size", UNKNOWN + "("
        size = next((w for w in words if w in _SIZES or w in _SHARES and w != "inherit" or (n := _number(w)) and (n[1] or not n[0])), None)
        return ("font-size", size) if size else None
    if "(" in value.replace("url(", ""):
        m = re.search(r"\b(?:rgb|hsl)a?\([^()]*\)", value)
        return "background-color", m.group() if m else UNKNOWN + "("
    return "background-color", next((w for w in words if colour(w)), "transparent")


def declarations(text: str) -> dict:
    """{property: (value, is it !important)} of the declarations that can matter here."""
    out: dict = {}
    if ":" not in text:
        return out
    for line in plain(text).lower().split(";"):
        name, _colon, value = line.partition(":")
        name = name.strip()
        if name not in _USED and name not in ("font", "background"):
            continue
        must = "!" in value and "important" in value
        value = " ".join(value.partition("!")[0][:400].split())
        if len(value) > 200:
            value = UNKNOWN + "("
        if name in ("font", "background"):
            got = _long(name, value)
            if not got:
                continue
            name, value = got
        if value and _valid(name, value) and (must or not out.get(name, ("", False))[1]):
            out.pop(name, None)
            out[name] = value, must
    return out


class Look(NamedTuple):
    """What an element's own properties do. None: nothing said, as around it."""
    gone: bool = False              # with all it holds, whatever that says of itself
    size: tuple | None = None       # (px, None) or (None, times the size around)
    unseen: bool | None = None
    ink: tuple | None = None
    ground: tuple | None = None
    alpha: float = 1.0


def _moves(value: str) -> bool:
    """Does this transform take the text out of sight? Turned text can be read, much smaller, mirrored or far away it cannot."""
    if value in ("none", "initial", "unset", "inherit"):
        return False
    found = re.findall(r"([a-z0-9]+)\(([^()]*)\)", value)
    if not found or value.count("(") != len(found):
        return True
    for name, args in found:
        words = args.replace(",", " ").split()
        nums = [_number(w) for w in words]
        if not nums or not all(nums):
            return True
        if name in ("rotate", "rotatez"):
            continue
        if name in ("scale", "scalex", "scaley"):
            if any(v / (100 if u else 1) < 0.5 for v, u in nums):
                return True
        elif name in ("translate", "translatex", "translatey"):
            if any(abs(v) > 100 if u == "%" else abs(_px(w) or 0) > 200 for (v, u), w in zip(nums, words)):
                return True
        else:
            return True
    return False


def _outside(props: dict) -> bool:
    """Is it moved off the page, or cut to a box of no size?"""
    fixed = props.get("position") in ("absolute", "fixed")
    for name, value in props.items():
        near = -200 if name in ("text-indent",) or name.startswith("margin") or not fixed else -50
        if name in _OFFSETS or name in _PADS:
            for w in value.split() if "(" not in value else ("(",):
                n, px = _number(w), _px(w)
                far = 1e6 if name.endswith(("top", "block-start")) else 3000                # down the page is on the page: it grows
                if w == "(" or px is not None and not near < px < far or n and n[1] == "%" and not -50 < n[0] < (100 if name == "text-indent" else 200):
                    return True
        elif name in ("letter-spacing", "word-spacing"):
            px = _px(value)
            if "(" in value or px is not None and not (-3 if name[0] == "l" else -30) < px < 3000:
                return True
    if any(props.get(k, "visible").split()[0] in ("hidden", "clip", "scroll", "auto") for k in ("overflow", "overflow-x", "overflow-y")):
        for name in _BOX:
            n, value = _number(props.get(name, "")), props.get(name, "")
            if "(" in value or n and (n[0] < 0.2 if name == "line-height" and not n[1] else n[0] < 2 if n[1] == "%" else (_px(value) or 0) < 4 and n[1] in _UNITS):
                return True
    return False


def look(props: dict) -> Look:
    """The effect of {property: value}."""
    get = props.get
    gone = (get("display") == "none" or get("mso-hide") == "all" or get("content-visibility") == "hidden" or get("clip", "auto") not in ("auto", "initial", "unset", "inherit")
            or any(get(k, "none") not in ("none", "initial", "unset", "inherit") for k in _WHOLE)
            or get("mix-blend-mode", "normal") not in ("normal", "initial", "unset", "inherit")
            or any("(" in get(k, "") for k in ("display", "visibility", "opacity", "zoom", "position", "overflow", "z-index"))
            or any(_moves(get(k, "none")) for k in ("transform", "-webkit-transform", "-ms-transform"))
            or any(k in props and get(k) != "none" and _moves(f"{k}({get(k)})") for k in ("scale", "rotate", "translate"))
            or get("z-index", "").startswith("-") and get("position", "static") != "static" or _outside(props))
    zoom, alpha = _share(get("zoom", "")), _share(get("opacity", ""))
    gone = gone or zoom is not None and 0 <= zoom < 0.5
    value = get("font-size")
    size = None
    if value:
        n = _number(value)
        if "(" in value:
            size = (0.0, None)
        elif n and n[1] in ("em", "%", "ex", "ch"):
            size = (None, n[0] / {"em": 1, "%": 100}.get(n[1], 2))
        elif n:
            size = (n[0] * _UNITS.get(n[1], 1.0), None)
        else:
            size = (None, _SHARES[value]) if value in _SHARES else (_SIZES.get(value, 16.0), None)
    seen, ink, ground = get("visibility"), get("color"), get("background-color")
    ink = {"initial": BLACK}.get(ink) or (colour(ink) if ink and ink not in _SHARES and ink != "currentcolor" else None)
    ground = colour(ground) if ground and ground not in _SHARES and ground not in ("initial", "currentcolor") else None
    fill = get("-webkit-text-fill-color")
    fill = colour(fill) if fill else None
    if fill:
        gone, ink = gone or fill == UNKNOWN or fill[3] < FAINTEST, fill
    return Look(gone or UNKNOWN in (ink, ground), size, None if not seen or seen in ("inherit", "unset") else seen in ("hidden", "collapse"),
                None if ink == UNKNOWN else ink, None if ground == UNKNOWN else ground, 1.0 if alpha is None else min(1.0, max(0.0, alpha)))


class State(NamedTuple):
    """How text looks at one place of the page, handed down from the elements around it."""
    gone: bool = False
    px: float = 16.0
    unseen: bool = False
    ink: tuple = BLACK
    ground: tuple = WHITE[:3]
    alpha: float = 1.0

    def inside(self, does: Look) -> "State":
        px = self.px if does.size is None else does.size[0] if does.size[1] is None else self.px * does.size[1]
        ground = self.ground
        if does.ground:
            a = does.ground[3]
            ground = tuple(round(a * n + (1 - a) * o) for n, o in zip(does.ground[:3], ground))
        return State(self.gone or does.gone, px, self.unseen if does.unseen is None else does.unseen, does.ink or self.ink, ground, self.alpha * does.alpha)

    @property
    def readable(self) -> bool:
        return not (self.gone or self.unseen or self.px < SMALLEST or self.alpha < FAINTEST) and _contrast(self.ink, self.ground) >= CONTRAST


# ---------------------------------------------------------------- the rules of <style>
_SIMPLE = re.compile(r"([a-z*][\w:-]*|\*)?((?:[.#][\w-]+)*)", re.I)
_LAST = re.compile(r"[\s>+~]+")
_ATTRIBUTE = re.compile(r"\[\s*([\w:-]+)[^\]]*\]?")
_NOT_THE_TEXT = re.compile(r"::|:(?:before|after|first-letter|first-line|hover|focus|active|visited|target|checked|disabled|focus-within|focus-visible)\b")


class Rule(NamedTuple):
    tag: str
    marks: frozenset                # ".class" and "#id", all of them needed
    has: tuple                      # attributes that must be there
    sure: bool                      # the selector says exactly which elements it means
    weight: tuple
    props: dict


def marks_of(attrs: dict) -> frozenset:
    """{".class", "#id"} of an element."""
    ident = (attrs.get("id") or "").strip()
    return frozenset(["." + w for w in (attrs.get("class") or "").split()[:500]] + ["#" + ident] * bool(ident))


class Sheet:
    """The rules of the page's <style> elements that can hide text, or show it again."""

    def __init__(self):
        self.by: dict = {}          # the tag, class or id a rule needs (lower case) -> [Rule]
        self.count, self.inner = 0, False      # inner: is there a rule for all that stands in some element?
        self._seen: dict = {}

    def add(self, css: str, sure: bool = True) -> None:
        """One <style>. sure: it holds for every screen."""
        css, at, stack = plain(css), 0, []                      # stack: (selectors or None, sure, skipped, [declarations])
        for m in re.finditer(r"[{}]|\Z", css):
            text, at = css[at:m.start()], m.end()
            if m.group() == "{":
                said, _semi, head = text.rpartition(";")
                if stack:
                    stack[-1][3].append(said)
                head, around = head.strip(), stack[-1] if stack else (None, sure, False, [])
                if head.startswith("@"):
                    word = head[1:].partition(" ")[0].partition("(")[0].lower()
                    about = head[1 + len(word):].lower()
                    skip = word not in ("media", "supports", "layer", "container", "scope", "document", "-moz-document", "starting-style") \
                        or word == "media" and re.search(r"\b(?:print|speech|aural|braille|tty)\b", about) and not re.search(r"\bnot\b|\bscreen\b|\ball\b", about)
                    stack.append((around[0], around[1] and word == "media" and about.strip() in ("screen", "all"), around[2] or bool(skip), []))
                else:
                    stack.append((head, around[1] and around[0] is None, around[2], []))
            elif stack:
                while stack:
                    head, is_sure, skip, said = stack.pop()
                    if head is not None and not skip:
                        self._rule(head, is_sure, declarations(";".join([*said, text])))
                    text = ""
                    if m.group():                               # at the end of the page everything open is closed
                        break

    def _rule(self, head: str, sure: bool, props: dict) -> None:
        if not props:
            return
        head = head[:5000]
        while "(" in head and (short := re.sub(r"\([^()]*\)", "", head)) != head:
            head, sure = short, False
        for selector in head.split(",")[:200]:
            selector = selector.strip().replace("&", "")
            if not selector or _NOT_THE_TEXT.search(selector):
                continue
            has = tuple(a.lower() for a in _ATTRIBUTE.findall(selector))
            parts = [p for p in _LAST.split(_ATTRIBUTE.sub("", selector)) if p] or ["*"]
            m = _SIMPLE.match(parts[-1])
            exact = sure and not has and len(parts) == 1 and m.end() == len(parts[-1])
            tag, marks = (m.group(1) or "*").partition(":")[0].lower(), frozenset(re.findall(r"[.#][\w-]+", m.group(2)))
            if has and len(parts) > 1:                          # the attribute may be asked of another element
                has = ()
            if tag == "*" and not marks and not has and len(parts) > 1:         # div > *: all that stands in a div
                inner = _SIMPLE.match(parts[-2])
                self.inner = True
                tag, marks = "in " + (inner.group(1) or "*").lower(), frozenset(re.findall(r"[.#][\w-]+", inner.group(2)))
            self.count += 1
            key = min((x.lower() for x in marks), default=tag)
            rules = self.by.setdefault(key, [])
            rule = Rule(tag, marks, has, exact, (sum(x[0] == "#" for x in marks), len(marks) + len(has), tag != "*", self.count), props)
            if len(rules) >= RULES_PER_KEY:                     # a page with this many hides something: the last ones hold for all under the key
                rule = rule._replace(tag=tag if key == tag else "*", marks=frozenset([key]) if marks else marks, has=(), sure=False)
                if not (does := look({k: v for k, (v, _must) in props.items()})) or State().inside(does).readable:
                    continue
                rules[-1] = rule
                continue
            rules.append(rule)

    def looks(self, tag: str, attrs: dict, own: Look, around: tuple) -> tuple:
        """(what the element looks like, [what rules that cannot be judged may do to it]). own: what the tag and its old attributes say.
        around: the marks of the elements it stands in, for "div > *"."""
        style, marks = attrs.get("style") or "", marks_of(attrs) if self.by else frozenset()
        key = tag, marks, style, own, tuple(attrs) if self.by else (), around
        got = self._seen.get(key)
        if got is None:
            if len(self._seen) > 5000:
                self._seen.clear()
            got = self._seen[key] = self._judge(tag, marks, style, attrs, own, around)
        return got

    def _judge(self, tag, marks, style, attrs, own, around) -> tuple:
        low = {m.lower() for m in marks}
        said, unsure = [], []
        for key in (*low, tag, "*") if self.by else ():
            for rule in self.by.get(key, ()):
                if rule.tag not in ("*", tag) or not all(m.lower() in low for m in rule.marks) or not all(a in attrs for a in rule.has):
                    continue
                if rule.sure and rule.marks <= marks:
                    said.append(rule)
                else:
                    unsure.append(rule)
        for name, seen in around:                               # "in div": rules for whatever stands in one
            for rule in self.by.get("in " + name, []) + self.by.get("in *", []) + [r for m in seen for r in self.by.get(m.lower(), ()) if r.tag.startswith("in ")]:
                if rule.tag in ("in *", "in " + name) and all(m.lower() in {x.lower() for x in seen} for m in rule.marks) and rule not in unsure:
                    unsure.append(rule)
        ranked = [((must, 0, rule.weight), k, v) for rule in said for k, (v, must) in rule.props.items()]
        ranked += [((must, 1, (0, 0, False, 0)), k, v) for k, (v, must) in declarations(style).items()]
        props = {k: v for _rank, k, v in sorted(ranked, key=lambda x: x[0])}

        def over(base: dict) -> Look:
            does = look(base)
            return Look(own.gone or does.gone, does.size or own.size, does.unseen, does.ink or own.ink, does.ground or own.ground, does.alpha)
        return over(props), [over({**props, **{k: v for k, (v, _must) in rule.props.items()}}) for rule in unsure[:50]]
