"""Post-generation checks on model prose: every figure traced to the turn's tool payloads, links limited to data sources.

verify_numbers(text, tool_results) finds the figures in a reply or brief (dates, years, filing names such as 10-K,
8-K, Exhibit 99.1 or Item 2.02, list indices, small counts and digits inside tickers are not figures) and looks each one
up among every number in the turn's tool answers and calc results as they were handed to the model (TurnContext.shown:
rows kept only in a dataset store never count until data_read shows them), allowing for scale words (bn, mn, k, %, bp, x) and
for the rounding of the printed decimals (or 0.5 % of the value). What cannot be traced is returned as unverified with
its position, so the page can flag it inline.

sanitize_links(text, turn_sources) strips raw HTML, images and frames and keeps only links to the data sources'
own hosts or to a source URL a tool returned in this turn: an injected instruction cannot smuggle a watchlist or a
question out through a link or an image URL.
"""

from __future__ import annotations

import bisect
import re
from urllib.parse import urlsplit

from composite.core.num import finite

ALLOWED_HOSTS = frozenset({
    "sec.gov", "www.sec.gov", "fred.stlouisfed.org", "finance.yahoo.com", "www.nasdaq.com", "data.bis.org",
    "www.finra.org", "cdn.finra.org", "www.eia.gov", "www.bls.gov", "www.federalreserve.gov", "home.treasury.gov",
    "www.ecb.europa.eu", "www.bankofengland.co.uk", "www.bankofcanada.ca", "portwatch.imf.org", "www.imf.org",
    "data-explorer.oecd.org", "www.cftc.gov", "www.cboe.com", "banks.data.fdic.gov", "www.ffiec.gov", "www.multpl.com",
})

REL_TOL = 0.005                 # 0.5 % of the value
MAX_SMALL_COUNT = 10            # unit-less whole numbers up to this are counts, not figures
_MAX_DATA_NUMBERS = 200_000

_SCALE = {
    "": (1.0,), "%": (1.0, 0.01), "pct": (1.0, 0.01), "percent": (1.0, 0.01),
    "bp": (1.0, 0.01, 0.0001), "bps": (1.0, 0.01, 0.0001),
    "x": (1.0,), "×": (1.0,),
    "k": (1e3, 1.0), "thousand": (1e3, 1.0),
    "m": (1e6, 1e3, 1.0), "mn": (1e6, 1e3, 1.0), "mm": (1e6, 1e3, 1.0), "mln": (1e6, 1e3, 1.0), "million": (1e6, 1e3, 1.0),
    "b": (1e9, 1e6, 1e3, 1.0), "bn": (1e9, 1e6, 1e3, 1.0), "bln": (1e9, 1e6, 1e3, 1.0), "billion": (1e9, 1e6, 1e3, 1.0),
    "t": (1e12, 1e9, 1e6, 1.0), "tn": (1e12, 1e9, 1e6, 1.0), "trillion": (1e12, 1e9, 1e6, 1.0),
}
_UNIT = r"(?P<unit>%|\s?(?:percent|pct|bps|bp|billion|bln|bn|million|mln|mn|mm|thousand|trillion|tn|[xX×]|[bBmMkKtT])(?![A-Za-z0-9]))?"
_NUM_RE = re.compile(
    r"(?<![A-Za-z0-9_.^/@#&-])(?P<sign>[-+−])?(?P<cur>[$€£¥])?(?P<int>\d{1,3}(?:,\d{3})+|\d+)(?P<dec>\.\d+)?(?![\d,]\d)"
    + _UNIT)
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


def _parse(m) -> tuple:
    """(value, decimals, unit) of one regex match."""
    digits = m.group("int").replace(",", "")
    dec = m.group("dec") or ""
    v = float(digits + dec)
    if m.group("sign") in ("-", "−"):
        v = -v
    unit = (m.group("unit") or "").strip()
    unit = unit if unit in ("%", "×") else unit.lower()
    return v, max(0, len(dec) - 1), unit


def extract_numbers(text) -> list:
    """The figures of a text: [{raw, start, end, value, decimals, unit}], dates, years, filings and counts left out."""
    if not isinstance(text, str) or not text:
        return []
    masked = _mask(text)
    out = []
    for m in _NUM_RE.finditer(masked):
        v, decimals, unit = _parse(m)
        has_group = "," in m.group("int")
        if not unit and not m.group("cur") and not decimals and not has_group:
            whole = abs(v)
            if whole <= MAX_SMALL_COUNT or 1900 <= whole <= 2099:
                continue
        out.append({"raw": text[m.start():m.end()].strip(), "start": m.start(), "end": m.end(), "value": v,
                    "decimals": decimals, "unit": unit})
    return out


def _walk(obj, out: list, depth: int = 0) -> None:
    if len(out) > _MAX_DATA_NUMBERS or depth > 40:
        return
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        f = finite(obj)
        if f is not None:
            out.append(abs(f))
        return
    if isinstance(obj, str):
        if len(obj) > 20_000:
            obj = obj[:20_000]
        masked = obj
        for rx in (_URL_RE, *_DATE_RES):
            masked = rx.sub(lambda m: " " * (m.end() - m.start()), masked)
        for m in _NUM_RE.finditer(masked):
            v, _dec, unit = _parse(m)
            out.append(abs(v))
            for mult in _SCALE.get(unit, (1.0,))[:1]:
                if mult != 1.0:
                    out.append(abs(v) * mult)
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("sources", "url", "document_url", "tool_call_id"):
                continue
            _walk(v, out, depth + 1)
        return
    if isinstance(obj, (list, tuple)):
        for v in obj:
            _walk(v, out, depth + 1)


def data_numbers(tool_results) -> list:
    """Every number in the turn's tool answers, as sorted absolute values."""
    out: list = []
    _walk(list(tool_results or []), out)
    return sorted(set(out))


def _found(pool: list, value: float, tol: float) -> bool:
    i = bisect.bisect_left(pool, value - tol)
    return i < len(pool) and pool[i] <= value + tol


def _matches(item: dict, pool: list) -> bool:
    v = abs(item["value"])
    half_ulp = 0.5 * 10 ** (-item["decimals"])
    for mult in _SCALE.get(item["unit"], (1.0,)):
        c = v * mult
        tol = max(REL_TOL * c, half_ulp * mult) * (1 + 1e-9)
        if _found(pool, c, tol):
            return True
    return False


def verify_numbers(text, tool_results) -> dict:
    """{"verified": [...], "unverified": [{raw, start, end, value}], "checked": n} for the figures of `text`."""
    pool = data_numbers(tool_results)
    verified, unverified = [], []
    for item in extract_numbers(text):
        row = {k: item[k] for k in ("raw", "start", "end", "value")}
        (verified if _matches(item, pool) else unverified).append(row)
    return {"verified": verified, "unverified": unverified, "checked": len(verified) + len(unverified)}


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
    if url in urls:
        return True
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if parts.scheme != "https" or parts.username or parts.password or parts.port not in (None, 443):
        return False
    return (parts.hostname or "").lower() in ALLOWED_HOSTS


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

