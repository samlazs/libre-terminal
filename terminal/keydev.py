"""Key developments (/x/key_developments): a company's SEC Form 8-K current reports as a feed of material events.

Each 8-K lists the items it reports under ("2.02, 9.01"). The item codes are decoded with the names of Form 8-K's own
item list (SEC Form 8-K, General Instructions B and the item captions), and every filing gets a severity tag:
  Alert   = items that usually move the stock on their own: bankruptcy, a cybersecurity incident, restructuring or an
            impairment, a delisting notice, an auditor change, non-reliance on past financial statements, a change in control;
  Major   = material agreements (entered or ended), an acquisition or disposition completed, earnings, officer or director
            changes, a shareholder vote;
  Routine = everything else (Reg FD presentations, other events, exhibits, charter amendments...).
A filing takes the highest severity of its items. Item 9.01 (financial statements and exhibits) accompanies most
filings, so it is named only when it is the filing's only item. An item code outside the list stays visible as
"Item X.XX". U.S. SEC filers only: a listing elsewhere answers not_covered before anything is fetched.

Foreign companies report on Form 6-K, which has no items: headline_6k() reads what the report itself says it holds (the news uses it).
"""

import datetime as dt
import re

import composite as C

ITEMS = {
    "1.01": "Material Agreement", "1.02": "Agreement Termination", "1.03": "Bankruptcy / Receivership", "1.04": "Mine Safety",
    "1.05": "Cybersecurity Incident",
    "2.01": "Acquisition / Disposition", "2.02": "Earnings / Results", "2.03": "Financial Obligation", "2.04": "Triggering Events",
    "2.05": "Restructuring / Exit", "2.06": "Material Impairment",
    "3.01": "Delisting / Listing Notice", "3.02": "Unregistered Equity Sales", "3.03": "Shareholder Rights Change",
    "4.01": "Auditor Change", "4.02": "Non-Reliance on Financials",
    "5.01": "Change in Control", "5.02": "Officer / Director Change", "5.03": "Charter / Bylaws Amendment", "5.04": "Trading Suspension",
    "5.05": "Code of Ethics", "5.07": "Shareholder Vote",
    "7.01": "Reg FD / Presentation", "8.01": "Other Material Event", "9.01": "Exhibits",
}
ALERT = frozenset({"1.03", "1.05", "2.05", "2.06", "3.01", "4.01", "4.02", "5.01"})
MAJOR = frozenset({"1.01", "1.02", "2.01", "2.02", "5.02", "5.07"})
SEVERITIES = ("Alert", "Major", "Routine")
CATEGORIES = {
    "all": ("All", None),
    "alert": ("Alerts", ALERT),
    "leadership": ("Leadership", frozenset({"5.02", "5.01"})),
    "deals": ("Deals", frozenset({"1.01", "1.02", "2.01"})),
    "earnings": ("Earnings", frozenset({"2.02"})),
    "regfd": ("Reg FD", frozenset({"7.01"})),
}
CATEGORY_OPTIONS = [{"label": label, "value": k} for k, (label, _) in CATEGORIES.items()]
FETCH_LIMIT = 60
TTL_S = 30 * 60
_CODE = re.compile(r"\b(\d{1,2}\.\d{2})\b")


def edgar_url(sym):
    return f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={sym}&type=8-K&dateb=&owner=include&count=40"


def source(sym):
    return C.src("SEC EDGAR", f"{sym} Form 8-K filings (current reports), item codes decoded", edgar_url(sym))


def static_sources(name=None, p=None):
    sym = (C._syms((p or {}).get("symbol") or "AAPL", 1) or ["AAPL"])[0]
    return [source(sym)]


def parse_items(raw) -> list:
    """Item codes of one filing, in the order filed, each once: "2.02,9.01" / "Item 2.02; Item 9.01" -> ["2.02", "9.01"]."""
    vals = raw if isinstance(raw, (list, tuple)) else [raw]
    out = []
    for v in vals:
        for code in _CODE.findall(str(v or "")):
            major, minor = code.split(".")
            code = f"{int(major)}.{minor}"
            if code not in out:
                out.append(code)
    return out


def event_label(items) -> str:
    """The filing's event: its items' names joined; 9.01 (exhibits) only when it is the only item."""
    shown = [i for i in items if i != "9.01"] or list(items)
    return "; ".join(ITEMS.get(i, f"Item {i}") for i in shown) or "Current report"


def severity(items) -> str:
    s = set(items)
    return "Alert" if s & ALERT else "Major" if s & MAJOR else "Routine"


_DOC = re.compile(r"(https://www\.sec\.gov/Archives/edgar/data/\d{1,10}/\d{18}/)[A-Za-z0-9_][\w.-]*\.(?:html?|pdf|txt)", re.ASCII)


def exhibit(url):
    """Look up on demand, never issue hundreds of SEC requests for a review."""
    match = _DOC.fullmatch(url)
    if not match:
        raise C.CompositeError("Invalid filing document.", kind="input")
    docs = C._filing_documents(url)
    if not docs:                          # a filing always has its primary document: the lookup itself failed
        raise C.CompositeError("SEC EDGAR did not list this filing's documents.", kind="upstream")
    docs = [d for d in docs
            if (d.get("url") or "").startswith(match[1]) and _DOC.fullmatch(d["url"])]
    doc = C.release_exhibit(docs, url)
    return {"url": doc["url"], "type": doc["type"]} if doc else {"url": None, "type": None}


# ---------------------------------------------------------------- Form 6-K: no item codes, only what the document says
_FRONT_6K = re.compile(r"(?i)address of (?:registrant.s )?principal|indicate by check ?mark|\bform 40-F\b|submitting the form 6-K|rule 12g3-2|^yes\b.*\bno\b")
_NOISE_6K = re.compile(r"(?i)^(?:form 6-K|\(?registrant\)?|signatures?|exhibits?(?: no\.?| index)?|index to exhibits|explanatory note|description(?: of exhibit)?|by:?|name:?.*|title:.*|title|date\b.*|/s/.*|\(signature\)|"
                       r"list of materials|documents attached.*|documents included.*|material contained.*)$|incorporated by reference|forward-looking statement|pursuant to the requirements|registration statement|file number assigned|"
                       r"regulation S-T|information contained in this|copy of which is|^issued:|^(?:CNPJ|NIRE)\b|tables? of contents?$|^(?:and|or|of|in|to|for|with|as|which|the|by)\s(?-i:[a-z])|"
                       r"^(?:[\w&.,()'\u2019-]+ ){0,5}(?:limited|ltd|inc|corp|corporation|company|plc|n\.?v|s\.?a|s\.?e|a\.?g)\.?$")
_LISTS_6K = re.compile(r"(?i)^(?:documents attached hereto|material contained in this report|index to exhibits)\b")
_EXHIBIT_6K = re.compile(r"(?i)^(?:\([a-z]\)\s*)?(?:exhibit\s*)?(?:no\.?\s*)?99(?:\.\d{1,2})?(?![\d.]*\s*%)\s*[.:\u2013\u2014-]?\s*(.*)$")
_SIGNER = re.compile(r"(?i)\b(?:officer|president|secretary|director|manager|counsel|chairman|treasurer|division|controller|head of|representative)\b")


def _words(ln):
    return len(re.findall(r"[^\W\d_]{2,}", ln))


def _whole(ln, more):
    """A title that goes on in the next line: an open quotation, or a last word that cannot end it."""
    return f"{ln} {more}" if more and (ln.count("\u201c") > ln.count("\u201d") or re.search(r"(?i)\b(?:and|or|of|in|the|a|to|for|with|on|by)$", ln)) else ln


def _tidy_6k(text):
    s = re.sub(r"\s+", " ", text).strip()
    s = re.sub(r"(?i)^(?:\d{1,2}[.)] |enclosures?: ?)(?:\(i\) ?)?", "", s)
    s = re.sub(r"(?i)^(?:an? )?(?:english )?translation of (?:an? |the )?(?:press release(?: dated [A-Z][a-z]+ \d{1,2}, \d{4},?)? (?:with respect to|regarding|entitled) )?(?:the |an? )?", "", s)
    quoted = re.search(r"(?i)\b(?:entitled|titled|headed|regarding)(?: of)?:? ?[\"\u201c\u2018'](.{8,})", s) or re.match(r"[\"\u201c](.{8,})", s)
    if quoted:
        s = re.split(r"[\"\u201d]|\u2019(?=\W*$|,? dated)", quoted[1])[0]
    told = re.sub(r"(?i)^(?:an? )?(?:news|press|media) release(?:,? dated (?:[a-z]+ \d{1,2}|\d{1,2} [a-z]+),? \d{4})?[\s,:\u2013\u2014-]*(?:announcing )?", "", s)
    s = told if _words(told) >= 3 else s
    s = re.sub(r"(?i),? dated (?:[a-z]+ \d{1,2}|\d{1,2} [a-z]+),? \d{4}$", "", s) if _words(s) > 4 else s
    s = s.strip(" .;,\"\u201c\u201d\u2018")
    s = s[:1].upper() + s[1:] if re.match(r"(?:the|an?|its)\b", s) else s
    return (s[:157].rsplit(" ", 1)[0].rstrip(" ,;") + "...") if len(s) > 160 else s


def headline_6k(raw):
    """What a Form 6-K says it holds, in its own words: its first exhibit, else the heading of the report, else the heading of the text attached after
    the signature. None when it names nothing. raw: the primary document's bytes."""
    from composite.equity.offerings import cover_lines
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in cover_lines(raw)]
    front = [i for i, ln in enumerate(lines[:70]) if _FRONT_6K.search(ln)]
    if not front:                                            # not the form's front page: nothing is guessed from it
        return None
    body = [ln for ln in lines[front[-1] + 1:] if ln]
    end = next((i for i, ln in enumerate(body) if re.match(r"(?i)signatures?\b", ln)), len(body))
    signed = next((i for i, ln in enumerate(body) if ln.startswith("/s/")), end)
    usable = lambda ln: _words(ln) >= 3 and not _NOISE_6K.search(ln)                     # noqa: E731
    for part, attached in ((body[:end], False), (body[signed:], True)):
        for i, ln in enumerate(part[:40]):
            listed = _LISTS_6K.match(ln)
            m = None if listed else _EXHIBIT_6K.match(ln)
            if m and usable(m[1]):
                return _tidy_6k(_whole(m[1], part[i + 1] if i + 1 < len(part) else ""))
            if listed or (m and not m[1].strip()):
                after = next((j for j in range(i + 1, min(i + 4, len(part))) if usable(part[j])), None)
                if after:
                    return _tidy_6k(_whole(part[after], part[after + 1] if after + 1 < len(part) else ""))
        for i, ln in enumerate(part[:25]):
            if not usable(ln) or _words(ln) < 4 or (attached and i < 12 and len(ln) < 90 and _SIGNER.search(ln)):
                continue
            more = part[i + 1] if i + 1 < len(part) else ""
            if _whole(ln, more) != ln:
                ln = _whole(ln, more)
            elif len(ln) < 120 and ln[-1] not in ".:" and 2 <= _words(more) and len(more) < 60 and not re.search(r"[\d.:]", more) and not _NOISE_6K.search(more):
                ln += " " + more                             # a heading on two lines
            return _tidy_6k(ln)
    return None


def filed_6k(r):
    """The headline of one Form 6-K (OpenBB SEC filings row): from its document, kept by accession number; else EDGAR's own description of it."""
    url = str(r.get("report_url") or "")
    said = None
    if _DOC.fullmatch(url) and not url.endswith(".pdf"):
        from composite.equity import sec_events
        said = C.cached(("form_6k", r.get("accession_number") or url), 86400, lambda: headline_6k(sec_events._get(url, parse="bytes")) or "")
    desc = str(r.get("primary_doc_description") or "").strip()
    return said or (None if re.fullmatch(r"(?i)(?:(?:form|current report) ?)?6-?K(?:/A)?|report of foreign (?:private )?issuer.*|", desc) else _tidy_6k(desc)) or None


def decode(r) -> dict:
    """One filing (OpenBB SEC filings row) as a feed row."""
    items = parse_items(r.get("items"))
    return {
        "filing_date": str(r.get("filing_date") or "")[:10] or None,
        "event": event_label(items),
        "severity": severity(items),
        "items": ", ".join(items),
        "report_date": str(r.get("report_date") or "")[:10] or None,
        "form": str(r.get("report_type") or r.get("form_type") or "8-K"),
        "description": str(r.get("primary_doc_description") or r.get("description") or "").strip(),
        **({"exhibit": "Find exhibit 99", "primary_url": r["report_url"]}
           if set(items) & {"2.02", "7.01"} and _DOC.fullmatch(r.get("report_url") or "") else {}),
        "document_url": r.get("filing_detail_url") or r.get("report_url") or "",
        "accepted_date": str(r.get("accepted_date") or "") or None,
    }


def feed(raw_rows, category="all", limit=25) -> list:
    """Decoded 8-K rows for one category, newest first, at most `limit`."""
    want = CATEGORIES[category][1]
    rows = []
    for r in raw_rows or []:
        form = str(r.get("report_type") or r.get("form_type") or "8-K").upper()
        if not form.startswith("8-K"):
            continue
        row = decode(r)
        if not row["filing_date"]:
            continue
        if want is not None and not (set(parse_items(r.get("items"))) & want):
            continue
        rows.append(row)
    rows.sort(key=lambda x: (x["filing_date"], x["accepted_date"] or ""), reverse=True)
    return rows[:limit]


# A private review must see every returned filing, including amendments. Never infer
# completeness from the public card's filtered, cached, 25-row display.
REVIEW_LIMIT = 500


def review_filings(symbol, since=None):
    """One fresh issuer read. Neither the list nor its previous review is available here."""
    sym = symbol.strip().upper()
    if not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,14}", sym):
        raise C.CompositeError("Enter one U.S. SEC ticker.", kind="input")
    C.us_only(sym, "SEC EDGAR 8-K review")
    if since is not None:
        since_s = str(since).strip()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", since_s):
            raise C.CompositeError("Use YYYY-MM-DD for review start date.", kind="input")
        try:
            anchor = dt.date.fromisoformat(since_s)
        except ValueError:
            raise C.CompositeError("Use YYYY-MM-DD for review start date.", kind="input") from None
        start_date = (anchor - dt.timedelta(days=7)).isoformat()
    else:
        start_date = (dt.date.today() - dt.timedelta(days=365)).isoformat()
    answer = C.api_full(C.V5, "equity/fundamental/filings", symbol=sym, form_type="8-K", provider="sec",
                        start_date=start_date, limit=REVIEW_LIMIT)
    raw = answer.get("results")
    if (not isinstance(raw, list) or answer.get("error") or any(not isinstance(r, dict) for r in raw)
            or (not raw and since is None)):
        raise C.CompositeError("No verifiable 8-K response.", kind="upstream")
    rows = feed(raw, limit=REVIEW_LIMIT)
    complete = len(rows) == len(raw) < REVIEW_LIMIT
    for meta in (answer, answer.get("extra"), answer.get("metadata")):
        if not isinstance(meta, dict):
            continue
        if (any(meta.get(k) for k in ("truncated", "capped", "partial", "has_more", "error", "warnings"))
                or meta.get("status", "ok") != "ok" or meta.get("total", len(raw)) != len(raw)):
            complete = False
    for row in rows:
        try:
            dt.date.fromisoformat(row["filing_date"])
            if row["accepted_date"]:
                dt.datetime.fromisoformat(row["accepted_date"].replace("Z", "+00:00"))
        except ValueError:
            complete = False
    return {"symbol": sym, "results": rows, "complete": complete, "total": len(raw)}


def key_developments(symbol="AAPL", category="all", limit=25, **_):
    """A company's material events from its SEC 8-K filings, decoded and tagged by severity, newest first."""
    cat = str(category or "all").strip().lower()
    if cat not in CATEGORIES:
        raise C.CompositeError(f"Choose a category: {', '.join(CATEGORIES)} (got '{category}').", kind="input")
    sym = (C._syms(symbol, 1) or [""])[0]
    if not sym:
        raise C.CompositeError("Enter a ticker (U.S. SEC filer).", kind="input")
    C.us_only(sym, "SEC EDGAR 8-K key developments")
    n = C.num(limit)
    n = int(min(max(n, 1), FETCH_LIMIT)) if n is not None else 25

    def run():
        return C.api(C.V5, "equity/fundamental/filings", symbol=sym, form_type="8-K", provider="sec", limit=FETCH_LIMIT) or []
    raw = C.cached_disk("keydev_" + re.sub(r"[^A-Za-z0-9]+", "_", sym), TTL_S, run)
    rows = feed(raw, cat, n)
    out = {"results": rows, "sources": [source(sym)],
           "convention": "Severity: Alert = bankruptcy, cyber incident, restructuring, impairment, delisting notice, auditor change, "
                         "non-reliance, change in control; Major = agreements, deals, earnings, officers/directors, shareholder vote."}
    newest = C.newest_date([r["filing_date"] for r in rows])
    if newest:
        out["as_of"] = newest
    else:
        what = "8-K filings" if cat == "all" else f"8-K filings in the {CATEGORIES[cat][0]} category"
        out["as_of_na"] = f"No matching {what} found among {sym}'s latest {FETCH_LIMIT} SEC 8-K filings."
    return out
