"""The text of an SEC filing as a person reads it: headings, paragraphs, tables and the sections of its own table of contents.

A filing is an HTML page made by a word processor: tables of a dozen cells for three numbers, page numbers in the middle of sentences,
machine-readable figures nobody sees, headings that are only bold. document(html) takes it apart into blocks. Nothing of the page's
HTML leaves this module: every block is plain text, so the card shows words and never markup from outside.

Sections come from the links of the filing's own table of contents, which name the place exactly; a filing without them is
divided at its "Item" headings, and one without those at its large headings. Standard library only.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from html.parser import HTMLParser

_BLOCK = frozenset("p div tr table tbody thead tfoot li ul ol h1 h2 h3 h4 h5 h6 hr center blockquote section article header footer pre dl dt dd body html td th caption".split())
_VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
_SILENT = frozenset("script style title head ix:header".split())
_ITEM = re.compile(r"^(?:part\s+[ivx]+\W{0,4})?item\s*(\d{1,2}(?:\.\d\d)?\s?[a-z]?)\b\s*[.:\u2014\u2013-]?\s*(.*)$", re.I | re.S)
_PART = re.compile(r"^part\s+[ivx]+\b", re.I)
_BACK = re.compile(r"^(?:back to |return to )?(?:table of contents|contents|index|top)$", re.I)
_PAGE = re.compile(r"^(?:page\s*)?[-\u2013\u2014 ]*(?:[A-Z]{1,2}-)?\d{1,4}[-\u2013\u2014 ]*$|^[ivxl]{1,6}$", re.I)
_BULLET = re.compile(r"^[\u00a7\u2022\u25cf\u25aa\u25a0\u00b7\u2013\u2014\u25e6\u27a4\u2666*-]$|^\(?(?:[a-z]|[ivx]{1,4}|\d{1,2})[.)]$", re.I)
_BOX = re.compile(r"^[\u00a7\u2610\u2611\u2612\u2022\u25cf\u25aa\u25e6\u00b7]$")
_SIGN = re.compile(r"^[$\u20ac\u00a3\u00a5]$|^(?:US|C|A|R|HK|NT)\$$|^\($|^[$\u20ac\u00a3]\s*\($|^[+\u2212\u2013-]$")
_TAIL = re.compile(r"^[)%]+$|^\)\s*%$|^(?:pts|bps|x|pp)\.?$|^%\s*\)$", re.I)
_NUM = re.compile(r"^[($\u20ac\u00a3\u00a5\s+\u2212\u2013-]*(?:US\$|C\$|R\$)?\s*\d[\d,.\s]*[)%x\s]*(?:\([a-z0-9]{1,2}\))?$|^[\u2014\u2013-]+$|^(?:n/?[am]|nm|\*+)\.?$", re.I)
_OPEN = re.compile(r"\b(?:with|the|of|and|to|in|for|an?|by|or|our|on|that|as|from|its|their|is|are|was|were|has|have)$")
MAX_BYTES = 40_000_000
PART = 60_000                       # characters of one part of a section that is too long to show at once


def _style(text):
    out = {}
    for part in (text or "").lower().split(";"):
        k, _, v = part.partition(":")
        out[k.strip()] = v.strip()
    return out


class _Reader(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks, self.stack, self.run, self.bold, self.size = [], [], [], 0, 0.0
        self.off = self.nohead = 0
        self.tables, self.anchors, self.links, self.link = [], {}, [], None

    # ---- text
    def handle_data(self, data):
        if self.off:
            return
        data = data.replace("\u200b", "").replace("\ufeff", "")
        if self.link is not None:
            self.link[1].append(data)
        look = self.stack[-1][1] if self.stack else (0, 0.0, False)
        if self.tables:
            row = self.tables[-1]["row"]
            if row is not None and row and row[-1]["open"]:
                row[-1]["text"].append(data)
                if data.strip():
                    row[-1]["bold"] = row[-1]["bold"] and look[0] == 2
                return
            if data.strip():
                self.tables[-1]["loose"].append(data)
            return
        self.run.append((data, look))

    def flush(self):
        run, self.run = self.run, []
        for i, (t, _) in enumerate(run):        # a heading and the text under it in one paragraph, with only a line break between
            if t == "\n" and any(x.strip() for x, _ in run[:i]) and all(k[0] for x, k in run[:i] if x.strip()):
                after = next((k for x, k in run[i:] if x.strip()), None)
                if after and not after[0]:
                    self._words(run[:i])
                    run = run[i:]
                    break
        self._words(run)

    def _words(self, run):
        text = " ".join("".join(t for t, _ in run).replace("\xa0", " ").split())
        if not text:
            return
        solid = [(len(t.strip()), k) for t, k in run if t.strip()]
        total = sum(n for n, _ in solid)
        bold = 2 if sum(n for n, k in solid if k[0] == 2) >= 0.95 * total else 1 if sum(n for n, k in solid if k[0]) >= 0.95 * total else 0
        size = max((k[1] for _, k in solid), default=0.0)
        self.blocks.append({"k": "p", "t": text, "b": bold, "s": size, "c": all(k[2] for _, k in solid)})

    # ---- tags
    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        st = _style(a.get("style"))
        if tag in _VOID:
            if tag == "br" and not self.off:
                self._soft("\n")
            elif tag == "img" and not self.off and not self.tables and self._large(a, st):
                self.flush()
                self.blocks.append({"k": "img", "t": " ".join((a.get("alt") or "").split())[:200], "b": 0, "s": 0.0, "c": False})
            elif tag == "hr" and not self.off and not self.tables:
                self.flush()
            return
        gone = tag in _SILENT or st.get("display") == "none" or st.get("visibility") == "hidden"
        look = self.stack[-1][1] if self.stack else (0, 0.0, False)
        weight, align, size = st.get("font-weight", ""), st.get("text-align", "") or a.get("align", "").lower(), look[1]
        m = re.match(r"([\d.]+)\s*(pt|px)", st.get("font-size", "") or (st.get("font", "")[st.get("font", "").find(" ") + 1:] if re.search(r"\d(pt|px)", st.get("font", "")) else ""))
        if m:
            size = float(m.group(1)) * (0.75 if m.group(2) == "px" else 1.0)
        bold = 2 if tag in ("b", "strong", "h1", "h2", "h3", "h4", "h5", "h6", "th") or weight.startswith(("bold", "7", "8", "9", "6")) or "bold" in st.get("font", "") \
            else 0 if weight.startswith(("normal", "4", "3")) and look[0] == 2 else look[0]
        if not bold and (tag in ("i", "em", "u") or st.get("font-style") == "italic" or "underline" in st.get("text-decoration", "") + st.get("text-decoration-line", "")):
            bold = 1
        centred = True if align == "center" or tag == "center" else False if align else look[2]
        if tag in _BLOCK and not self.off and not gone:
            if not self.tables:
                self.flush()
            else:
                self._soft()
        self.stack.append((tag, (bold, size, centred), gone))
        if gone:
            self.off += 1
            return
        if self.off:
            return
        for name in (a.get("id"), a.get("name") if tag == "a" else None):
            if name:
                self.anchors.setdefault(name, len(self.blocks))
        if tag == "a" and (a.get("href") or "").startswith("#"):
            self.link = (a["href"][1:], [], len(self.blocks))
        elif tag == "table":
            self.tables.append({"rows": [], "row": None, "loose": []})
        elif self.tables and tag == "tr":
            self.tables[-1]["row"] = []
            self.tables[-1]["rows"].append(self.tables[-1]["row"])
        elif self.tables and tag in ("td", "th"):
            t = self.tables[-1]
            if t["row"] is None:
                t["row"] = []
                t["rows"].append(t["row"])
            if t["row"]:
                t["row"][-1]["open"] = False
            span, down = a.get("colspan") or "1", a.get("rowspan") or "1"
            t["row"].append({"text": [], "span": min(int(span), 60) if span.isdigit() else 1, "open": True, "bold": True, "down": min(int(down), 60) if down.isdigit() else 1})
        elif tag == "li" and not self.tables:
            self.run.append(("\u2022 ", (bold, size, False)))

    @staticmethod
    def _large(a, st):
        def points(*said):
            return next((float(m.group()) for m in (re.match(r"[\d.]+", x or "") for x in said) if m), 0.0)
        return points(st.get("width"), a.get("width")) >= 200 and points(st.get("height"), a.get("height")) >= 100

    def _soft(self, mark=" "):
        if self.tables:
            row = self.tables[-1]["row"]
            if row and row[-1]["open"]:
                row[-1]["text"].append(" ")
        else:
            self.run.append((mark, self.stack[-1][1] if self.stack else (0, 0.0, False)))

    def handle_endtag(self, tag):
        at = next((i for i in range(len(self.stack) - 1, max(-1, len(self.stack) - 40), -1) if self.stack[i][0] == tag), None)
        if at is None:
            return
        for _, _, gone in self.stack[at:]:
            self.off -= gone
        was_off = self.stack[at][2] or self.off
        if tag == "a" and self.link is not None and not was_off:
            self.links.append((self.link[0], " ".join("".join(self.link[1]).replace("\xa0", " ").split()), self.link[2]))
            self.link = None
        if tag == "table" and self.tables and not was_off:
            t = self.tables.pop()
            if self.tables:                     # a table inside a cell is part of that cell's words
                row = self.tables[-1]["row"]
                words = " ".join(" ".join("".join(c["text"]).split()) for r in t["rows"] for c in r)
                if row and row[-1]["open"]:
                    row[-1]["text"].append(" " + words + " ")
            else:
                del self.stack[at:]
                self._table(t)
                return
        elif tag in ("td", "th") and self.tables and self.tables[-1]["row"]:
            self.tables[-1]["row"][-1]["open"] = False
        elif tag in _BLOCK and not was_off and not self.tables:
            del self.stack[at:]
            self.flush()
            return
        del self.stack[at:]

    # ---- tables
    def _table(self, t):
        if t["loose"]:
            self.blocks.append({"k": "p", "t": " ".join(" ".join(t["loose"]).replace("\xa0", " ").split()), "b": 0, "s": 0.0, "c": False})
        rows, held = [], {}                     # held: column -> rows a cell from above still covers
        for r in t["rows"]:
            x, cells, above = 0, [], held
            held = {k: n - 1 for k, n in above.items() if n > 1}
            for c in r:
                while x in above:
                    x += 1
                if c["down"] > 1:
                    held.update(dict.fromkeys(range(x, x + c["span"]), c["down"] - 1))
                text = " ".join("".join(c["text"]).replace("\xa0", " ").split())
                if text:
                    cells.append([x, c["span"], text, c["bold"]])
                x += c["span"]
            if cells:
                rows.append(cells)
        if not rows:
            return
        rows = [_joined(r) for r in rows]
        widest = max(len(r) for r in rows)
        numbers = sum(1 for r in rows for c in r[1:] if _NUM.match(c[2]))
        if widest == 1 or (widest == 2 and not numbers and all(len(r) == 1 or _BULLET.match(r[0][2]) or _ITEM.match(r[0][2]) and len(r[0][2]) < 12 for r in rows)):
            for r in rows:                      # a table only for the indent of a bullet, or for a heading and its number
                text = " ".join(c[2] for c in r)
                self.blocks.append({"k": "p", "t": text, "b": 2 if all(c[3] for c in r) else 0, "s": 0.0, "c": False})
            return
        self.blocks.append({"k": "table", "rows": _grid(rows), "t": "", "b": 0, "s": 0.0, "c": False})


def _joined(cells):
    """$ | 1,234 | ) of one figure in one cell."""
    out = []
    for c in cells:
        if out and _TAIL.match(c[2]):
            out[-1][2] += c[2]
            out[-1][1] = c[0] + c[1] - out[-1][0]
        elif out and _SIGN.match(out[-1][2]) and _NUM.match(c[2]):
            out[-1] = [out[-1][0], c[0] + c[1] - out[-1][0], out[-1][2] + c[2], c[3]]
        else:
            out.append(list(c))
    return out


def _grid(rows):
    """The cells in as few columns as keep each under its own heading."""
    starts = sorted({c[0] for r in rows for c in r})
    ends = {}
    for r in rows:                              # two starts are one column when no row has a cell at both
        for a, b in zip(r, r[1:], strict=False):
            ends.setdefault(a[0], set()).add(b[0])
    column, at, taken = {}, -1, set()
    for s in starts:
        if at < 0 or any(s in ends.get(t, ()) or any(t < c[0] <= s for r in rows if any(x[0] == t for x in r) for c in r) for t in taken):
            at, taken = at + 1, set()
        column[s] = at
        taken.add(s)
    width = at + 1
    grid = []
    for r in rows:
        line = [""] * width
        for c in r:
            i = column[c[0]]
            last = max((column[s] for s in starts if c[0] <= s < c[0] + c[1]), default=i)
            line[i] = (line[i] + " " + c[2]).strip()
            if last > i and len(r) > 1 and not _NUM.match(c[2]):
                line[i] = {"t": line[i], "span": last - i + 1}
        grid.append({"c": line, "b": all(c[3] for c in r)})
    return grid


def _plain(cell):
    return cell["t"] if isinstance(cell, dict) else cell


# ------------------------------------------------------------------ blocks into a document
def _tidy(blocks):
    """(blocks, old index -> new index) without page numbers, running heads and feet, and with the sentences a page break had cut in two."""
    times = {}
    for b in blocks:
        if b["k"] == "p" and len(b["t"]) <= 140:
            key = re.sub(r"\d+", "#", b["t"]).casefold()
            times[key] = times.get(key, 0) + 1
    sizes = {}
    for b in blocks:
        if b["k"] == "p" and not b["b"] and b["s"]:
            sizes[b["s"]] = sizes.get(b["s"], 0) + len(b["t"])
    body = max(sizes, key=sizes.get) if sizes else 10.0
    out, at = [], []
    for b in blocks:
        at.append(len(out))
        if b["k"] == "table":
            flat = [_plain(c) for r in b["rows"] for c in r["c"] if _plain(c)]
            if len(b["rows"]) == 1 and (len(flat) <= 3 and any(_PAGE.match(x) for x in flat) or all(_BACK.match(x) or _PAGE.match(x) for x in flat)):
                continue
            out.append({"kind": "table", "text": "", "rows": b["rows"]})
            continue
        if b["k"] == "img":
            out.append({"kind": "img", "text": b["t"]})
            continue
        text = re.sub(r"^\u00a7 ?(?=[A-Za-z]|$)", "\u2022 ", b["t"]).strip()          # a bullet of the symbol font
        text = re.sub(r"^([\u2022\u25cf\u25aa\u25e6]|\((?:\d{1,2}|[a-z])\))(?=[^\s,.;)])", r"\1 ", text)
        key = re.sub(r"\d+", "#", text).casefold()
        if _PAGE.match(text) or _BACK.match(text) or len(text) <= 140 and times.get(key, 0) >= 6 and re.search(r"\d|\||form|report|inc|corp|contents|continued", text, re.I) and not _BULLET.match(text):
            continue
        item, letters = _ITEM.match(text), re.sub(r"[^A-Za-z]", "", text)
        big = b["s"] > body * 1.15
        if out and out[-1]["kind"] == "p" and _BOX.match(out[-1]["text"]):
            out[-1]["text"] += " " + text
        elif out and out[-1]["kind"] == "h" and re.fullmatch(r"item\s*[\d.]+[a-z]?\W*", out[-1]["text"], re.I) and len(text) <= 260 and (b["b"] or big) and not item:
            out[-1]["text"] = out[-1]["text"].rstrip(" .:") + ". " + text           # the number and the name of an item on two lines
        elif len(text) <= 260 and (b["b"] == 2 or big or b["b"] and len(text) <= 120 and text[-1] not in ".:;,") and letters and not _BULLET.match(text):
            level = 1 if item or _PART.match(text) else 2 if big or len(letters) > 3 and letters.isupper() else 3
            out.append({"kind": "h", "text": text, "level": level})
        elif item and len(text) <= 160 and item.group(2)[:1].isupper():
            out.append({"kind": "h", "text": text, "level": 1})
        elif out and out[-1]["kind"] == "p" and (text[:1].islower() or len(out[-1]["text"]) > 150 and _OPEN.search(out[-1]["text"])) and not re.search(r"[.!?:;)\u201d\"]$", out[-1]["text"]):
            out[-1]["text"] += " " + text
        else:
            out.append({"kind": "p", "text": text})
    at.append(len(out))
    return out, at


def _from_links(reader, at, blocks):
    """The filing's own table of contents: every link in it names a place in the document."""
    named = {}
    for target, words, where in reader.links:
        if target not in reader.anchors or reader.anchors[target] <= where:       # a link back is no entry
            continue
        named.setdefault(target, []).append(words)
    found = {}
    for target, words in named.items():
        said = [w for w in dict.fromkeys(words) if w and not _PAGE.match(w) and not _BACK.match(w) and not re.fullmatch(r"[\d,\s\u2013-]+", w)]
        title = " ".join(said)
        title = re.sub(r"\b(item \d{1,2}) ([a-c])\b ?", r"\1\2", re.sub(r"\b([B-HJ-Z]) (?=[a-z]{3})", r"\1", title), flags=re.I)      # "Item 1 C ." and "C ybersecurity"
        if title and len(title) <= 220:
            i = at[min(reader.anchors[target], len(at) - 1)]
            for b in blocks[i:i + 2]:           # "Corpo ra te Results": a contents page set letter by letter; the heading itself is whole
                a, z = (re.sub(r"[^a-z]", "", x.casefold()) for x in (title, b["text"]))
                if title.count(" ") > b["text"].count(" ") and len(z) > 8 and SequenceMatcher(None, a, z).ratio() > 0.9:
                    title = b["text"].capitalize() if b["text"].isupper() else b["text"]
            if i not in found:
                found[i] = title
            elif _PART.match(found[i]) and len(found[i]) < 12:
                found[i] += " \u00b7 " + title
    return sorted((i, t) for i, t in found.items() if i < len(blocks))


def _from_items(blocks):
    """The "Item" headings; each is named at least twice (in the contents and at its place): the one with the most text after it counts."""
    heads = [(i, b["text"], _ITEM.match(b["text"])) for i, b in enumerate(blocks) if b["kind"] == "h" and _ITEM.match(b["text"])]
    weight = {}
    for (i, _, _), nxt in zip(heads, [h[0] for h in heads[1:]] + [len(blocks)] * bool(heads), strict=True):
        weight[i] = sum(len(b["text"]) or 80 * len(b.get("rows", ())) for b in blocks[i + 1:nxt])
    best, order = {}, []
    part = 0
    last = 0
    for i, text, m in heads:
        no = float(re.match(r"[\d.]+", m.group(1)).group())
        if no < last - 2:
            part += 1
        last = no
        key = (part if weight[i] > 200 else 0, m.group(1).replace(" ", "").upper())
        if key not in best or weight[i] > weight[best[key][0]]:
            best[key] = (i, text)
    order = sorted(best.values())
    return [(i, t if _ITEM.match(t).group(2) else t + " " + next((b["text"] for b in blocks[i + 1:i + 2] if b["kind"] == "h"), "")) for i, t in order]


def _sections(reader, at, blocks):
    links = _from_links(reader, at, blocks)
    if 3 <= len(links) <= 400:
        return links
    items = _from_items(blocks)
    if items:
        return items
    if sum(len(b["text"]) for b in blocks) < 30_000:            # a page or two is read in one go
        return []
    heads = [(i, b["text"]) for i, b in enumerate(blocks) if b["kind"] == "h" and b["level"] <= 2]
    return heads if 3 <= len(heads) <= 400 else []


def _chars(blocks):
    return sum(len(b["text"]) + sum(len(_plain(c)) for r in b.get("rows", ()) for c in r["c"]) for b in blocks)


def _split(blocks, title, at, to):
    """One section, or several of some PART characters: a card shows a section at a time, and a contract can be a book."""
    if _chars(blocks[at:to]) <= 3 * PART:
        return [(at, to, title)]
    cuts, n = [at], 0
    for i in range(at, to):
        n += _chars(blocks[i:i + 1])
        if n > PART and i + 1 < to and (blocks[i + 1]["kind"] == "h" or n > 2 * PART):
            cuts.append(i + 1)
            n = 0
    whole = title or "Part"
    return [(a, b, f"{whole}, {k + 1} of {len(cuts)}" if title else f"Part {k + 1} of {len(cuts)}") for k, (a, b) in enumerate(zip(cuts, cuts[1:] + [to], strict=True))]


def _from_text(text):
    """Blocks of a filing without HTML (before 2001): a full submission's first document, its paragraphs, and its tables as they stand."""
    m = re.search(r"<TEXT>(.*?)(?:</TEXT>|$)", text, re.S | re.I)
    text = re.sub(r"<(?:PAGE|/?TABLE|/?CAPTION|/?FN|S|C|R)>[^\n]*", "", m.group(1) if m else text)
    out = []
    for para in re.split(r"\n[ \t]*\n", text.replace("\r\n", "\n")):
        lines = [x.rstrip() for x in para.split("\n") if x.strip()]
        if not lines:
            continue
        joined = " ".join(" ".join(lines).split())
        if any(re.search(r"\S {3,}\S", x.strip()) for x in lines) and not _ITEM.match(joined):
            out.append({"kind": "pre", "text": "\n".join(lines)})
        elif _PAGE.match(joined) or not re.search(r"\w", joined):
            continue
        elif len(joined) <= 160 and (_ITEM.match(joined) and joined.upper().startswith("ITEM") or joined.isupper()):
            out.append({"kind": "h", "text": joined, "level": 1 if _ITEM.match(joined) else 2})
        else:
            out.append({"kind": "p", "text": joined})
    return out


def document(html):
    """{"blocks": [...], "sections": [{"key", "title", "at", "to", "chars"}]}: sections[0] is what stands before the first of them, when there is something."""
    head = re.match(r"\s*<DOCUMENT>.{0,2000}?<TEXT>", html, re.S | re.I)          # the envelope of the submission: type, number, file name
    if head and re.search(r"<(?:html|div|p|font|table)\b", html[head.end():head.end() + 5000], re.I):
        html = html[head.end():]
    start = html[:20_000].lower()
    if "<html" not in start and "<div" not in start and "<p" not in start.replace("<page", ""):
        blocks = _from_text(html)
        return {"blocks": blocks, "sections": _numbered(blocks, _from_items(blocks))}
    reader = _Reader()
    reader.feed(html[:MAX_BYTES])
    reader.close()
    reader.flush()
    blocks, at = _tidy(reader.blocks)
    return {"blocks": blocks, "sections": _numbered(blocks, _sections(reader, at, blocks))}


def _numbered(blocks, found):
    if found and found[0][0] > 0:
        found.insert(0, (0, "Cover"))
    out = []
    for n, (i, title) in enumerate(found or [(0, "")]):
        for a, b, name in _split(blocks, " ".join(title.split()), i, found[n + 1][0] if n + 1 < len(found) else len(blocks)):
            chars = _chars(blocks[a:b])
            if chars or _PART.match(name):
                out.append({"key": str(len(out)), "title": name, "at": a, "to": b, "chars": chars})
    return out if len(out) > 1 or found else []
