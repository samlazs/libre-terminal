"""The text a reader of an HTML page sees: tags gone, and what the page hides gone with everything inside it.

A filing or a press release is text from outside, and is marked as data wherever it goes. Words it hides from people (display:none, white
on white, the machine-readable part of an inline XBRL filing, a comment) are taken out as well. The page is read by Python's own HTML
parser and its elements are followed as a browser follows them; page_style.py says what their styles do. Real text comes first: in doubt
it stays, and when the styles would take out a good part of a document (KEEP_SHARE) nothing they hide is taken out. What was left out is
counted, and what was kept or not read is said.

One pass from left to right (two when the page has a <style>), whatever the page looks like. Standard library only.
"""

from __future__ import annotations

import re
from bisect import bisect_left
from html.parser import HTMLParser
from typing import NamedTuple

from .page_style import BLACK, LINK, UNKNOWN, Look, Sheet, State, legacy_colour, marks_of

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
_IN_LINE = _FORMAT | frozenset("abbr acronym bdi bdo cite del dfn ins kbd label mark q s samp span time var".split())   # what a word can be split over
_PLAIN: tuple = (Look(), [])
_NAMES = _VOID | set(_RAW) | _DROP | _BLOCK | _FORMAT | _SCOPE | frozenset(
    "abbr acronym b bdi bdo blink button cite data del dfn head ins kbd label legend map mark meter optgroup output picture progress q rb rt rtc ruby samp "
    "slot span sub sup tbody time var".split())
_ALONE = frozenset("hidden nowrap noshade compact checked disabled selected open reversed ismap async defer".split())
_BARE_TAG, _END_TAG = re.compile(r"[A-Za-z][\w:-]*\s*/?>"), re.compile(r"[A-Za-z][\w:-]*\s*>")
_TELLS = re.compile(r"\s(?:style|class|id|hidden)\s*(?:[=/>]|\Z)")
_TODAY = re.compile(r"doctype\s+html\s*(?:\Z|system|public\s*(?:\"-//w3c//dtd (?:xhtml 1|html 4\.01?//)|[^>]*html 4\.01 (?:trans|frame)[^>]*http))", re.I)
_AGAIN_MAX, _WORK_MAX = 30, 3_000_000
# More than this share of a document's characters taken out by its styles, and at least so many, means that the styles were misread or that the page
# is a picture with its text behind it. Measured on 22 annual, quarterly and current reports: the styles hide 0.01% of them at most, a report that was
# misread (white text on a picture that lies under it) lost 4.7%, and a page that is a picture nearly all. A page with no other words needs fewer.
KEEP_SHARE, KEEP_MIN, KEEP_ALL_MIN = 0.02, 1000, 200
_BLANK = " \t\r\n\f\v\xa0\u200b\u200c\u200d\u2060\ufeff"


def _in_line(tag: str) -> bool:
    """Can a word or a number be split over this element? Not over <sub> and <sup>: 4,600 and the note 1 are no 4,6001."""
    return tag in _IN_LINE or tag.startswith("ix:") and tag not in _DROP


class LeftOut(NamedTuple):
    parts: int = 0              # parts with words in them that a reader of the page does not see, left out
    kept: int = 0               # characters that look hidden and were kept, because they are a large part of the document
    partly: bool = False        # a style sheet is over a limit: words it hides may be in the text

    def plus(self, other: "LeftOut") -> "LeftOut":
        return LeftOut(self.parts + other.parts, self.kept + other.kept, self.partly or other.partly)

    def fields(self) -> dict:
        """As fields of an answer, {} when there is nothing to say."""
        return {k: v for k, v in (("hidden_parts", self.parts), ("hidden_kept", self.kept), ("hidden_partly", self.partly)) if v}

    @classmethod
    def of(cls, fields: dict) -> "LeftOut":
        return cls(int(fields.get("hidden_parts") or 0), int(fields.get("hidden_kept") or 0), bool(fields.get("hidden_partly")))


class Page(NamedTuple):
    pieces: list                # visible text, with a line break or a space where a tag stood
    left_out: LeftOut


class _Entry:
    __slots__ = ("name", "kinds", "spec", "before", "after", "marks", "shut", "lead")

    def __init__(self, name, kinds, spec, before):
        self.name, self.kinds, self.spec, self.before, self.after, self.marks = name, kinds, spec, before, [], frozenset()
        self.shut = self.lead = False       # a <details> that is closed, and the <summary> that is seen all the same

    def within(self, around: State) -> State:
        state = _inside(around, self.spec)
        return state._replace(gone=True) if self.shut else state

    @property
    def flows(self) -> bool:
        """A block that its style puts in the line: <div style="display:inline">, also in the middle of a number."""
        return self.name in _BLOCK and all(does.flows for does in (self.spec[0], *self.spec[1]))

    @property
    def apart(self) -> bool:
        return not (_in_line(self.name) or self.flows) or any(does.apart for does in (self.spec[0], *self.spec[1]))

    @property
    def ends(self) -> bool:
        return not (_in_line(self.name) or self.flows) or any(does.ends for does in (self.spec[0], *self.spec[1]))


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
        self.layers = False                             # has something been placed that text placed later may stand on?
        self.gap = False                                # was an element that stands apart from the words around it ended?

    def last(self, *names: str) -> int:
        return max((at[-1] for n in names if (at := self.where.get(n))), default=-1)

    def in_table(self) -> bool:
        return self.last("table") > self.last("td", "th", "caption")

    def _around(self, at: int, state: State, name: str = "") -> State:
        """The state of what comes at `at`. Loose in a table (not in a cell), a browser moves it out in front of the table."""
        if at and name not in _CELLS and self.stack[at - 1].name in _ROWS and self.stack[at - 1].kinds:
            tables = self.where["table"]
            return self.stack[tables[bisect_left(tables, at) - 1]].before
        if at and name == "summary" and (box := self.stack[at - 1]).shut and (at == len(self.stack) or self.stack[at].lead):
            return _inside(self._around(at - 1, box.before, box.name), box.spec)
        return state

    def push(self, name: str, spec: tuple, shut: bool = False) -> None:
        kinds = ((name,) + (("*scope",) if name in _SCOPE else ()) + (("*block",) if name in _BLOCK else ())
                 + (("*stop",) if name in _STOPS else ()))
        if spec[0].placed and self.layers and not spec[0].ground:
            spec = spec[0]._replace(ground=UNKNOWN), spec[1]
        entry, lead = _Entry(name, kinds, spec, self.state), name == "summary" and self.stack and self.stack[-1].shut and not self.stack[-1].lead
        around = self._around(len(self.stack), self.state, name) if name != "summary" or lead else self.state
        entry.shut, entry.lead = shut, bool(lead)
        if lead:
            self.stack[-1].lead = True                  # the first <summary> only
        for k in kinds:
            self.where.setdefault(k, []).append(len(self.stack))
        if name in _MARKER:
            entry.after, self.waiting = self.waiting, []
        self.stack.append(entry)
        self.state = entry.within(around)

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
            self.gap = self.gap or e.ends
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
            if not all(_inside(State(), e.spec).readable for e in kept[_AGAIN_MAX:]):
                kept[_AGAIN_MAX - 1].spec = (_GONE, [])
            kept = kept[:_AGAIN_MAX]
        self.waiting = kept

    def lift(self, at: int) -> None:
        """End the element at `at` and leave open what stands inside it: </b> below a block that began in the <b>."""
        self.work += len(self.stack) - at
        if self.work > _WORK_MAX:
            return
        e = self.stack[at]
        for k in e.kinds:
            self.where[k].remove(at)
        self.gap = self.gap or e.ends
        e.kinds, e.spec, e.shut, state = (), (Look(scope=e.before.scope), []), False, e.before
        for n in range(at, len(self.stack)):
            e = self.stack[n]
            e.before = state
            state = e.within(self._around(n, state, e.name))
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
        self.sheet, self.markdown, self.pieces = sheet, markdown, []
        self.cuts, self.cutting, self.parsed, self.tag_at = [], None, 0, 0         # (from, to, by its styles?) of the hidden words in the source
        self.styled, self.seen, self.taken = 0, 0, []       # characters that the styles hide and that are seen; (place in pieces, words) of the first
        self.runs, self.run = [0, 0], (False, False)        # hidden parts: all, and those that no style is needed for; are we in one?
        self.tree, self.body, self.link, self.words_until, self.spent = _Tree(), BLACK, LINK, 0, 0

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
        self.tag_at = i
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
        if self.cutting is not None:                    # handle_data was just given the text from i to j
            self.cuts.append((self.parsed + i, self.parsed + j, self.cutting))
            self.cutting = None
        return j

    # ---- the page
    def handle_decl(self, decl):
        if self.tree.old and not self.tree.stack:
            self.tree.old = not _TODAY.match(decl)

    def handle_data(self, data):
        if self.cdata_elem in _SILENT or not data:
            return
        state = self.tree.text()
        if state.readable:
            self.pieces.append(data)
            if words := data.strip(_BLANK):
                self.run, self.seen = (False, False), self.seen + len(words)
        elif words := data.strip(_BLANK):
            self.cutting = not state.never
            self._hidden(state.never)
            if not state.never:
                self.styled += len(words)
                self.taken.append((len(self.pieces), data))
                self.pieces.append("")

    def _hidden(self, never: bool) -> None:
        """One more piece of a hidden part, or the first one of the next."""
        self.runs = [self.runs[0] + (not self.run[0]), self.runs[1] + (never and not self.run[1])]
        self.run = True, never

    def finish(self) -> LeftOut:
        """What was left out. When the styles took out a large part of the document, that is put back."""
        if self.styled > max(KEEP_MIN, KEEP_SHARE * (self.styled + self.seen)) or not self.seen and self.styled >= KEEP_ALL_MIN:
            for at, words in self.taken:
                self.pieces[at] = words
            self.cuts = [c for c in self.cuts if not c[2]]
            return LeftOut(self.runs[1], self.styled, self.sheet.partly)
        return LeftOut(self.runs[0], 0, self.sheet.partly)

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
        if tag in ("body", "table", "thead", "tbody", "tfoot", "tr", "td", "th", "marquee"):
            ground = UNKNOWN if attrs.get("background") else legacy_colour(attrs.get("bgcolor") or "")
        small = tag == "img" and any(re.fullmatch(r"\s*[01](?:\.\d*)?(?:px)?\s*", attrs.get(k) or "") for k in ("width", "height"))
        return Look("hidden" in attrs, tag in _DROP, size, None, ink, ground, small=small)

    def _marks_around(self) -> tuple:
        return tuple((e.name, e.marks) for e in self.tree.stack[-60:] if e.kinds) if self.sheet.inner else ()

    def _between(self, tag: str, flows: bool = False) -> str:
        """What stands in the text where the tag stood: nothing within a line, so that a number split over some tags stays one."""
        gap, self.tree.gap = self.tree.gap or not (_in_line(tag) or flows), False
        return "\n" if tag in _BREAK and not flows and not self.markdown else " " if gap else ""

    def _picture(self, attrs: dict) -> None:
        """An <img> nobody sees goes with the words that stand for it (alt), which a converter would print."""
        state, words = self.tree.text(), attrs.get("alt") or attrs.get("title") or ""
        does, unsure = self.sheet.looks("img", attrs, self._own("img", attrs), self._marks_around(), state.scope)
        self.tree.layers = self.tree.layers or state.placed or does.placed
        if words.strip() and not all(state.inside(x).in_place and not x.small for x in (does, *unsure)):
            start = self.parsed + self.tag_at
            self.cuts.append((start, start + len(self.get_starttag_text() or ""), not state.never))
            self._hidden(state.never)

    def handle_starttag(self, tag, attrs, closed=False):
        if tag == "image":
            tag = "img"
        at = len(self.pieces)
        self.pieces.append("")
        inside = self.tree.begin(tag) and tag not in _VOID and not (closed and (tag == "svg" or tag.startswith("ix:")))
        a = dict(reversed(attrs))                       # the first one counts, as in a browser
        if inside:
            state = self.tree.state
            self.tree.push(tag, self.sheet.looks(tag, a, self._own(tag, a), self._marks_around(), state.scope), shut=tag == "details" and "open" not in a)
            if self.sheet.inner:
                self.tree.stack[-1].marks = marks_of(a)
            if tag == "body":
                self.body = self.tree.state.ink or UNKNOWN
            self.tree.gap = self.tree.gap or self.tree.stack[-1].apart
            self.tree.layers = self.tree.layers or self.tree.state.placed and self.tree.stack[-1].spec[0].ground not in (None, (255, 255, 255, 1.0))
        elif tag == "img":
            self._picture(a)
        self.pieces[at] = self._between(tag, inside and self.tree.stack[-1].flows)

    def handle_startendtag(self, tag, attrs):           # <div/> is a <div> for a browser
        self.handle_starttag(tag, attrs, closed=True)
        if tag in self.CDATA_CONTENT_ELEMENTS or tag in self.RCDATA_CONTENT_ELEMENTS:
            self.set_cdata_mode(tag)

    def handle_endtag(self, tag):
        at = self.tree.last(tag)
        flows = at >= 0 and self.tree.stack[at].flows
        self.tree.close(tag)
        self.pieces.append(self._between(tag, flows))


def _read(raw: str, markdown: bool) -> tuple:
    sheet = Sheet()
    if re.search(r"<style", raw, re.I):
        styles = _Styles()
        styles.read(raw)
        sheet = styles.sheet
    reader = _Reader(sheet, markdown)
    reader.read(raw)
    return reader, reader.finish()


def read(raw: str, markdown: bool = False) -> Page:
    """The page's visible text. markdown: text that only holds some tags; a "<" that starts none is text there, and lines stay as they are."""
    reader, left_out = _read(raw or "", markdown)
    return Page(reader.pieces, left_out)


def without_hidden(raw: str) -> tuple:
    """(the page's own HTML without its hidden words, what was LeftOut): for a converter that would lose the styles."""
    reader, left_out = _read(raw, False)
    out, at = [], 0
    for start, end, _styled in reader.cuts:
        out.append(raw[at:start])
        at = end
    return "".join([*out, raw[at:]]) if out else raw, left_out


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


def left_out_note(left: LeftOut) -> list:
    """What the answer says of the parts that were left out, kept or not read, [] when there were none."""
    notes = []
    if left.parts:
        notes.append(f"{left.parts} hidden part{'' if left.parts == 1 else 's'} left out: text that a reader of the page does not see (machine-readable data, or "
                     "words styled so that they cannot be read).")
    if left.kept:
        notes.append(f"Text kept although its styles hide it, about {left.kept:,} characters: it is a large part of the document, as when a page is shown as a "
                     "picture with its text behind it. A reader of the page may not see all of it.")
    if left.partly:
        notes.append("The page has more style rules than are read here: words that they hide may be in this text.")
    return notes
