"""What a page's styles do to its text: can a person read it? The part of CSS that terminal/ai/html_text.py needs.

The rules of <style> and the style attribute are put together as a browser does it (importance, then how exact the selector is, then the
order), with var() filled in from the elements around. The usual ways to hide text are known here. A value that cannot be worked out, such
as calc() or a picture as background, never hides: a filing that loses real text is worse than a trick that gets through, because all text
from outside is marked as data anyway. A sheet over one of the limits below is not read to its end, and `partly` says so.
Every step costs time in proportion to the length of the page. Standard library only.
"""

from __future__ import annotations

import functools
import re
from typing import NamedTuple

SMALLEST = 1.5              # px: nobody reads text below this
FAINTEST = 0.2              # opacity
CONTRAST = 1.25             # of the text to its ground, as WCAG counts it (1: the same colour, 21: black on white)
OFF = -200                  # px: text that begins this far left of or above the page is off it
FLOW = 2800                 # px: how far down the page an element in its usual order may stand, so that much further up it has to go
RULES_PER_KEY = 200         # rules kept for one tag, class or id, and rules that cannot be judged tried on one element
RULES_MAX = 200_000
VALUE_MAX = 200             # characters of one value
SCOPES_MAX, NAMES_MAX = 5000, 200       # different sets of variables on a page, and variables in one
UNKNOWN = "?"               # a colour that cannot be judged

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
_OFFSETS = frozenset("left top right bottom inset inset-inline inset-block inset-inline-start inset-inline-end inset-block-start inset-block-end".split())
_MARGINS = frozenset("margin margin-left margin-top margin-right margin-bottom margin-inline margin-block margin-inline-start margin-block-start text-indent".split())
_PADS = frozenset("padding padding-left padding-top padding-right padding-inline padding-block padding-inline-start padding-inline-end padding-block-start "
                  "border-left-width border-top-width".split())
_BOX = ("width", "height", "max-width", "max-height", "inline-size", "block-size", "max-inline-size", "max-block-size", "line-height")
_WORDS = frozenset("display visibility position overflow overflow-x overflow-y content-visibility contain float -webkit-text-security".split())    # never a function
_TURNS = ("transform", "-webkit-transform", "-ms-transform")
_COLOURS = ("color", "background-color", "-webkit-text-fill-color")
_SHORT = {"font": ("font-size",), "background": ("background-color", "background-image")}
_USED = _OFFSETS | _MARGINS | _PADS | _WORDS | frozenset(_BOX) | frozenset(_TURNS) | frozenset(_COLOURS) | frozenset(_SHORT) | frozenset(
    "opacity font-size background-image background-clip -webkit-background-clip clip clip-path -webkit-clip-path filter -webkit-filter zoom scale translate "
    "letter-spacing word-spacing".split())
_INITIAL = ("none", "initial", "unset", "inherit", "revert", "revert-layer")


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
_FUNCTIONS = re.compile(r"(?:calc|min|max|clamp|env)\(|(?:-webkit-|-moz-)?fit-content\(")
_VAR = re.compile(r"var\(\s*(--[^\s,()]+)\s*(?:,((?:[^()]|\([^()]*\))*))?\)")
_IMAGE = re.compile(r"[a-z-]*(?:gradient|url|image|image-set|cross-fade|element)\((?:[^()]|\([^()]*\))*\)")
_COLOUR = re.compile(r"\b(?:rgb|hsl)a?\([^()]*\)|#[0-9a-f]+|[a-z]+(?![a-z]*\()")
_SEMI = re.compile(r"(?<!\\);")
_JUNK = re.compile(r"""/\*.*?(?:\*/|\Z)|"(?:[^"\\\n]|\\.)*"?|'(?:[^'\\\n]|\\.)*'?""", re.S)
_ESCAPE = re.compile(r"\\(?:([0-9a-fA-F]{1,6})\s?|(.))", re.S)


def bare(css: str) -> str:
    """CSS without comments and with every string emptied."""
    return _JUNK.sub(lambda m: "" if m.group().startswith("/*") else '""', css) if "/*" in css or '"' in css or "'" in css else css


def _unescape(css: str) -> str:
    def char(m):
        n = int(m.group(1), 16) if m.group(1) else 0
        return m.group(2) or (chr(n) if 0 < n < 0x110000 else " ")
    return _ESCAPE.sub(char, css) if "\\" in css else css


def _word(name: str) -> str:
    """A class or id with every character that means something in a selector written as letters: a:b is one name, not a:b the selector."""
    return re.sub(r"[^\w-]", lambda m: f"ꞏ{ord(m.group()):x}ꞏ", name)


def _selector(text: str) -> str:
    """A selector whose escapes and foreign letters are such words too."""
    text = _ESCAPE.sub(lambda m: _word(_unescape(m.group())), text) if "\\" in text else text
    return text if text.isascii() else re.sub(r"[^\x00-\x7f]", lambda m: _word(m.group()), text)


def _valid(name: str, value: str) -> bool:
    """A browser ignores a declaration it does not understand: the one before it goes on to count."""
    if value in ("inherit", "initial", "unset", "revert", "revert-layer"):
        return True
    if name in _WORDS:
        return "(" not in value and (name != "display" or bool(_DISPLAY.fullmatch(value))) and (name != "visibility" or value in ("visible", "hidden", "collapse"))
    if name in ("color", "background-color", "-webkit-text-fill-color"):
        return value == "currentcolor" or colour(value) is not None
    if name in ("opacity", "zoom"):
        return _share(value) is not None or value == "normal" or bool(_FUNCTIONS.match(value))
    if name == "font-size":
        return value in _SIZES or value in _SHARES or _number(value) is not None or bool(_FUNCTIONS.match(value))
    if name in _OFFSETS or name in _MARGINS or name in _PADS or name in _BOX:
        return "(" in value or all(_number(w) or w in ("auto", "normal", "none", "thin", "medium", "thick", "fit-content", "max-content", "min-content") for w in value.split())
    return True


def _long(name: str, value: str) -> list:
    """[(name, value)] of the longhands that matter here: those the shorthands font and background set, or the property itself."""
    if name == "font":
        if "(" in value:
            return [("font-size", "calc(")]
        size = next((w for w in value.replace("/", " / ").split()[:24] if w in _SIZES or w in _SHARES and w != "inherit" or (n := _number(w)) and (n[1] or not n[0])), None)
        return [("font-size", size)] if size else []
    if name == "background":
        images = _IMAGE.findall(value)
        value = _IMAGE.sub(" ", value)
        m = re.search(r"[a-z-]*\([^()]*\)?", value)
        words = value.replace("/", " / ").split()[:24]
        return [("background-color", m.group() if m else next((w for w in words if colour(w)), "transparent")), ("background-image", ",".join(images) or "none")]
    return [(name, value)]


def declarations(text: str) -> dict:
    """{property: (value, is it !important)} of the declarations that can matter here: variables by their name, a value with var() as it stands.
    Under UNKNOWN: there was a value too long to read."""
    out: dict = {}
    if ":" not in text:
        return out
    for line in _SEMI.split(bare(text)):
        name, _colon, value = _unescape(line).lower().partition(":")
        name = name.strip()
        if name not in _USED and not name.startswith("--"):
            continue
        must = "!" in value and "important" in value
        value = " ".join(value.partition("!")[0].split())
        if len(value) > VALUE_MAX:
            out[UNKNOWN] = "", False
            pairs = [(n, UNKNOWN + "(" if n in _COLOURS or n == "background-image" else "calc(") for n in _SHORT.get(name, (name,))] if name not in _WORDS else []
        else:
            pairs = [(name, value)] if "var(" in value or name.startswith("--") else [(n, v) for n, v in _long(name, value) if _valid(n, v)]
        for n, v in pairs:
            if v and (must or not out.get(n, ("", False))[1]):
                out.pop(n, None)
                out[n] = v, must
    return out


def _fill(value: str, known: dict):
    """The value with its variables filled in, None when one of them is not known."""
    for _ in range(9):
        m = _VAR.search(value)
        if not m:
            return None if "var(" in value else value
        got = known.get(m.group(1))
        if got is None and (got := m.group(2)) is None:
            return None
        value = " ".join((value[:m.start()] + got + value[m.end():]).split())
        if len(value) > 2 * VALUE_MAX:
            return None
    return None


def settle(pairs, known: dict) -> dict:
    """{property: value} of declarations in the order in which they win. A value whose variable is not known counts as not set, and a colour as not known."""
    out: dict = {}
    for name, value in pairs:
        if name.startswith("--") or name == UNKNOWN:
            continue
        if "var(" not in value:
            out[name] = value
            continue
        value = _fill(value, known)
        got = dict(_long(name, value)) if value else {}
        for n in _SHORT.get(name, (name,)):
            v = got.get(n)
            if n in _COLOURS and not value or n == "background-image" and not value:
                out[n] = UNKNOWN + "("
            elif v and _valid(n, v):
                out[n] = v
            else:
                out.pop(n, None)
    return out


class Look(NamedTuple):
    """What an element's own properties do. None: nothing said, as around it."""
    gone: bool = False              # with all it holds, whatever that says of itself
    never: bool = False             # its element is not for reading at all (a script, a filing's machine-readable part)
    size: tuple | None = None       # (px, None) or (None, times the size around)
    unseen: bool | None = None
    ink: tuple | str | None = None
    ground: tuple | str | None = None
    alpha: float = 1.0
    scale: float = 1.0
    at: tuple = (0.0, 0.0, False)   # px it is moved right and down; from where it would stand anyway?
    placed: bool = False            # it stands where its style says, over whatever is there
    apart: bool = False             # it does not stand in the line of the words before it
    ends: bool = False              # nor in that of the words after it
    flows: bool = False             # its style puts it in the line, whatever tag it is
    small: bool = False             # a box no picture can be seen in
    scope: int = 0                  # the variables that hold in it


def _shrunk(props: dict) -> float:
    """How many times its size the text is drawn."""
    out = 1.0
    zoom = _share(props.get("zoom", ""))
    if zoom is not None:
        out *= abs(zoom)
    for value in [props.get(k, "") for k in _TURNS] + [f"scale({props.get('scale', '1')})"]:
        for name, args in re.findall(r"\b(scale(?:x|y|3d)?|matrix)\(([^()]{0,120})\)", value):
            nums = [_share(w) for w in args.replace(",", " ").split()]
            if not nums or None in nums:
                continue
            if name == "matrix":
                out *= abs(nums[0] * nums[3] - nums[1] * nums[2]) ** 0.5 if len(nums) == 6 else 1.0
            else:
                out *= min(1.0, *map(abs, nums[:2])) if len(nums) > 1 else abs(nums[0])
    return out


def _moved(props: dict) -> tuple:
    """(px to the right, px down, is that from its usual place) that position and transform move it."""
    x = y = 0.0
    usual = props.get("position", "static") not in ("absolute", "fixed")
    if props.get("position", "static") in ("absolute", "fixed", "relative", "sticky"):
        inset = (props.get("inset") or "").split()
        x = _px(props.get("left") or props.get("inset-inline-start") or (inset[-1 if len(inset) != 3 else 1] if inset else "")) or 0.0
        y = _px(props.get("top") or props.get("inset-block-start") or (inset[0] if inset else "")) or 0.0
    for value in [props.get(k, "") for k in _TURNS] + [f"translate({props.get('translate', '0')})"]:
        for name, args in re.findall(r"\b(translate[xy]?)\(([^()]{0,120})\)", value):
            by = [_px(w) or 0.0 for w in args.replace(",", " ").split()] or [0.0]
            x += by[0] if name != "translatey" else 0.0
            y += by[0] if name == "translatey" else by[1] if len(by) > 1 else 0.0
    return x, y, usual and (props.get("position", "static") in ("relative", "sticky") or y != 0.0)


def _outside(props: dict) -> bool:
    """Is it moved off the page by a way that needs no knowledge of what stands around it, or cut to a box of no size?"""
    placed = props.get("position", "static") not in ("static", *_INITIAL)
    for name, value in props.items():
        if name in _MARGINS or name in _PADS or placed and name in _OFFSETS:
            down = name.endswith(("top", "block-start"))                # down the page is on the page: it grows
            for w in value.split() if "(" not in value else ():
                n, px = _number(w), _px(w)
                low = OFF if name in _MARGINS else -3000                # what left and top do depends on the elements around: State.at
                if px is not None and not low < px < (1e6 if down else 3000) or n and n[1] == "%" and not -50 < n[0] < (100 if name == "text-indent" else 200):
                    return True
        elif name in ("letter-spacing", "word-spacing"):
            px = _px(value)
            if px is not None and not (-3 if name[0] == "l" else -30) < px < 3000:
                return True
    for name in ("translate", *_TURNS):
        value = props.get(name, "")
        if any(abs(float(v)) > 100 for v in re.findall(r"([+-]?\d{1,9}(?:\.\d{1,9})?)%", value)) and ("translate" in name or "translate" in value):
            return True
    if any(props.get(k, "visible").split()[0] in ("hidden", "clip", "scroll", "auto") for k in ("overflow", "overflow-x", "overflow-y")) \
            or not {"paint", "strict", "content"}.isdisjoint(props.get("contain", "").split()):
        return _tiny(props, 4)
    return False


def _tiny(props: dict, least: float) -> bool:
    """Is a side of its box shorter than `least` px?"""
    for name in _BOX:
        n = _number(props.get(name, ""))
        if n and (n[0] < 0.2 if name == "line-height" and not n[1] else n[0] < 2 if n[1] == "%" else n[1] in _UNITS and n[0] * _UNITS[n[1]] < least):
            return True
    return False


def _clipped(props: dict) -> bool:
    """clip and clip-path that leave nothing."""
    m = re.fullmatch(r"rect\(([^()]*)\)", props.get("clip", ""))
    if m and props.get("position") in ("absolute", "fixed"):
        top, right, bottom, left = ([_px(w) for w in m.group(1).replace(",", " ").split()] + [None] * 4)[:4]
        if None not in (top, bottom) and bottom - top < 4 or None not in (left, right) and right - left < 4:
            return True
    m = re.match(r"(inset|circle|ellipse|polygon)\(([^()]*)\)", props.get("clip-path") or props.get("-webkit-clip-path") or "")
    if not m:
        return False
    points = [p.strip() for p in m.group(2).split(",")]
    first = _number((points[0].split() or [""])[0])
    if m.group(1) == "polygon":
        return len(set(points)) < 3
    return bool(first) and (first[1] == "%" and first[0] >= 50 if m.group(1) == "inset" else first[0] <= 0)


def _ground(props: dict):
    """The colour behind the text, UNKNOWN behind a picture or a gradient of several colours."""
    image, ground = props.get("background-image", "none"), props.get("background-color")
    if image not in _INITIAL:
        seen = {c for w in _COLOUR.findall(image[image.find("(") + 1:]) if (c := colour(w))} if "gradient(" in image and "url(" not in image else set()
        return seen.pop() if len(seen) == 1 else UNKNOWN
    return colour(ground) if ground and ground not in _SHARES and ground not in ("initial", "currentcolor") else None


def _room(props: dict) -> tuple:
    """(is there room to the left of it, to the right)? A later letter of the same word may follow a side without room."""
    left = right = False
    for k in ("margin", "padding"):
        around, along = props.get(k, "").split(), props.get(k + "-inline", "").split()
        at_right = around[1:2] or around[:1]
        for words, side in ((around[3:4] or at_right, "left"), (at_right, "right"), (along[:1], "left"), (along[1:2] or along[:1], "right"),
                            ([props.get(k + "-left", "")], "left"), ([props.get(k + "-right", "")], "right"),
                            ([props.get(k + "-inline-start", "")], "left"), ([props.get(k + "-inline-end", "")], "right")):
            if any((px := _px(w)) and abs(px) > 1 for w in words):
                left, right = left or side == "left", right or side == "right"
    return left, right


def look(props: dict, scope: int = 0) -> Look:
    """The effect of {property: value}."""
    get = props.get
    alpha = _share(get("opacity", ""))
    alpha = 1.0 if alpha is None else min(1.0, max(0.0, alpha))
    for v, u in re.findall(r"opacity\((\d*\.?\d+)(%?)\)", get("filter", "") + get("-webkit-filter", "")):
        alpha *= min(1.0, float(v) / (100 if u else 1))
    value = get("font-size")
    n, size = _number(value) if value else None, None
    if n:
        size = (None, n[0] / {"em": 1, "%": 100}.get(n[1], 2)) if n[1] in ("em", "%", "ex", "ch") else (n[0] * _UNITS.get(n[1], 1.0), None)
    elif value and "(" not in value:
        size = (None, _SHARES[value]) if value in _SHARES else (_SIZES.get(value, 16.0), None)
    seen, ink, fill = get("visibility"), get("color"), get("-webkit-text-fill-color")
    ink = {"initial": BLACK}.get(ink) or (colour(ink) if ink and ink not in _SHARES and ink != "currentcolor" else None)
    ink = fill and fill not in _SHARES and colour(fill) or ink
    if "text" in (get("background-clip"), get("-webkit-background-clip")):      # the letters are cut out of the background
        ink = UNKNOWN
    left, right = _room(props)
    shown = get("display", "")
    alone = shown not in ("", "inline", "contents", *_INITIAL) or get("position") in ("absolute", "fixed") or get("float", "none") not in _INITIAL
    return Look(get("display") == "none" or get("content-visibility") == "hidden" or get("-webkit-text-security", "none") not in _INITIAL or _clipped(props) or _outside(props),
                False, size, None if not seen or seen in _INITIAL else seen in ("hidden", "collapse"), ink, _ground(props), alpha, _shrunk(props), _moved(props),
                get("position") in ("absolute", "fixed"),
                left or alone, right or alone, shown in ("inline", "contents") and not alone,
                _tiny({k: v for k, v in props.items() if k != "line-height"}, 1.5), scope)


class State(NamedTuple):
    """How text looks at one place of the page, handed down from the elements around it."""
    gone: bool = False
    never: bool = False
    px: float = 16.0
    unseen: bool = False
    ink: tuple | None = BLACK               # None: not known
    ground: tuple | None = WHITE[:3]        # None: not known
    alpha: float = 1.0
    scale: float = 1.0
    at: tuple = (0.0, 0.0)
    placed: bool = False
    scope: int = 0

    def inside(self, does: Look) -> "State":
        px = self.px if does.size is None else does.size[0] if does.size[1] is None else self.px * does.size[1]
        ground = self.ground
        if does.ground == UNKNOWN:
            ground = None
        elif does.ground and (does.ground[3] >= 1 or ground):
            a = does.ground[3]
            ground = tuple(round(a * n + (1 - a) * o) for n, o in zip(does.ground[:3], ground or WHITE))
        x, y, usual = does.at
        return State(self.gone or does.gone, self.never or does.never, px, self.unseen if does.unseen is None else does.unseen,
                     None if does.ink == UNKNOWN else does.ink or self.ink, ground, self.alpha * does.alpha, self.scale * does.scale,
                     (self.at[0] + x, (max(self.at[1], FLOW) if usual else self.at[1]) + y) if x or y or usual else self.at, self.placed or does.placed, does.scope)

    @property
    def in_place(self) -> bool:
        """Is there something to see here at all, be it a picture or words?"""
        return not (self.gone or self.never or self.unseen or self.alpha < FAINTEST or self.scale < 0.02 or min(self.at) <= OFF)

    @property
    def readable(self) -> bool:
        if not self.in_place or self.px * self.scale < SMALLEST:
            return False
        if not self.ink or not self.ground:
            return not self.ink or self.ink[3] >= 0.1
        return _contrast((*self.ink[:3], self.ink[3] * self.alpha), self.ground) >= CONTRAST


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
    return frozenset(["." + _word(w) for w in (attrs.get("class") or "").split()[:500]] + ["#" + _word(ident)] * bool(ident))


class Sheet:
    """The rules of the page's <style> elements that can hide text, or show it again."""

    def __init__(self):
        self.by: dict = {}          # the tag, class or id a rule needs (lower case) -> [Rule]
        self.count, self.inner = 0, False      # inner: is there a rule for all that stands in some element?
        self.partly = False                    # something in it is over a limit and was not read
        self.scopes: list = [{}]               # sets of variables {--name: value}, the first one of the whole page
        self._scope_at: dict = {}
        self._seen: dict = {}

    def add(self, css: str, sure: bool = True) -> None:
        """One <style>. sure: it holds for every screen."""
        css, at, stack = bare(css), 0, []                       # stack: (selectors or None, sure, skipped, [declarations])
        for m in re.finditer(r"\\.|[{}]|\Z", css, re.S):
            if m.group()[:1] == "\\":
                continue
            text, at = css[at:m.start()], m.end()
            if m.group() == "{":
                said, _semi, head = text.rpartition(";")
                if stack:
                    stack[-1][3].append(said)
                head, around = head.strip(), stack[-1] if stack else (None, sure, False, [])
                if head.startswith("@"):
                    head = _unescape(head)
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
        if props.pop(UNKNOWN, None):
            self.partly = True
        if not props:
            return
        head = _selector(head)
        for _ in range(20):
            if "(" not in head or (short := re.sub(r"\([^()]*\)", "", head)) == head:
                break
            head, sure = short, False
        for selector in head.split(","):
            selector = selector.strip().replace("&", "").replace(":root", "html")
            if not selector or _NOT_THE_TEXT.search(selector):
                continue
            if self.count >= RULES_MAX:
                self.partly = True
                return
            has = tuple(re.sub("ꞏ([0-9a-f]+)ꞏ", lambda m: chr(int(m.group(1), 16)), a).lower() for a in _ATTRIBUTE.findall(selector))
            parts = [p for p in _LAST.split(_ATTRIBUTE.sub("", selector)) if p] or ["*"]
            m = _SIMPLE.match(parts[-1])
            exact = sure and not has and len(parts) == 1 and m.end() == len(parts[-1])
            tag, marks = (m.group(1) or "*").partition(":")[0].lower(), frozenset(re.findall(r"[.#][\w-]+", m.group(2)))
            if has and len(parts) > 1:                          # the attribute may be asked of another element
                has = ()
            if tag == "html" and exact and not marks and len(self.scopes[0]) < NAMES_MAX:
                self.scopes[0].update({k: v for k, (v, _must) in props.items() if k.startswith("--")})
            if tag == "*" and not marks and not has and len(parts) > 1:         # div > *: all that stands in a div
                inner = _SIMPLE.match(parts[-2])
                self.inner = True
                tag, marks = "in " + (inner.group(1) or "*").lower(), frozenset(re.findall(r"[.#][\w-]+", inner.group(2)))
            self.count += 1
            rules = self.by.setdefault(min((x.lower() for x in marks), default=tag), [])
            if len(rules) >= RULES_PER_KEY:                     # not read any further; said when such a rule could hide something
                self.partly = self.partly or not State().inside(look(settle(((k, v) for k, (v, _must) in props.items()), {}))).readable
                continue
            rules.append(Rule(tag, marks, has, exact, (sum(x[0] == "#" for x in marks), len(marks) + len(has), tag != "*", self.count), props))

    def _scope(self, around: int, sets: dict) -> int:
        """The number of the variables that hold in an element that sets some."""
        known, own = self.scopes[around], {}
        if len(sets) > NAMES_MAX:
            self.partly, sets = True, {}
        for k, v in sets.items():
            own[k] = v if "var(" not in v else None
        for k, v in sets.items():
            if "var(" in v:
                own[k] = _fill(v, {**known, **own})
        key = around, tuple(own.items())
        at = self._scope_at.get(key)
        if at is None:
            now = {**known, **own}
            if len(self.scopes) >= SCOPES_MAX or len(now) > NAMES_MAX:
                self.partly, now = True, {}                     # none of them is known
                if (at := self._scope_at.get(None)) is not None:
                    return at
                key = None
            at = around if now == known else len(self.scopes)
            if at != around:
                self.scopes.append(now)
            self._scope_at[key] = at
        return at

    def looks(self, tag: str, attrs: dict, own: Look, around: tuple, scope: int = 0) -> tuple:
        """(what the element looks like, [what rules that cannot be judged may do to it]). own: what the tag and its old attributes say.
        around: the marks of the elements it stands in, for "div > *". scope: the variables that hold around it."""
        style, marks = attrs.get("style") or "", marks_of(attrs) if self.by else frozenset()
        key = tag, marks, style, own, tuple(attrs) if self.by else (), around, scope
        got = self._seen.get(key)
        if got is None:
            if len(self._seen) > 5000:
                self._seen.clear()
            got = self._seen[key] = self._judge(tag, marks, style, attrs, own, around, scope)
        return got

    def _judge(self, tag, marks, style, attrs, own, around, scope) -> tuple:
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
        here = declarations(style)
        self.partly = self.partly or bool(here.pop(UNKNOWN, None)) or len(unsure) > RULES_PER_KEY
        ranked = [((must, 0, rule.weight), k, v) for rule in said for k, (v, must) in rule.props.items()]
        ranked += [((must, 1, (0, 0, False, 0)), k, v) for k, (v, must) in here.items()]
        ranked = [(k, v) for _rank, k, v in sorted(ranked, key=lambda x: x[0])]
        sets = {k: v for k, v in ranked if k.startswith("--")}
        scope = self._scope(scope, sets) if sets else scope
        props = settle(ranked, self.scopes[scope])

        def over(base: dict) -> Look:
            does = look(base, scope)
            return does._replace(gone=own.gone and base.get("display", "none") == "none" or does.gone, never=own.never, size=does.size or own.size,
                                 ink=does.ink or own.ink, ground=does.ground or own.ground, small=own.small or does.small)
        return over(props), [over(settle([*props.items(), *((k, v) for k, (v, _must) in rule.props.items())], self.scopes[scope])) for rule in unsure[:RULES_PER_KEY]]
