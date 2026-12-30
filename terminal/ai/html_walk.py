"""Walks an HTML page from start to end and names its tags, texts and doctype, the way the HTML standard's tokenizer splits them.

Python's html.parser reads the same page differently from one 3.12 release to the next: until 3.12.12 a comment that ends in "--!>" or
never ends comes out as text, and a page of broken tags takes minutes. What a page hides must not depend on that, so this reads the whole
page itself, each part once. Standard library only.
"""

from __future__ import annotations

import re
from html import unescape

_NAME = re.compile(r"[a-zA-Z][^\t\n\r\f />]*")
_BETWEEN = re.compile(r"[\t\n\r\f /]*")                              # from a name or a value to the next attribute or the end of the tag
_ATTRIBUTE = re.compile(r"([^\t\n\r\f />][^\t\n\r\f /=>]*)(?:([\t\n\r\f ]*=[\t\n\r\f ]*))?")
_BARE = re.compile(r"[^\t\n\r\f >]*")
_COMMENT_END = re.compile(r"--!?>")
_LETTER = re.compile(r"[a-zA-Z]")


class Walker:
    """read(page) calls handle_starttag, handle_endtag, handle_data and handle_decl in the page's order. A tag or a comment that never
    ends takes the rest of the page with it, as in a browser."""

    RAW = frozenset("script style xmp iframe noembed noframes noscript".split())    # their content is text up to their own end tag
    WORDS = frozenset(("textarea", "title"))                                        # the same, but &amp; is still &

    def __init__(self):
        self.page, self.inside = "", None           # inside: the element whose content is only text
        self.at = self.to = 0                       # where the part that a handler was just given stands in the page

    def read(self, page: str) -> None:
        self.page, n, i = page, len(page), 0
        while i < n:
            j = self._text_until(i)
            if j > i:
                self._text(i, j, unescape(page[i:j]) if self.inside is None or self.inside in self.WORDS else page[i:j])
            i = j
            if i < n:
                end = self._markup(i)
                i = n if end is None else end

    def _text_until(self, i: int) -> int:
        if self.inside is None:
            j = self.page.find("<", i)
            return len(self.page) if j < 0 else j
        end = None if self.inside == "plaintext" else re.compile(rf"</{self.inside}(?=[\t\n\r\f />])", re.I | re.A).search(self.page, i)
        return end.start() if end else len(self.page)

    def _text(self, i: int, j: int, data: str) -> int:
        self.at, self.to = i, j
        self.handle_data(data)
        return j

    def _markup(self, i: int):
        """Reads what starts with the "<" at i; where it ends, or None when it never does."""
        page = self.page
        if _LETTER.match(page, i + 1):
            return self.start_tag(i)
        if page.startswith("</", i):
            return self.end_tag(i)
        if page.startswith("<!--", i):
            if page.startswith((">", "->"), i + 4):                 # <!--> is a whole comment
                return page.index(">", i) + 1
            end = _COMMENT_END.search(page, i + 4)
            return end and end.end()
        if page.startswith("<!", i):
            return self.declaration(i)
        if page.startswith("<?", i):
            return self.instruction(i)
        return self._text(i, i + 1, "<")

    def _past(self, mark: str, i: int):
        j = self.page.find(mark, i)
        return None if j < 0 else j + len(mark)

    def tag_parts(self, i: int):
        """(tag, attributes, closed by "/>", where it ends) of the tag whose name starts at i, or None when it never ends."""
        page, n = self.page, len(self.page)
        name = _NAME.match(page, i)
        k, attrs = name.end(), []
        while True:
            start, k = k, _BETWEEN.match(page, k).end()
            if k >= n:
                return None
            if page[k] == ">":
                return name.group().lower(), attrs, k > start and page[k - 1] == "/", k + 1
            m = _ATTRIBUTE.match(page, k)
            k, value = m.end(), None
            if m.group(2):
                if page[k:k + 1] in ("'", '"'):
                    end = page.find(page[k], k + 1)
                    if end < 0:
                        return None
                    value, k = page[k + 1:end], end + 1
                else:
                    end = _BARE.match(page, k).end()
                    value, k = page[k:end], end
                value = unescape(value)
            attrs.append((m.group(1).lower(), value))

    def start_tag(self, i: int):
        parts = self.tag_parts(i + 1)
        if parts is None:
            return None
        tag, attrs, closed, end = parts
        self.at, self.to = i, end
        self.handle_starttag(tag, attrs, closed)
        if tag in self.RAW or tag in self.WORDS or tag == "plaintext":
            self.inside = tag
        return end

    def end_tag(self, i: int):
        if not _LETTER.match(self.page, i + 2):
            return self._text(i, i + 2, "</") if i + 2 == len(self.page) else self._past(">", i + 2)
        parts = self.tag_parts(i + 2)
        if parts is None:
            return None
        self.at, self.to = i, parts[3]
        self.handle_endtag(parts[0])
        self.inside = None
        return parts[3]

    def declaration(self, i: int):
        if self.page.startswith("<![CDATA[", i):
            return self._past("]]>", i + 9)
        end = self._past(">", i + 2)
        if self.page[i:i + 9].lower() == "<!doctype":
            self.handle_decl(self.page[i + 2:] if end is None else self.page[i + 2:end - 1])
        return end

    def instruction(self, i: int):
        return self._past(">", i + 2)

    def handle_starttag(self, tag: str, attrs: list, closed: bool) -> None:
        """A start tag; closed: it was written <tag/>."""

    def handle_endtag(self, tag: str) -> None:
        """An end tag."""

    def handle_data(self, data: str) -> None:
        """Text."""

    def handle_decl(self, decl: str) -> None:
        """The doctype, without its "<!" and ">"."""
