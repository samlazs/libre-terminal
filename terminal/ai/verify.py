"""Check financial claims against the cells a turn showed. Offsets count UTF-16 code units."""

from __future__ import annotations

import bisect
import math
import re
from decimal import Decimal
from urllib.parse import urlsplit

from . import citations, facts

ALLOWED_HOSTS = frozenset({
    "sec.gov", "www.sec.gov", "fred.stlouisfed.org", "finance.yahoo.com", "www.nasdaq.com", "data.bis.org",
    "www.finra.org", "cdn.finra.org", "www.eia.gov", "www.bls.gov", "www.federalreserve.gov", "home.treasury.gov",
    "www.ecb.europa.eu", "www.bankofengland.co.uk", "www.bankofcanada.ca", "portwatch.imf.org", "www.imf.org",
    "data-explorer.oecd.org", "www.cftc.gov", "www.cboe.com", "banks.data.fdic.gov", "www.ffiec.gov", "www.multpl.com",
})

_DATE_RES = (
    re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?Z?)?\b"),
    re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b"),
    re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b"),
    re.compile(r"\b\d{4}-\d{2}\b"),
)
_FILING_RE = re.compile(r"(?i)\b\d{1,2}-[A-Z]{1,2}(?:/A)?\b|\b(?:Items?|Exhibits?|Ex\.?|EX-)\s*\d{1,3}(?:\.\d{1,2})?"
                        r"(?:\s*(?:,|and|&)\s*\d{1,3}\.\d{1,2})*")
_INDEX_RE = re.compile(r"(?i)\b(?:S&P\s*500|Russell\s*[123]000|Nasdaq[- ]100|Stoxx\s*600|FTSE\s*(?:100|250)|Nikkei\s*225|"
                       r"DAX\s*40|CAC\s*40|Euro\s*Stoxx\s*50|Hang\s*Seng|Dow\s*30)\b")
_LIST_RE = re.compile(r"(?m)^\s*(?:\d{1,2}[.)])(?=\s)")
_URL_RE = re.compile(r"\b(?:https?|ftp|data|javascript|vbscript|file):[^\s<>()\"']*", re.I)
_TICKER_RE = re.compile(r"(?<![A-Za-z0-9])\^?[A-Z0-9]{1,6}(?:[.=-][A-Z]{1,4})+\b")


def _mask(text: str) -> str:
    """The text with dates, times, URLs, filing names, index names, list markers and dotted tickers blanked out
    (same length, so positions still point into the original)."""
    chars = list(text)

    def blank(rx):
        for m in rx.finditer(text):
            for i in range(m.start(), m.end()):
                chars[i] = " "
    for rx in (_URL_RE, *_DATE_RES, _FILING_RE, _INDEX_RE, _LIST_RE, _TICKER_RE):
        blank(rx)
    return "".join(chars)


# ------------------------------------------------------------------ links
_BLOCK_TAGS = re.compile(r"(?is)<(script|style|iframe|object|embed|svg|math|template|noscript)\b.*?(?:</\1\s*>|\Z)")
_TAG = re.compile(r"(?s)<[!/?A-Za-z][^>]*>?")
_IMG_MD = re.compile(r"!\[([^\]]{0,500})\]\(([^)\s]*)(?:\s+\"[^\"]*\")?\)")
_REF_DEF = re.compile(r"(?m)^\s{0,3}\[[^\]]{1,200}\]:\s*\S+.*$")
_LINK_MD = re.compile(r"\[([^\]]{0,500})\]\(\s*<?([^)\s>]*)>?(?:\s+\"[^\"]*\")?\s*\)")
_BARE_URL = re.compile(r"(?i)\b(?:https?://|www\.)[^\s<>()\[\]\"']+")
_TRAIL = ".,;:!?'\""


def _source_urls(turn_sources) -> set:
    out = set()
    for s in turn_sources or []:
        u = s.get("url") if isinstance(s, dict) else s
        if isinstance(u, str) and u.startswith("https://"):
            out.add(u.strip())
    return out


def url_allowed(url: str, turn_sources=None, _urls: set | None = None) -> bool:
    """True for an https link to a data source's host, or the exact URL of a source returned in this turn."""
    if not isinstance(url, str) or not url or any(c.isspace() or ord(c) < 32 for c in url):
        return False
    urls = _urls if _urls is not None else _source_urls(turn_sources)
    try:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.username or parts.password or parts.port not in (None, 443):
            return False
    except ValueError:
        return False
    if parts.hostname in ("sec.gov", "www.sec.gov") and parts.path.lower().startswith("/archives/"):
        return url in urls
    return url in urls or (parts.hostname or "").lower() in ALLOWED_HOSTS


def sanitize_links(text, turn_sources=None) -> dict:
    """{"text": the text without raw HTML, images or unknown links, "allowed_urls": [...], "blocked_urls": [...]}."""
    if not isinstance(text, str):
        text = "" if text is None else str(text)
    urls = _source_urls(turn_sources)
    allowed, blocked = [], []

    def keep(u: str) -> bool:
        ok = url_allowed(u, _urls=urls)
        lst = allowed if ok else blocked
        if u not in lst:
            lst.append(u)
        return ok

    s = _BLOCK_TAGS.sub("", text)
    s = _TAG.sub("", s)
    s = re.sub(r"<(?=\s*[A-Za-z!/?])", "&lt;", s)

    def img(m):
        if m.group(2) and m.group(2) not in blocked:
            blocked.append(m.group(2))
        alt = m.group(1).strip()
        return f"[image removed: {alt}]" if alt else "[image removed]"
    s = _IMG_MD.sub(img, s)
    s = _REF_DEF.sub("", s)

    def link(m):
        label, u = m.group(1), m.group(2)
        return f"[{label}]({u})" if keep(u) else label
    s = _LINK_MD.sub(link, s)

    out, last = [], 0
    for m in _BARE_URL.finditer(s):
        start, end = m.start(), m.end()
        if start >= 2 and s[start - 2:start] == "](":       # the target of a link already kept
            continue
        u = m.group(0).rstrip(_TRAIL)
        end = start + len(u)
        out.append(s[last:start])
        out.append(u if keep(u) else "[link removed]")
        last = end
    out.append(s[last:])
    return {"text": "".join(out), "allowed_urls": allowed, "blocked_urls": blocked}


_SCALE = dict.fromkeys("k thousand".split(), 10**3)
_SCALE.update(dict.fromkeys("m mn mm mln million".split(), 10**6))
_SCALE.update(dict.fromkeys("b bn bln billion".split(), 10**9))
_SCALE.update(dict.fromkeys("t tn trillion".split(), 10**12))
_MONEY = r"(?:CA?|A|HK)\$|[$€£¥₹]|(?:USD|EUR|GBP|GBp|JPY|INR|BRL|IDR|CAD|AUD|CNY|TWD|CHF|KRW|HKD|MXN|ZAR)(?=\s|\d)"
_NUM_RE = re.compile(
    rf"(?<![\w.^/@#&-])(?P<sign>[-+−])?(?:US(?=\$))?(?P<cur>{_MONEY})?(?(cur)[ \t]*)(?P<inner>[-+−])?"
    r"(?P<int>\d{1,3}(?:,\d{3})+|\d+)(?P<dec>\.\d+)?(?![\d,]\d)"
    r"(?P<unit>%|[ \t]?(?i:percent|pct|bps?|billion|bln|bn|million|mln|mn|mm|thousand|trillion|tn|[x×bmkt])(?!\w))?"
    r"(?P<suffix>[ \t]+(?:GBp|GBP|EUR|USD|JPY|INR|IDR|BRL|CAD|AUD|CNY|TWD|CHF|KRW|HKD|MXN|ZAR|shares|points|barrels|vessels|cuts|banks)\b)?")
_LABELS = re.compile(r"(?i)\b(?:(?<!\.)\d+(?:st|nd|rd|th|[yds])|(?:Form|H\.R\.)\s*\d+|(?:public law|pub\. l\.)\s*\d+-\d+"
                     r"|\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\s+\d{4}|\d+[ -](?:months?|years?|days?|weeks?)|2s10s|13F(-HR)?)\b")


def extract_numbers(text, refs=()):
    if not isinstance(text, str):
        return []
    masked = _LABELS.sub(lambda m: " " * len(m[0]), _mask(text))
    out = []
    for m in _NUM_RE.finditer(masked):
        token = m["int"].replace(",", "") + (m["dec"] or "")
        v = float(token)
        unit = (m["unit"] or "").strip().lower()
        cur = m["cur"] or ""
        suffix = (m["suffix"] or "").strip()
        if m.end() not in refs and not (cur or suffix or unit or m["dec"] or "," in m["int"]) and (v <= 10 or 1900 <= v <= 2099):
            continue
        if not unit and not cur and not suffix and masked[m.end():m.end()+1].isalpha():
            continue
        kind = facts.CURRENCIES.get(cur, cur) or suffix
        if unit in ("%", "percent", "pct", "bp", "bps", "x", "×"):
            kind = "%" if unit in ("%", "percent", "pct") else "bp" if unit.startswith("bp") else "x"
        invalid = bool((suffix and (cur or kind != suffix)) or (cur and kind != facts.CURRENCIES.get(cur, cur))
                       or (m["sign"] and m["inner"]) or len(token) > 28)
        sign = m["sign"] or m["inner"]
        out.append(dict(raw=text[m.start():m.end()], start=m.start(), end=m.end(),
                        value=(-v if sign in ("-", "−") else v) if math.isfinite(v) else None,
                        unit=kind, scale=_SCALE.get(unit, 1), token=token, sign=sign, invalid=invalid,
                        ref_end=m.start("suffix") if m.start("suffix") in refs else m.end()))
    return out


def _rounds(n, item):
    # Half a printed unit. On ties round away from zero. Never round a nonzero result to a claim of zero.
    printed = Decimal(item["token"])
    value = abs(Decimal(str(n)))
    if not printed:
        return not value
    half = Decimal("0.5").scaleb(printed.as_tuple().exponent)
    return printed - half <= value < printed + half


def _compare(item, cell):
    value = Decimal(str(cell["value"])) * Decimal(str(cell["scale"])) / item["scale"]
    kind = cell["unit"].split("/")[0]
    unit = item["unit"]
    if unit == "GBp":
        value *= 100
        unit = "GBP"
    if not _rounds(value, item):
        if cell.get("issue") == "typed" and unit == "%" and _rounds(value * 100, item):
            return "typed"
        if kind == unit and any(_rounds(value.scaleb(n), item) for n in (-12, -9, -6, -3, -2, 2, 3, 6, 9, 12)):
            return "scale"
        return None
    if cell.get("issue"):
        return cell["issue"]
    if value and (value < 0) != item["negative"]:
        return "sign"
    if kind and kind != unit and not (not unit and kind in ("index", "count", "ratio", "number", "fx")):
        if kind == "index" and unit == "points":
            return ""
        if {kind, unit} == {"%", "bp"}:
            return "scale"
        return "currency" if kind.isupper() and unit.isupper() else "unit"
    return ""


def _check(item, addressed, index):
    if item["ref"] is None:
        return "Unclear", ["ambiguous"], None, []
    if not item["ref"]:
        # Legacy token-coverage diagnostics only. These cannot take part in
        # verification, and are omitted from saved and displayed answers.
        from itertools import islice
        examples = [c for c in islice(_nearby(index, item), 4) if _compare(item, c) is not None]
        return "Uncited", ["uncited"], None, examples
    cell = addressed.get(item["ref"])
    if not cell:
        return "Unclear", ["absent"], None, []
    if cell.get("issue"):
        return "Unclear", [cell["issue"]], None, [cell]
    mismatch = citations.identity(item, cell)
    why = "unit" if item["invalid"] else _compare(item, cell)
    if why is None:
        why = "amount"
    why = why or mismatch
    if why:
        return "Conflict", [why], cell, []
    return ("Calculated" if "expression" in cell else "Named"), [], cell, []


def _nearby(index, item):
    if len(item["token"]) > 28:
        return
    n = Decimal(item["token"]) * item["scale"]
    half = Decimal("0.5").scaleb(Decimal(item["token"]).as_tuple().exponent) * item["scale"]
    for power in ((0, -2, 2, -3, 3, -6, 6, -9, 9, -12, 12) if n else (0,)):
        start = bisect.bisect_left(index, ((n-half).scaleb(power),))
        end = bisect.bisect_left(index, ((n+half).scaleb(power),))
        for _, _, cell in index[start:end]:
            yield cell


def _excerpts(data):
    """A mention in prose is evidence of the text only. It cannot establish the meaning."""
    parts = [("content", data.get("content")), ("document", (data.get("document") or {}).get("text"))]
    parts.extend((f"speech:{i}", r["speech"]) for i, r in enumerate(data.get("results") or []) if isinstance(r, dict) and r.get("speech"))
    for key, prose in parts:
        for item in extract_numbers(prose):
            if item["value"] is not None:
                yield dict(id=f"{data.get('tool_call_id')}:{key}:{item['start']}", field=key,
                           value=item["value"], unit=item["unit"], scale=item["scale"], raw=item["raw"],
                           offset=item["start"], issue="excerpt")


def verify_numbers(text, tool_results, *, diagnostic=True):
    """Only calculations can enter the legacy verified list. A citation identifies a cell."""
    text = text if isinstance(text, str) else ""
    text, refs = citations.unpack(text)
    ledger, cells, addressed = facts.Ledger(), {}, {}
    for i, data in enumerate(tool_results or []):
        if not isinstance(data, dict) or data.get("error"):
            continue
        if not isinstance(data, facts.Shown):
            data = ledger.capture({"tool_call_id": f"t{i+1}", **data})
        for cell in [*data.cells, *_excerpts(data)]:
            cells[cell["id"]] = cell
            if ref := cell.get("citation"):
                addressed[ref] = cell if ref not in addressed else None
    index = [] if not diagnostic else sorted((abs(Decimal(str(c["value"]))) * Decimal(str(c["scale"])), k, c) for k, c in cells.items()
                   if diagnostic != "excerpt" or c.get("issue") == "excerpt")
    items = extract_numbers(text, refs)
    citations.bind(text, items, refs)
    figures, passed, flagged = [], [], []
    extra = last = 0
    for item in items:
        state, why, fact, candidates = _check(item, addressed, index)
        row = {k: item[k] for k in ("raw", "start", "end", "value")}
        extra += sum(ord(c) > 65535 for c in text[last:row["start"]])
        last = row["end"]
        row.update(start=row["start"]+extra, end=row["end"]+extra, state=state, why=why, fact=fact)
        if candidates and (diagnostic or item["ref"]):
            row["candidates"] = candidates
        figures.append(row)
        if state != "Named":
            (passed if state == "Calculated" else flagged).append({k: row[k] for k in ("raw", "start", "end", "value")})
    return {"text": text, "figures": figures, "verified": passed, "unverified": flagged, "checked": len(figures)}



def data_numbers(payloads):
    """Tokenization diagnostic used by page clipping tests. Never used to judge a claim."""
    return [n["value"] * n["scale"] for p in payloads for text in p.values()
            for n in extract_numbers(text) if n["value"] is not None]
