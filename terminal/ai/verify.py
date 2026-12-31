"""Check financial claims against the cells a turn showed. Offsets count UTF-16 code units."""

from __future__ import annotations

import bisect
import math
import re
from decimal import Decimal
from urllib.parse import urlsplit

from . import facts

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
_MONEY = r"[$€£¥₹]|(?:USD|EUR|GBP|GBp|JPY|INR|BRL|IDR|CAD|AUD|CNY|TWD|CHF|KRW|HKD|MXN|ZAR)(?=\s|\d)"
_NUM_RE = re.compile(
    rf"(?<![\w.^/@#&-])(?P<sign>[-+−])?(?P<cur>{_MONEY})?(?(cur)[ \t]*)(?P<inner>[-+−])?"
    r"(?P<int>\d{1,3}(?:,\d{3})+|\d+)(?P<dec>\.\d+)?(?![\d,]\d)"
    r"(?P<unit>%|[ \t]?(?i:percent|pct|bps?|billion|bln|bn|million|mln|mn|mm|thousand|trillion|tn|[x×bmkt])(?!\w))?"
    r"(?P<suffix>[ \t]+(?:GBp|GBP|EUR|USD|JPY|INR|IDR|BRL|shares|points|barrels|vessels|cuts|banks)\b)?")
_LABELS = re.compile(r"(?i)\b(?:(?<!\.)\d+(?:st|nd|rd|th|[yds])|(?:Form|H\.R\.)\s*\d+|(?:public law|pub\. l\.)\s*\d+-\d+"
                     r"|\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\s+\d{4}|2s10s|13F(-HR)?)\b")
_NEG = re.compile(r"\b(loss|decline|fell|down|decreased|dropped|negative|cut|cuts)\b", re.I)
_POS = re.compile(r"\b(profit|positive|gain|rose|up|earned)\b", re.I)
_PERIOD = re.compile(r"\b(?:Q[1-4]\s+FY\d{4}|FY\d{4}|LTM|YTD|\d{4}-\d\d(?:-\d\d)?|today|current)\b", re.I)
_SEP = re.compile(r"[;\n]|(?<=\.)\s+")
_GOOD = ("Matched to source", "Calculated")


def extract_numbers(text):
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
        if not (cur or suffix or unit or m["dec"] or "," in m["int"]) and (v <= 10 or 1900 <= v <= 2099):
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
                        unit=kind, scale=_SCALE.get(unit, 1), token=token, sign=sign, invalid=invalid))
    return out


def _claims(text, figures):
    """Only a single complete claim may earn a match. Never inherit a subject across clauses."""
    start = i = 0
    for sep in _SEP.finditer(text + "\n"):
        end = sep.start()
        first = i
        while i < len(figures) and figures[i]["start"] < end:
            i += 1
        for item in figures[first:i]:
            before = text[start:item["start"]].strip().strip("*").strip()
            after = text[item["end"]:end].strip().strip(".*").strip()
            parens = before.endswith("(") and after.startswith(")")
            if parens:
                before, after = before[:-1].rstrip(), after[1:].strip()
            neg, pos = item["unit"] != "cuts" and bool(_NEG.search(before)), bool(_POS.search(before))
            item["per_share"] = after == "per share"
            item["negative"] = parens or neg or item["sign"] in ("-", "−")
            if (item["negative"] and (pos or item["sign"] == "+")) or i - first > 1:
                item["invalid"] = True
            if after and re.fullmatch(r"in FY\d{4}", after, re.I):
                before, after = before + " " + after[3:], ""
            if after not in ("", "per share"):
                item["invalid"] = True
            item["claim"] = " ".join(before.replace("**", "").split()).strip(": =")
        start = sep.end()


def _words(s):
    return " ".join(str(s or "").replace("_", " ").casefold().split())


def _identity(item, f):
    """Return a specific disagreement or an incomplete reading. Consume *all* claim words."""
    if f.get("issue"):
        return f["issue"]
    claim = _words(item["claim"])
    entity = _words(f["entity"])
    period = _words(f["period"])
    if not entity or not period or not f["unit"] or item["invalid"]:
        return "identity"
    if not claim.startswith(entity + " "):
        if claim and _PERIOD.search(claim) and not _PERIOD.match(claim):
            return "entity"
        return "identity"
    body = claim[len(entity):].strip()
    if not body.startswith(period + " "):
        return "period" if _PERIOD.search(body) else "identity"
    body = re.sub(r"\s+(?:is|was|of|at)$", "", body[len(period):].strip())
    label = _words(f["label"])
    if body in ("loss", "net loss") and not f["scope"]:
        return "identity"
    basis = _words(f["basis"]).replace("-", " ")
    if basis in ("ytd", "year to date") and "ytd" not in period:
        return "period"
    if re.fullmatch(r"fy\d{4}", period) and basis in ("quarter", "quarterly", "interim", "nine months", "six months",
                                                      "three months", "3m", "6m", "9m", "ltm", "ttm"):
        return "period"
    if f["scope"] in ("attributable", "consolidated") and label in ("netincomeloss", "profitloss", "net income"):
        scope = "attributable" if "attributable to" in body else "consolidated" if "including noncontrolling interests" in body else ""
        if not scope:
            return "identity"
        if scope != f["scope"]:
            return "scope"
        names = {entity, _words(f["context"].get("name"))} - {""}
        if entity == "intc":
            names.add("intel")
        if scope == "attributable" and not any(body.endswith("attributable to " + n) for n in names):
            return "entity"
        body = re.sub(r" (?:attributable to .+|including noncontrolling interests)$", "", body)
        label = "net income"
    if "eps" in label or "earnings per share" in label:
        if f["basis"] not in ("basic", "diluted"):
            return "identity"
        if not re.search(r"\b(basic|diluted)\b", body):
            return "identity"
        if label in ("eps", "earnings per share"):
            label = f["basis"] + " eps"
        label = label.replace("earnings per share", "eps")
    if body in ("net loss", "loss"):
        body = "net income"
    if item["per_share"] and not (f["unit"].endswith("/share") or label == "price"):
        return "unit"
    if body != label:
        return "metric"
    if f["stale"] and period in ("today", "current"):
        return "period"
    return ""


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
        if not unit:
            return "identity"
        if {kind, unit} == {"%", "bp"}:
            return "scale"
        return "currency" if kind.isupper() and unit.isupper() else "unit"
    return _identity(item, cell)


def _check(item, cells):
    choices = {}
    for cell in cells:
        why = _compare(item, cell)
        if why is not None:
            choices.setdefault(why, []).append(cell)
    if item["invalid"]:
        return "Unclear", ["context"], None, [c for group in choices.values() for c in group][:4]
    if not choices:
        return "Not found", ["absent"], None, []
    exact = choices.get("", [])
    if len(exact) == 1 and not any(k in choices for k in ("typed", "formula", "identity", "transformation")):
        f = exact[0]
        return ("Calculated" if "expression" in f else "Matched to source"), [], f, []
    reasons = sorted(choices, key=lambda x: x == "scale")
    why = reasons[0] if len(reasons) == 1 else "ambiguous"
    if why in ("scope", "period", "entity", "metric", "unit", "currency", "scale", "sign"):
        return "Conflict", [why], choices[why][0] if len(choices[why]) == 1 else None, []
    return "Unclear", [why or "ambiguous"], None, [c for group in choices.values() for c in group][:4]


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


def verify_numbers(text, tool_results):
    """Five states for new consumers. Old clients get only positive rows in the legacy positive list."""
    text = text if isinstance(text, str) else ""
    ledger, cells = facts.Ledger(), {}
    for i, data in enumerate(tool_results or []):
        if not isinstance(data, dict) or data.get("error"):
            continue
        if not isinstance(data, facts.Shown):
            data = ledger.capture({"tool_call_id": f"t{i+1}", **data})
        for cell in [*data.cells, *_excerpts(data)]:
            cells[cell["id"]] = cell
    index = sorted((abs(Decimal(str(c["value"]))) * Decimal(str(c["scale"])), k, c) for k, c in cells.items())
    items = extract_numbers(text)
    _claims(text, items)
    figures, passed, flagged = [], [], []
    extra = last = 0
    for item in items:
        state, why, fact, candidates = _check(item, _nearby(index, item))
        row = {k: item[k] for k in ("raw", "start", "end", "value")}
        extra += sum(ord(c) > 65535 for c in text[last:row["start"]])
        last = row["end"]
        row.update(start=row["start"]+extra, end=row["end"]+extra, state=state, why=why, fact=fact)
        if candidates:
            row["candidates"] = candidates
        figures.append(row)
        (passed if state in _GOOD else flagged).append({k: row[k] for k in ("raw", "start", "end", "value")})
    return {"figures": figures, "verified": passed, "unverified": flagged, "checked": len(figures)}



def data_numbers(payloads):
    """Tokenization diagnostic used by page clipping tests. Never used to judge a claim."""
    return [n["value"] * n["scale"] for p in payloads for text in p.values()
            for n in extract_numbers(text) if n["value"] is not None]
