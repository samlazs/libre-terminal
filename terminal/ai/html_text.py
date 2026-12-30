"""The text a reader of an HTML page sees: tags gone, and what the page hides gone with everything inside it.

A filing or a press release is text from outside. Words it hides from people (display:none, the machine-readable part of an
inline XBRL filing, a comment) must not reach a model as if they were in the document. Elements are followed the way a browser
follows them: a hidden element ends where its own end tag, or the end of what holds it, really closes it.

One pass from left to right, whatever the page looks like: an open quote, comment or script without an end runs to the end of
the page, as in a browser, so nothing is read twice. Standard library only.
"""

from __future__ import annotations

import html
import re

_VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
_RAW = frozenset("script style title textarea xmp iframe noembed noframes noscript".split())     # their content is text up to their own end tag
_DROP = frozenset("script style title noscript template svg ix:header ix:hidden iframe noembed noframes object dialog datalist canvas audio video".split())
_SCOPE = frozenset("table td th caption html template object marquee applet svg".split())   # an end tag inside closes nothing outside
_TABLE = frozenset("table thead tbody tfoot tr td th caption colgroup".split())
_BLOCK = frozenset("address article aside blockquote body center dd details dialog dir div dl dt fieldset figcaption figure footer form h1 h2 h3 "
                   "h4 h5 h6 header hgroup html li main menu nav ol p pre search section summary ul".split()) | _SCOPE | _TABLE
_AGAIN = frozenset("a b big code em font i nobr s small strike strong tt u".split())    # open again after a block that ended around them
_BREAK = frozenset("br p div tr li h1 h2 h3 h4 h5 h6 table".split())
_ENDS = {"li": ("li",), "dt": ("dt", "dd"), "dd": ("dt", "dd"), "td": ("td", "th"), "th": ("td", "th"), "tr": ("td", "th", "tr"),
         "option": ("option",), **{t: ("td", "th", "tr", "tbody", "thead", "tfoot") for t in ("tbody", "thead", "tfoot")}}  # a new one ends the last

_NAME = re.compile(r"</?([A-Za-z][^\s/>]*)")
_PLAIN = re.compile(r"\s*/?>")                                      # a tag without attributes
_ATTR = re.compile(r"[\s/]*(?:(>)|([^\s/>][^\s/>=]*)(\s*=\s*)?)")
_BARE = re.compile(r"[^\s>]*")
_COMMENT_END = re.compile(r"--!?>")
_SHORT = re.compile(r"</?[A-Za-z][^<>]{0,2000}>")
_CSS_COMMENT, _CSS_ESCAPE = re.compile(r"/\*.*?(?:\*/|\Z)", re.S), re.compile(r"\\(?:([0-9a-fA-F]{1,6})\s?|(.))", re.S)
_FAR = re.compile(r"-\s*\d{4,}")
_GIVEN = re.compile(r"[\d.]+(?:px|pt|pc|cm|mm|in|q|rem|vw|vh)|(?:x{1,3}-)?(?:small|large)|medium")     # a font size of its own, not a share of the one around
_SELECTOR = re.compile(r"([a-z][a-z0-9:-]*)?([.#][\w-]+)?", re.I)


def _css(text: str) -> str:
    def char(m):
        n = int(m.group(1), 16) if m.group(1) else 0
        return m.group(2) or (chr(n) if 0 < n < 0x110000 else " ")
    return _CSS_ESCAPE.sub(char, _CSS_COMMENT.sub("", text))


_NOTHING = (False, None, None)


def _zero(value: str) -> bool:
    number = value.rstrip("abcdefghijklmnopqrstuvwxyz%")
    return "0" in number and not number.strip("+-0.")


def _effect(style: str) -> tuple:
    """What these declarations do to the element: (hidden with all it holds, text of no size, text not visible). The last two are
    handed down until an element inside sets its own: True, False, or None when nothing is said."""
    if ":" not in style:
        return _NOTHING
    said: dict = {}
    for line in _css(style).lower().split(";"):
        name, _colon, value = line.partition(":")
        name, value, must = name.strip(), value.split("!", 1)[0].strip(), "!" in value and "important" in value
        if must or not said.get(name, ("", False))[1]:              # the last word counts, an !important one before the others
            said[name] = value, must
    get = lambda name: said[name][0] if name in said else ""  # noqa: E731
    gone = (get("display") == "none" or get("mso-hide") == "all" or get("content-visibility") == "hidden" or _zero(get("opacity"))
            or any(_FAR.match(get(k)) for k in ("text-indent", "left", "top")))
    tiny = None
    for name, value in ((k, v[0]) for k, v in said.items() if k in ("font", "font-size")):
        for word in value.replace("/", " / ").split()[:12]:
            if _zero(word) or _GIVEN.fullmatch(word):
                tiny = _zero(word)
                break
    seen = get("visibility")
    return gone, tiny, None if seen not in ("hidden", "collapse", "visible") else seen != "visible"


def _merge(first: tuple, then: tuple) -> tuple:
    return first[0] or then[0], first[1] if then[1] is None else then[1], first[2] if then[2] is None else then[2]


def _sheet(css: str, rules: dict) -> None:
    """What the rules of one <style> do, by the last part of a plain selector: tag, .class, #id or tag.class. Rules inside
    @media and the like say what another device shows: left out."""
    css, i, depth, rule = _css(css), 0, 0, []
    for m in re.finditer(r"[{}]", css):
        head, i = css[i:m.start()], m.end()
        if m.group() == "}":
            does = _effect(head) if depth == 1 and rule else _NOTHING
            if does != _NOTHING:
                for name in rule:
                    rules[name] = _merge(rules.get(name, _NOTHING), does)
            depth = max(0, depth - 1)
        else:
            depth += 1
            if depth == 1:
                head = head.rpartition(";")[2]
                parts = [] if head.lstrip().startswith("@") else [x.split() for x in head.lower().split(",") if ":" not in x]
                rule = [x[-1] for x in parts if x and _SELECTOR.fullmatch(x[-1])]


def _tag(s: str, i: int):
    """(name, is an end tag, {attribute: value}, position after it) of the tag at i, or None when it never ends."""
    m = _NAME.match(s, i)
    name, end = m.group(1).lower(), s[i + 1] == "/"
    done = _PLAIN.match(s, m.end())
    if done:
        return name, end, {}, done.end()
    at, attrs = m.end(), {}
    while True:
        m = _ATTR.match(s, at)
        if not m:
            return None
        at = m.end()
        if m.group(1):
            return name, end, attrs, at
        value = ""
        if m.group(3):
            quote = s[at:at + 1]
            if quote in ('"', "'") and quote:
                stop = s.find(quote, at + 1)
                if stop < 0:
                    return None
                value, at = s[at + 1:stop], stop + 1
            else:
                bare = _BARE.match(s, at)
                value, at = bare.group(), bare.end()
        key = m.group(2).lower()
        if key in ("style", "hidden", "class", "id", "size"):              # the first one counts, as in a browser
            attrs.setdefault(key, html.unescape(value))


class _Open:
    """The open elements, and for each name (and each kind) where it is open: every question is answered without a search."""

    def __init__(self):
        self.stack, self.where, self.hidden = [], {}, 0
        self.tiny = self.unseen = False     # handed down from the elements around: text of no size, text not visible
        self.again: dict = {}               # a hidden <b> cut off by the end of its block goes on after it, until </b>: {name: [depth]}

    def last(self, name: str) -> int:
        at = self.where.get(name)
        return at[-1] if at else -1

    @property
    def shows(self) -> bool:
        return not (self.hidden or self.tiny or self.unseen)

    def push(self, name: str, does: tuple) -> None:
        hides, tiny, unseen = does
        kinds = (name,) + (("*scope",) if name in _SCOPE else ()) + (("*block",) if name in _BLOCK else ())
        for k in kinds:
            self.where.setdefault(k, []).append(len(self.stack))
        self.stack.append((kinds, hides, bool(hides or tiny or unseen), self.tiny, self.unseen))
        self.hidden += hides
        self.tiny = self.tiny if tiny is None else tiny
        self.unseen = self.unseen if unseen is None else unseen

    def cut(self, at: int, own: bool = False) -> None:
        """Close everything from `at` on. own: the element at `at` by its own end tag."""
        while len(self.stack) > at:
            kinds, hides, any_way, self.tiny, self.unseen = self.stack.pop()
            depth = len(self.stack)
            for k in kinds:
                self.where[k].pop()
            self.hidden -= hides
            if any_way and kinds[0] in _AGAIN and not (own and depth == at):
                self.again.setdefault(kinds[0], []).append(depth)
                self.hidden += 1
            elif kinds[0] in _SCOPE:                    # nothing goes on out of a table cell
                for depths in self.again.values():
                    while depths and depths[-1] > depth:
                        depths.pop()
                        self.hidden -= 1

    def close(self, name: str) -> None:
        at = self.last(name)
        wall = self.last("table") if name in _TABLE else self.last("*scope") if name in _BLOCK else self.last("*block")
        if name in ("html", "body") or (name == "form" and at != len(self.stack) - 1):
            return                                      # these close nothing that is open inside them
        if at >= 0 and at >= wall:
            self.cut(at, own=True)
        elif self.again.get(name):
            self.again[name].pop()
            self.hidden -= 1

    def begin(self, name: str) -> None:
        """A start tag that ends an element left open: <p>one<div>, <li>one<li>, <td>one<td>."""
        if name in _BLOCK and self.last("p") > self.last("*scope"):
            self.cut(self.last("p"))
        wall = self.last("table")
        ends = [self.last(n) for n in _ENDS.get(name, ())]
        if name in ("li", "dt", "dd", "option"):
            wall = max(self.last("*scope"), *(self.last(n) for n in ("ul", "ol", "dl", "menu", "select")))
        ends = [at for at in ends if at > wall]
        if ends:
            self.cut(min(ends))


def _raw_end(s: str, name: str, i: int, ends: dict) -> int:
    """Where the text of a <script> or its like ends."""
    rx = ends.get(name) or ends.setdefault(name, re.compile(rf"</{re.escape(name)}(?=[\s/>])", re.I))
    m = rx.search(s, i)
    return m.start() if m else len(s)


def _styles(s: str) -> dict:
    rules: dict = {}
    i, ends = 0, {}
    start = re.compile(r"<style(?=[\s/>])", re.I)
    while m := start.search(s, i):
        i = s.find(">", m.end())
        if i < 0:
            break
        stop = _raw_end(s, "style", i, ends)
        _sheet(s[i + 1:stop], rules)
        i = stop
    return rules


def visible(raw: str, markdown: bool = False):
    """Pieces of the page's visible text, a line break or a space where a tag stood. markdown: text that only holds some tags; a
    "<" that starts none ("below <NAV") is text there, and lines stay as they are."""
    s, i, size, ends, tree = raw, 0, len(raw), {}, _Open()
    sheet = _styles(s)
    old = not re.search(r"(?i)<!doctype\s+html", s[:4000])              # without a doctype a table starts with a font size of its own
    while i < size:
        j = s.find("<", i)
        if j < 0:
            j = size
        if j > i and tree.shows:
            yield s[i:j]
        if j >= size:
            return
        if not (_SHORT if markdown else _NAME).match(s, j):
            after = s[j + 1:j + 2] if not markdown or s.startswith("<!--", j) else ""
            if after not in ("!", "?", "/"):                                    # "< 5%"
                if tree.shows:
                    yield "<"
                i = j + 1
                continue
            if s.startswith("<!--", j) and not s.startswith((">", "->"), j + 4):        # (<!--> is a whole comment)
                m = _COMMENT_END.search(s, j + 4)
                stop = m.end() if m else 0
            else:
                stop = s.find(">", j) + 1
            if not stop:
                return
            i = stop
            yield " "
            continue
        tag = _tag(s, j)
        if tag is None:
            return
        name, end, attrs, i = tag
        yield "\n" if name in _BREAK and not markdown else " "
        if end:
            tree.close(name)
            continue
        tree.begin(name)
        does = (name in _DROP or "hidden" in attrs, False if (name == "table" and old) or attrs.get("size") and name == "font" else None, None)
        if sheet:
            words = ["." + c for c in attrs.get("class", "").lower().split()] + (["#" + attrs["id"].strip().lower()] if attrs.get("id") else [])
            for w in (name, *words, *(name + w for w in words)):
                if w in sheet:
                    does = _merge(does, sheet[w])
        if "style" in attrs:
            does = _merge(does, _effect(attrs["style"]))
        if name in _RAW:
            stop = _raw_end(s, name, i, ends)
            if not does[0] and tree.shows:
                yield s[i:stop]
            i = stop
            continue
        if name not in _VOID and not (s[i - 2:i] == "/>" and (name == "svg" or name.startswith("ix:"))):
            tree.push(name, does)


def html_to_text(raw: str) -> str:
    s = html.unescape("".join(visible(raw or ""))).replace("\xa0", " ")
    out, blank = [], False
    for line in (" ".join(x.split()) for x in s.splitlines()):
        if line:
            out.append(line)
            blank = False
        elif not blank and out:
            out.append("")
            blank = True
    return "\n".join(out).strip()
