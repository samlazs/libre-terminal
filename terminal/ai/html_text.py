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
_ZERO = r"(?:0+(?:\.0*)?|\.0+)"
_CSS_COMMENT, _CSS_ESCAPE = re.compile(r"/\*.*?(?:\*/|\Z)", re.S), re.compile(r"\\(?:([0-9a-fA-F]{1,6})\s?|(.))", re.S)
_HIDES = re.compile(r"(?:^|[;{\s])(?:display\s*:\s*none|visibility\s*:\s*(?:hidden|collapse)|mso-hide\s*:\s*all|content-visibility\s*:\s*hidden"
                    r"|font-size\s*:\s*" + _ZERO + r"(?:[a-z]{2,4}|%)?\s*(?:!|;|\Z)|opacity\s*:\s*" + _ZERO + r"%?\s*(?:!|;|\Z)"
                    r"|(?:text-indent|left|top)\s*:\s*-\s*\d{4,})", re.I)
_SELECTOR = re.compile(r"([a-z][a-z0-9:-]*)?([.#][\w-]+)?", re.I)


def _css(text: str) -> str:
    def char(m):
        n = int(m.group(1), 16) if m.group(1) else 0
        return m.group(2) or (chr(n) if 0 < n < 0x110000 else " ")
    return _CSS_ESCAPE.sub(char, _CSS_COMMENT.sub("", text))


def _hides(style: str) -> bool:
    """Do these declarations hide the element? The last word on display counts: "display:none; display:block" shows it."""
    style = _css(style)
    if not _HIDES.search(style):
        return False
    shown = re.findall(r"(?:^|;)\s*display\s*:\s*([a-z-]+)", style, re.I)
    rest = re.sub(r"(?:^|(?<=;))\s*display\s*:[^;]*", "", style, flags=re.I)
    return bool(shown and shown[-1].lower() == "none") or bool(_HIDES.search(rest))


def _sheet(css: str, hidden: set) -> None:
    """What the rules of one <style> hide, by the last part of a plain selector: tag, .class, #id or tag.class. Rules inside
    @media and the like say what another device shows: left out."""
    css, i, depth, rule = _css(css), 0, 0, []
    for m in re.finditer(r"[{}]", css):
        head, i = css[i:m.start()], m.end()
        if m.group() == "}":
            if depth == 1 and rule and _hides(head):
                hidden.update(rule)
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
        if key in ("style", "hidden", "class", "id"):              # the first one counts, as in a browser
            attrs.setdefault(key, html.unescape(value))


class _Open:
    """The open elements, and for each name (and each kind) where it is open: every question is answered without a search."""

    def __init__(self):
        self.stack, self.where, self.hidden = [], {}, 0
        self.again: dict = {}               # a hidden <b> cut off by the end of its block goes on after it, until </b>: {name: [depth]}

    def last(self, name: str) -> int:
        at = self.where.get(name)
        return at[-1] if at else -1

    def push(self, name: str, hides: bool) -> None:
        kinds = (name,) + (("*scope",) if name in _SCOPE else ()) + (("*block",) if name in _BLOCK else ())
        for k in kinds:
            self.where.setdefault(k, []).append(len(self.stack))
        self.stack.append((kinds, hides))
        self.hidden += hides

    def cut(self, at: int, own: bool = False) -> None:
        """Close everything from `at` on. own: the element at `at` by its own end tag."""
        while len(self.stack) > at:
            kinds, hides = self.stack.pop()
            depth = len(self.stack)
            for k in kinds:
                self.where[k].pop()
            self.hidden -= hides
            if hides and kinds[0] in _AGAIN and not (own and depth == at):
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


def _hiding_styles(s: str) -> set:
    hidden: set = set()
    i, ends = 0, {}
    start = re.compile(r"<style(?=[\s/>])", re.I)
    while m := start.search(s, i):
        i = s.find(">", m.end())
        if i < 0:
            break
        stop = _raw_end(s, "style", i, ends)
        _sheet(s[i + 1:stop], hidden)
        i = stop
    return hidden


def visible(raw: str, markdown: bool = False):
    """Pieces of the page's visible text, a line break or a space where a tag stood. markdown: text that only holds some tags; a
    "<" that starts none ("below <NAV") is text there, and lines stay as they are."""
    s, i, size, ends, tree = raw, 0, len(raw), {}, _Open()
    sheet = _hiding_styles(s)
    while i < size:
        j = s.find("<", i)
        if j < 0:
            j = size
        if j > i and not tree.hidden:
            yield s[i:j]
        if j >= size:
            return
        if not (_SHORT if markdown else _NAME).match(s, j):
            after = s[j + 1:j + 2] if not markdown or s.startswith("<!--", j) else ""
            if after not in ("!", "?", "/"):                                    # "< 5%"
                if not tree.hidden:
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
        words = ["." + c for c in attrs.get("class", "").lower().split()] + (["#" + attrs["id"].strip().lower()] if attrs.get("id") else [])
        hides = name in _DROP or "hidden" in attrs or _hides(attrs.get("style", "")) or \
            (bool(sheet) and any(w in sheet for w in [name, *words, *(name + w for w in words)]))
        if name in _RAW:
            stop = _raw_end(s, name, i, ends)
            if not hides and not tree.hidden:
                yield s[i:stop]
            i = stop
            continue
        if name not in _VOID and not (s[i - 2:i] == "/>" and (name == "svg" or name.startswith("ix:"))):
            tree.push(name, hides)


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
