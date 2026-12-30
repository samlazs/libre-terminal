"""The text a reader of an HTML page sees: tags gone, and what the page hides gone with everything inside it.

A filing or a press release is text from outside. Words it hides from people (display:none, white on white, the machine-readable part of
an inline XBRL filing, a comment) must not reach a model as if they were in the document. The page is read by Python's own HTML parser and
its elements are followed as a browser follows them; page_style.py says what their styles do. What was left out is counted, so that an
omission by mistake can be seen.

One pass from left to right (two when the page has a <style>), whatever the page looks like. Standard library only.
"""

from __future__ import annotations

import re
from bisect import bisect_left
from html.parser import HTMLParser
from typing import NamedTuple

from .page_style import BLACK, LINK, Look, Sheet, State, legacy_colour, marks_of

_VOID = frozenset("area base basefont bgsound br col embed frame hr img input keygen link meta param source track wbr".split())
_RAW = ("script", "style", "xmp", "iframe", "noembed", "noframes", "noscript")      # their content is text up to their own end tag
_SILENT = frozenset("script style title".split())                                   # never a part of the document: not counted either
_DROP = _SILENT | frozenset("textarea noscript template svg ix:header ix:hidden iframe noembed noframes object dialog datalist canvas audio video "
                            "annotation annotation-xml rp".split())
_MARKER = frozenset("td th caption template object marquee applet".split())         # nothing that is open inside goes on after it
_SCOPE = _MARKER | frozenset(("html", "table", "svg"))                              # an end tag inside closes nothing outside
_TABLE = frozenset("table thead tbody tfoot tr td th caption colgroup".split())
_HEADS = tuple(f"h{n}" for n in range(1, 7))
_BLOCK = frozenset("address article aside blockquote body center dd details dialog dir div dl dt fieldset figcaption figure footer form "
                   "header hgroup li listing main menu nav ol p plaintext pre search section select summary ul xmp".split()) | set(_HEADS) | _SCOPE | _TABLE
_STOPS = (_BLOCK | {"button"}) - {"address", "div", "p"}           # a new <li> ends the last one, but not from inside one of these
_ROWS = frozenset("table thead tbody tfoot tr".split())            # what stands in these and not in a cell is shown before the table
_FORMAT = frozenset("a b big code em font i nobr s small strike strong tt u".split())    # open again after a block that ended around them
_BREAK = frozenset("br p div tr li h1 h2 h3 h4 h5 h6 table".split())
_CELLS = {"td": ("table", "tbody", "thead", "tfoot", "tr"), "th": ("table", "tbody", "thead", "tfoot", "tr"), "tr": ("table", "tbody", "thead", "tfoot"),
          **{t: ("table",) for t in ("tbody", "thead", "tfoot", "caption", "colgroup")}}       # what each of them stands in, whatever was left open there
_ENDS = {"li": ("li",), "dt": ("dt", "dd"), "dd": ("dt", "dd"), "option": ("option",)}         # a new one ends the last
_FONT = {"1": 10.0, "2": 13.0, "3": 16.0, "4": 18.0, "5": 24.0, "6": 32.0, "7": 48.0}
_SMALLER = Look(size=(None, 0.83))
_GONE = Look(gone=True)
_PLAIN: tuple = (Look(), [])
_NAMES = _VOID | set(_RAW) | _DROP | _BLOCK | _FORMAT | _SCOPE | frozenset(
    "abbr acronym b bdi bdo blink button cite data del dfn head ins kbd label legend map mark meter optgroup output picture progress q rb rt rtc ruby samp "
    "slot span sub sup tbody time var".split())
_ALONE = frozenset("hidden nowrap noshade compact checked disabled selected open reversed ismap async defer".split())
_BARE_TAG, _END_TAG = re.compile(r"[A-Za-z][\w:-]*\s*/?>"), re.compile(r"[A-Za-z][\w:-]*\s*>")
_TELLS = re.compile(r"\s(?:style|class|id|hidden)\s*(?:[=/>]|\Z)")
_TODAY = re.compile(r"doctype\s+html\s*(?:\Z|system|public\s*(?:\"-//w3c//dtd (?:xhtml 1|html 4\.01?//)|[^>]*html 4\.01 (?:trans|frame)[^>]*http))", re.I)
_AGAIN_MAX, _WORK_MAX = 30, 3_000_000


class Page(NamedTuple):
    pieces: list                # visible text, with a line break or a space where a tag stood
    left_out: int               # parts with words in them that a reader of the page does not see


class _Entry:
    __slots__ = ("name", "kinds", "spec", "before", "after", "marks")

    def __init__(self, name, kinds, spec, before):
        self.name, self.kinds, self.spec, self.before, self.after, self.marks = name, kinds, spec, before, [], frozenset()


def _inside(state: State, spec: tuple) -> State:
    """The state within an element: what is sure, and gone when a rule that cannot be judged would hide the text."""
    does, unsure = spec
    new = state.inside(does)
    if unsure and new.readable and not all(state.inside(maybe).readable for maybe in unsure):
        return new._replace(gone=True)
    return new


class _Tree:
    """The open elements, and for each name (and each kind) where it is open: every question is answered without a search."""

    def __init__(self):
        self.stack, self.where, self.state, self.work = [], {}, State(), 0
        self.waiting: list = []                         # <b>, <font> that a block's end cut off: open again when text comes, innermost first
        self.old, self.form = True, False

    def last(self, *names: str) -> int:
        return max((at[-1] for n in names if (at := self.where.get(n))), default=-1)

    def in_table(self) -> bool:
        return self.last("table") > self.last("td", "th", "caption")

    def _around(self, at: int, state: State, name: str = "") -> State:
        """The state of what comes at `at`. Loose in a table (not in a cell), a browser moves it out in front of the table."""
        if at and name not in _CELLS and self.stack[at - 1].name in _ROWS and self.stack[at - 1].kinds:
            tables = self.where["table"]
            return self.stack[tables[bisect_left(tables, at) - 1]].before
        return state

    def push(self, name: str, spec: tuple) -> None:
        kinds = ((name,) + (("*scope",) if name in _SCOPE else ()) + (("*block",) if name in _BLOCK else ())
                 + (("*stop",) if name in _STOPS else ()))
        entry, around = _Entry(name, kinds, spec, self.state), self._around(len(self.stack), self.state, name)
        for k in kinds:
            self.where.setdefault(k, []).append(len(self.stack))
        if name in _MARKER:
            entry.after, self.waiting = self.waiting, []
        self.stack.append(entry)
        self.state = _inside(around, spec)

    def text(self) -> State:
        """The state of text that comes now."""
        waiting, self.waiting = self.waiting, []
        for e in reversed(waiting):
            self.push(e.name, e.spec)
        return self._around(len(self.stack), self.state)

    def cut(self, at: int, own: bool = False) -> None:
        """Close everything from `at` on. own: the element at `at` by its own end tag."""
        again = self.waiting
        while len(self.stack) > at:
            e = self.stack.pop()
            self.state = e.before
            for k in e.kinds:
                self.where[k].pop()
            if e.name in _MARKER:
                again = e.after
            elif e.name in _FORMAT and e.kinds and not (own and len(self.stack) == at):
                again.append(e)
        kept, seen = [], {}
        for e in again:                                 # a browser opens at most three equal ones again
            n = seen[e.name, e.spec[0]] = seen.get((e.name, e.spec[0]), 0) + 1
            if n <= 3:
                kept.append(e)
        if len(kept) > _AGAIN_MAX:
            kept = kept[:_AGAIN_MAX]
            kept[-1].spec = (_GONE, [])                 # cannot be judged any more
        self.waiting = kept

    def lift(self, at: int) -> None:
        """End the element at `at` and leave open what stands inside it: </b> below a block that began in the <b>."""
        self.work += len(self.stack) - at
        if self.work > _WORK_MAX:
            return
        e = self.stack[at]
        for k in e.kinds:
            self.where[k].remove(at)
        e.kinds, e.spec, state = (), (Look(), []), e.before
        for n in range(at, len(self.stack)):
            e = self.stack[n]
            e.before = state
            state = _inside(self._around(n, state, e.name), e.spec)
        self.state = state

    def close(self, name: str) -> None:
        if name in ("html", "body"):
            return                                      # these close nothing that is open inside them
        if name == "form":
            self.form = False
        if name in _FORMAT and (e := next((e for e in self.waiting if e.name == name), None)):
            self.waiting.remove(e)
            return
        at = self.last(*_HEADS) if name in _HEADS else self.last(name)
        if at < 0:
            return
        if name in _TABLE:
            wall = self.last("table")
        elif name == "li":
            wall = self.last("*scope", "ul", "ol")
        elif name in _BLOCK or name in _FORMAT or name.startswith("ix:"):
            wall = self.last("*scope")
        else:
            wall = self.last("*block")
        if at < wall:
            return
        if name == "form" and at < len(self.stack) - 1:         # what is open in it stays in it, what comes after that does not
            e = self.stack[at]
            for k in e.kinds:
                self.where[k].remove(at)
            e.kinds, self.stack[at + 1].before = (), e.before
            return
        if name not in _BLOCK and (block := self.last("*block")) > at:
            blocks = self.where["*block"]
            if len(blocks) - bisect_left(blocks, at) < 8:       # as often as a browser tries; what stands in the block and is no block ends too
                self.cut(block + 1)
            self.lift(at)
        else:
            self.cut(at, own=True)

    def begin(self, name: str) -> bool:
        """A start tag that ends an element left open: <p>one<div>, <li>one<li>, <td>one<td>. False: nothing stands in this element,
        because a browser ignores the tag there or ends it at once."""
        if name in _CELLS:
            table = self.last("table")
            if table < 0:
                return False
            at = self.last(*_CELLS[name])
            if at >= table and at + 1 < len(self.stack):
                self.cut(at + 1)
            if name in ("td", "th", "tr") and self.last("tbody", "thead", "tfoot") < table:
                self.push("tbody", _PLAIN)              # a browser puts in what the page left out
            if name in ("td", "th") and self.last("tr") < table:
                self.push("tr", _PLAIN)
            return name != "colgroup"
        if name == "form":
            if self.form:
                return False
            self.form = True
            if self.in_table():
                return False
        if name == "table" and self.in_table():
            self.cut(self.last("table"))
        if name in _BLOCK and name not in ("select", "caption") and self.last("p") > self.last("*scope") and not (name == "table" and self.old):
            self.cut(self.last("p"))
        if name in _HEADS and self.stack and self.stack[-1].name in _HEADS:
            self.cut(len(self.stack) - 1)
        if name == "a" and (self.last("a") > self.last("*scope") or any(e.name == "a" for e in self.waiting)):
            self.close("a")
        ends = self.last(*_ENDS.get(name, ()))
        if ends >= 0 and ends >= self.last("*stop"):
            self.cut(ends)
        if name not in _BLOCK:
            self.text()
        return True


class _Parser(HTMLParser):
    CDATA_CONTENT_ELEMENTS = _RAW
    RCDATA_CONTENT_ELEMENTS = ("textarea", "title")

    def updatepos(self, i, j):              # called after every piece of the page; nobody asks for line numbers
        return j

    def parse_comment(self, i, report=True):
        if self.rawdata.startswith((">", "->"), i + 4):         # <!--> is a whole comment
            self.handle_comment("")
            return self.rawdata.index(">", i) + 1
        return super().parse_comment(i, report)

    def read(self, page: str) -> None:
        self.feed(page)
        self.parsed = len(page) - len(self.rawdata)
        self.close()


class _Styles(_Parser):
    """The rules of the page's <style> elements, wherever they stand (not in a comment, a script or a template)."""

    def __init__(self):
        super().__init__()
        self.sheet, self.media, self.quiet = Sheet(), None, 0

    def handle_starttag(self, tag, attrs):
        self.quiet += tag == "template"
        if tag == "style":
            a = dict(reversed(attrs))
            media = (a.get("media") or "all").strip().lower()
            self.media = None if self.quiet or (a.get("type") or "text/css").strip().lower() != "text/css" or media in ("print", "speech") else media

    handle_startendtag = handle_starttag

    def handle_endtag(self, tag):
        self.quiet = max(0, self.quiet - (tag == "template"))

    def handle_data(self, data):
        if self.cdata_elem == "style" and self.media:
            self.sheet.add(data, sure=self.media in ("all", "screen"))


class _Reader(_Parser):
    def __init__(self, sheet: Sheet, markdown: bool):
        super().__init__()
        self.sheet, self.markdown, self.pieces, self.left_out = sheet, markdown, [], 0
        self.cuts, self.cutting, self.parsed = [], False, 0         # where the hidden words stand in the source
        self.tree, self.in_hidden, self.body, self.link, self.words_until, self.spent = _Tree(), False, BLACK, LINK, 0, 0

    # ---- text that only holds some tags: a "<" that starts none ("below <NAV") is text there
    def _is_tag(self, i: int) -> bool:
        s = self.rawdata
        if _BARE_TAG.match(s, i + 1):
            return True
        if i < self.words_until:                        # inside a "tag" that was none: nothing in it had a value
            return False
        end = self.check_for_whole_start_tag(i)
        stop = end if end > 0 else len(s)
        inside, self.spent = s[i + 1:stop].lower(), self.spent + stop - i
        words = inside.rstrip("/>").split()
        if "=" not in inside and _ALONE.isdisjoint(words):
            self.words_until = stop
            return False
        name = words[0].split("/")[0]
        return name in _NAMES or name.startswith("ix:") or self.spent > 20 * len(s) or bool(_TELLS.search(inside))

    def _as_text(self, i: int) -> int:
        self.handle_data("<")
        return i + 1

    def parse_starttag(self, i):
        return super().parse_starttag(i) if not self.markdown or self._is_tag(i) else self._as_text(i)

    def parse_endtag(self, i):
        if self.markdown and not self.cdata_elem and not _END_TAG.match(self.rawdata, i + 2):
            return self._as_text(i)
        return super().parse_endtag(i)

    def parse_html_declaration(self, i):
        return self._as_text(i) if self.markdown else super().parse_html_declaration(i)

    def parse_pi(self, i):
        return self._as_text(i) if self.markdown else super().parse_pi(i)

    def updatepos(self, i, j):
        if self.cutting:                                # handle_data was just given the text from i to j
            self.cuts.append((self.parsed + i, self.parsed + j))
            self.cutting = False
        return j

    # ---- the page
    def handle_decl(self, decl):
        if self.tree.old and not self.tree.stack:
            self.tree.old = not _TODAY.match(decl)

    def handle_comment(self, data):
        self.pieces.append(" ")

    def handle_data(self, data):
        if self.cdata_elem in _SILENT or not data:
            return
        if self.tree.text().readable:
            self.pieces.append(data)
            self.in_hidden = self.in_hidden and data.isspace()
        elif not data.isspace():
            self.cutting = True
            if not self.in_hidden:
                self.left_out, self.in_hidden = self.left_out + 1, True

    def _own(self, tag: str, attrs: dict) -> Look:
        """What the tag itself does, and the attributes that said it before there were styles."""
        ink = ground = size = None
        if tag == "font":
            ink, size = legacy_colour(attrs.get("color") or ""), (attrs.get("size") or "").strip()
            size = (_FONT[size], None) if size in _FONT else (None, 0.83) if size.startswith("-") else (16.0, None) if size else None
        elif tag in ("small", "sub", "sup"):
            size = _SMALLER.size
        elif tag == "a" and "href" in attrs:
            ink = self.link
        elif tag == "table" and self.tree.old:               # without a doctype a table starts with a font of its own
            ink, size = self.body, (16.0, None)
        elif tag == "body":
            ink = legacy_colour(attrs.get("text") or "")
            self.link = legacy_colour(attrs.get("link") or "") or self.link
        elif tag == "mark":
            ink, ground = BLACK, (255, 255, 0, 1.0)
        if attrs.get("bgcolor") and tag in ("body", "table", "thead", "tbody", "tfoot", "tr", "td", "th", "marquee"):
            ground = legacy_colour(attrs["bgcolor"])
        return Look(tag in _DROP or "hidden" in attrs, size, None, ink, ground)

    def handle_starttag(self, tag, attrs, closed=False):
        if tag == "image":
            tag = "img"
        self.pieces.append("\n" if tag in _BREAK and not self.markdown else " ")
        if not self.tree.begin(tag) or tag in _VOID or closed and (tag == "svg" or tag.startswith("ix:")):
            return
        a = dict(reversed(attrs))                       # the first one counts, as in a browser
        around = tuple((e.name, e.marks) for e in self.tree.stack[-60:] if e.kinds) if self.sheet.inner else ()
        self.tree.push(tag, self.sheet.looks(tag, a, self._own(tag, a), around))
        if self.sheet.inner:
            self.tree.stack[-1].marks = marks_of(a)
        if tag == "body":
            self.body = self.tree.state.ink

    def handle_startendtag(self, tag, attrs):           # <div/> is a <div> for a browser
        self.handle_starttag(tag, attrs, closed=True)
        if tag in self.CDATA_CONTENT_ELEMENTS or tag in self.RCDATA_CONTENT_ELEMENTS:
            self.set_cdata_mode(tag)

    def handle_endtag(self, tag):
        self.pieces.append("\n" if tag in _BREAK and not self.markdown else " ")
        self.tree.close(tag)


def _read(raw: str, markdown: bool) -> _Reader:
    sheet = Sheet()
    if re.search(r"<style", raw, re.I):
        styles = _Styles()
        styles.read(raw)
        sheet = styles.sheet
    reader = _Reader(sheet, markdown)
    reader.read(raw)
    return reader


def read(raw: str, markdown: bool = False) -> Page:
    """The page's visible text. markdown: text that only holds some tags; a "<" that starts none is text there, and lines stay as they are."""
    reader = _read(raw or "", markdown)
    return Page(reader.pieces, reader.left_out)


def without_hidden(raw: str) -> tuple:
    """(the page's own HTML without its hidden words, how many parts that were): for a converter that would lose the styles."""
    reader, out, at = _read(raw, False), [], 0
    for start, end in reader.cuts:
        out.append(raw[at:start])
        at = end
    return "".join([*out, raw[at:]]) if out else raw, reader.left_out


def visible(raw: str, markdown: bool = False) -> list:
    return read(raw, markdown).pieces


def tidy(pieces: list) -> str:
    """The text with single spaces, and at most one empty line in a row."""
    out, blank = [], False
    for line in (" ".join(x.split()) for x in "".join(pieces).replace("\xa0", " ").splitlines()):
        if line:
            out.append(line)
            blank = False
        elif not blank and out:
            out.append("")
            blank = True
    return "\n".join(out).strip()


def html_to_text(raw: str) -> str:
    return tidy(visible(raw))


def left_out_note(count: int) -> list:
    """What the answer says of the parts that were left out, [] when there were none."""
    if not count:
        return []
    return [f"{count} hidden part{'' if count == 1 else 's'} left out: text that a reader of the page does not see (machine-readable data, the text behind a "
            "page shown as a picture, or words styled so that they cannot be read)."]
