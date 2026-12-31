"""A company's filings with the SEC and the words of one of them: the list and the reader of Company > Filings and of SEC Filings > Search & Read.

/x/filings   What a company filed, newest first, each in plain words, from its EDGAR submissions list. Without a choice: reports and news,
             that is everything but insiders' trades, prospectuses of single notes and other papers of a sale. A listing outside the U.S. is
             read as the company of the same name at the SEC (RY.TO is RY, 7203.T is Toyota Motor); one that is not there gets a plain sentence.
/x/filing    One filing: its documents, its sections (from its own table of contents, filing_text.py) and the words of one section. Without
             an address: the newest annual or quarterly report. An 8-K or 6-K whose own page only names its exhibit opens at that exhibit.
             find counts the words asked for in every section.

A document is fetched once and kept for the next section; a filing never changes. Sources: data.sec.gov and www.sec.gov, no key.
"""

from __future__ import annotations

import contextvars
import datetime as dt
import html
import re
import urllib.parse
from concurrent import futures

import composite as C

from .filing_text import _plain, document
from .sec_events import ARCHIVES, _get, _since, cik_for, filing_url

SHOW = {"news": "Reports and news", "annual": "Annual", "quarterly": "Quarterly", "current": "News", "proxy": "Votes", "owners": "Large holders", "insiders": "Insiders", "offers": "Prospectuses", "all": "All"}
SHOW_OPTIONS = [{"label": v, "value": k} for k, v in SHOW.items()]
GROUPS = (("annual", re.compile(r"^(?:10-K|10-KT|10-K405|10-KSB|10KSB|20-F|20FR|40-F|ARS|11-K|NT 10-K|NT 20-F)")), ("quarterly", re.compile(r"^(?:10-Q|10-QT|10-QSB|10QSB|NT 10-Q)")),
          ("current", re.compile(r"^(?:8-K|6-K)")), ("proxy", re.compile(r"^(?:DEF|PRE|DFAN|DEFA|PX14)")),
          ("owners", re.compile(r"^(?:SC 13|SCHEDULE 13|13F|SC TO|SC 14D|SC14D)")), ("insiders", re.compile(r"^(?:[345]|144)(?:/A)?$")),
          ("offers", re.compile(r"^(?:424|FWP|S-|F-|8-A|DRS|ABS|POS|EFFECT|D(?:/A)?$|25|15-|15F|305B|T-3|RW|CERT)")))
QUIET = ("insiders", "offers", "owners")                    # not among the reports and news
WORDS = {"10-K": "Annual report", "10-KT": "Annual report, changed year end", "10-K405": "Annual report", "10-KSB": "Annual report", "20-F": "Annual report", "40-F": "Annual report",
         "ARS": "Annual report to shareholders", "11-K": "Report of an employee share plan", "NT 10-K": "Annual report will be late", "NT 20-F": "Annual report will be late",
         "NT 10-Q": "Quarterly report will be late", "10-Q": "Quarterly report", "10-QT": "Quarterly report, changed year end", "10-QSB": "Quarterly report", "6-K": "News and reports from abroad",
         "DEF 14A": "Shareholder meeting: votes, directors, pay", "PRE 14A": "Shareholder meeting, draft", "DEFA14A": "Shareholder meeting, more material", "DEFM14A": "Vote on a merger",
         "PX14A6G": "A shareholder's letter on a vote", "SD": "Conflict minerals, payments to governments", "3": "First report of an insider's shares", "4": "Insider trade", "5": "Insider trades, yearly report",
         "144": "Insider intends to sell", "SC 13G": "Holder of over 5%, passive", "SCHEDULE 13G": "Holder of over 5%, passive", "SC 13D": "Holder of over 5%, active", "SCHEDULE 13D": "Holder of over 5%, active",
         "13F-HR": "Shares it holds as a manager", "SC TO-T": "Tender offer", "SC TO-I": "Tender offer for its own shares", "SC 14D9": "The board's answer to a tender offer",
         "FWP": "Terms of an offer", "S-8": "Shares for employees", "S-1": "Registration of an offer", "F-1": "Registration of an offer", "S-3": "Registration for later offers", "F-3": "Registration for later offers",
         "S-3ASR": "Registration for later offers", "F-3ASR": "Registration for later offers", "S-4": "Registration for a merger", "F-4": "Registration for a merger", "8-A12B": "Securities to be listed",
         "425": "Merger news", "CORRESP": "Letter to the SEC", "UPLOAD": "Letter from the SEC", "25": "End of a listing", "25-NSE": "End of a listing", "IRANNOTICE": "Notice on business with Iran",
         "N-30D": "Report to the fund's holders", "N-CSR": "Annual report of the fund", "N-CSRS": "Half-year report of the fund", "NPORT-P": "What the fund holds", "24F-2NT": "Fund shares sold",
         "497": "Prospectus of the fund", "497K": "Prospectus of the fund, summary", "485BPOS": "Prospectus of the fund", "N-CEN": "Yearly facts on the fund", "N-PX": "How the fund voted"}
EXHIBITS = {"1": "Underwriting agreement", "2": "Merger agreement", "3": "Charter or bylaws", "4": "Terms of its securities", "5": "Legal opinion", "8": "Opinion on tax", "10": "Contract", "13": "Report to shareholders",
            "16": "Letter of the former auditor", "19": "Insider trading policy", "21": "Subsidiaries", "22": "Guarantors", "23": "Consent of the auditor", "24": "Power of attorney", "31": "Officer's certification",
            "32": "Officer's certification", "95": "Mine safety", "97": "Pay-back policy", "99": "Press release or other news"}
EXHIBITS_20F = {"1": "Charter or bylaws", "2": "Rights of its securities", "4": "Contract", "8": "Subsidiaries", "11": "Code of ethics", "12": "Officer's certification", "13": "Officer's certification", "15": "Consents and more",
                "17": "Guarantors", "19": "Insider trading policy", "97": "Pay-back policy", "99": "More material"}
MAIN = re.compile(r"^(?:10-KT?|10-K405|10-KSB|10-QT?|10-QSB|20-F|40-F)$")
YEARS_BACK = {"annual": 12, "quarterly": 5, "current": 3, "proxy": 8}
LIMIT = 400
KEEP_DOC_S = 3600.0
# the parts most asked for, by the words of their headings: the first pattern with a section of more than a reference counts
QUICK = (("mda", "Results explained", (r"\bitem [27]\W+(?:the )?management", r"management.s discussion|operating and financial review", r"executive overview|consolidated financial performance|results of operations|operating results|financial review|^financial performance|^overview and outlook")),
         ("risk", "Risk factors", (r"risk factors", r"^(?:\d[\d.]*\s*)?(?:principal |key |main |top and emerging )?risks\b")),
         ("business", "Business", (r"\bitem 1\W+(?:description of )?business|\bitem 4\W+information on", r"^(?:our )?(?:business|company)$|business overview|about us", r"^overview$")),
         ("legal", "Legal proceedings", (r"legal proceedings", r"litigation|contingencies")),
         ("figures", "Financial statements", (r"consolidated (?:balance sheets?|statements? of (?:financial position|income|operations|earnings))(?!.*(?:analysis|discussion))", r"financial statements")))
STUB = 1200                                                 # characters: "see page 47" and no more


# ------------------------------------------------------------------ who files
def _plain_name(name):
    import news_entities
    n = re.sub(r"\s*/.*$|[\\].*$", "", str(name or ""))
    n = (news_entities.aliases_from_name(n.title() if n.isupper() else n) or [n])[0]
    return re.sub(r"[^a-z0-9]", "", news_entities.fold(n).casefold())


def _names():
    """{plain name: [CIK, ticker, name]} of every company in the SEC's list; a name two companies share is left out."""
    def run():
        got, out, twice = _get("https://www.sec.gov/files/company_tickers.json", parse="json") or {}, {}, set()
        for v in got.values() if isinstance(got, dict) else ():
            key, cik = _plain_name(v.get("title")), str(v.get("cik_str") or "").zfill(10)
            if not key:
                continue
            if key in out and out[key][0] != cik:
                twice.add(key)
            out.setdefault(key, [cik, str(v.get("ticker") or ""), str(v.get("title") or "")])
        return {k: v for k, v in out.items() if k not in twice}
    return C.cached_disk("sec_company_by_name", 7 * 86400, run)


def _filer(sym):
    """(CIK, note) of the company behind a symbol; (None, the reason) when it does not file."""
    home = re.search(r"\.[A-Z]{1,3}$", sym) and not re.fullmatch(r"[A-Z]+\.[ABCUW]", sym)
    if not home:
        cik = cik_for(sym)
        return (cik, None) if cik else (None, f"{sym} is not in the SEC's list of companies. Funds, indices, currencies and most companies outside the U.S. do not file with it.")
    import news_lists
    name = news_lists._name(sym)
    if not name:
        return None, f"The name behind {sym} did not come just now, so its filings cannot be looked up."
    hit = _names().get(_plain_name(name))
    if not hit:
        return None, f"{name} does not file with the SEC. Its reports are on its own site and with the regulator at home."
    return hit[0], f"{sym} is read as {_said(hit[2])}, which files with the SEC" + (f" as {hit[1]}." if hit[1] else ".")


def _said(name):
    """A name in capitals as people write it: 'ROYAL BANK OF CANADA' -> 'Royal Bank of Canada', 'SAP SE' stays."""
    name = re.sub(r"\s*/.*$", "", str(name or "")).strip()
    if not name.isupper():
        return name
    def word(m):
        w = m.group()
        return w.lower() if w in ("OF", "AND", "THE", "FOR", "DE", "DO", "DA", "IN") and m.start() else w.title() if len(w) > 3 or w in ("INC", "CO", "LTD", "NEW", "THE", "SUN", "GAS", "OIL", "AIR") else w
    return re.sub(r"[^\W\d_]+", word, name).replace("Jpmorgan", "JPMorgan")


def _base(form):
    return re.sub(r"/A$", "", form)


def group_of(form):
    return next((k for k, rx in GROUPS if rx.match(form)), "other")


def in_words(form, items=""):
    """What a form is, in plain words; an 8-K by its items."""
    import keydev
    base = _base(form)
    named = [keydev.ITEMS[c] for c in re.findall(r"\d{1,2}\.\d\d", items or "") if c in keydev.ITEMS and c != "9.01"]
    said = "; ".join(dict.fromkeys(named)) or ("Exhibits" if "9.01" in (items or "") else "News") if base == "8-K" else WORDS.get(base)
    if not said:
        said = "Prospectus" if base.startswith("424") else "Shareholder meeting" if group_of(base) == "proxy" else ""
    return said + (" (amended)" if form.endswith("/A") and said else "")


def _own_words(said, form):
    return said if said and said.upper() not in (form.upper(), "FORM " + form.upper()) else None


def _rows(sub, cik):
    r = ((sub or {}).get("filings") or {}).get("recent") or {}
    get = lambda k, i: (r.get(k) or [])[i] if i < len(r.get(k) or []) else None                 # noqa: E731
    for i, form in enumerate(r.get("form") or []):
        acc = str(get("accessionNumber", i) or "")
        base = f"{ARCHIVES}/data/{int(cik)}/{acc.replace('-', '')}"
        doc = str(get("primaryDocument", i) or "")
        yield {"filed": str(get("filingDate", i) or "")[:10] or None, "form": str(form), "what": in_words(str(form), str(get("items", i) or "")) or _own_words(str(get("primaryDocDescription", i) or ""), str(form)),
               "period": (str(get("reportDate", i) or "")[:10] or None) if _base(str(form)) != "6-K" else None,          # a 6-K has the day it was sent, or the end of the year
               "url": f"{base}/{doc}" if doc else f"{base}/{acc}.txt", "accepted": str(get("acceptanceDateTime", i) or "") or None}


def _listed(cik, show):
    today = dt.date.today()
    start = (today.replace(day=1) - dt.timedelta(days=365 * YEARS_BACK.get(show, 1))).isoformat()
    sub, whole = _since(cik, start)
    rows = sorted(_rows(sub, cik), key=lambda r: (r["filed"] or "", r["accepted"] or ""), reverse=True)
    return sub, rows, whole


HOME = {"annual": r"annual|audited", "quarterly": r"interim|quarter", "current": r"news|material change", "proxy": r"circular|proxy|meeting", "owners": r"early warning|take-?over|issuer bid", "insiders": r"insider",
        "offers": r"prospectus|offering"}


def _canada(sym, show):
    """The filings of a Canadian company that does not file with the SEC, from TMX; None without any."""
    try:
        got = C.api(C.V5, "equity/fundamental/filings", provider="tmx", symbol=sym.rsplit(".", 1)[0], start_date=(dt.date.today() - dt.timedelta(days=730)).isoformat()) or []
    except C.CompositeError as e:
        C.partial_from(e, "TMX filings")
        return None
    rows = [{"filed": str(r.get("filing_date") or "")[:10] or None, "form": r.get("report_type"), "what": r.get("description"), "period": None, "url": r.get("report_url")} for r in got if r.get("report_url")]
    said = lambda r: f"{r['form']} {r['what']}"                      # noqa: E731
    rows = [r for r in rows if show == "all" or (not re.search(r"certificat", said(r), re.I) if show == "news" else re.search(HOME[show], said(r), re.I))] or rows
    rows.sort(key=lambda r: r["filed"] or "", reverse=True)
    return {"results": rows[:LIMIT], "symbol": sym, "as_of": rows[0]["filed"], "sources": [C.src("TMX", f"filings of {sym} at SEDAR+", "https://money.tmx.com/")]} if rows else None


BY_FORM = {"annual": ("10-K", "20-F", "40-F"), "quarterly": ("10-Q",), "current": ("8-K", "6-K"), "proxy": ("DEF 14A",)}


def _by_form(cik, form):
    """[row] of one form alone, from EDGAR's own list: for a bank whose 6,000 newest papers reach back a year."""
    url = f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type={urllib.parse.quote(form)}&dateb=&owner=include&count=100&output=atom"
    page = C.cached(("filings_by_form", cik, form), 6 * 3600, lambda: _get(url) or "")
    out = []
    for entry in re.findall(r"<entry>(.*?)</entry>", page, re.S):
        got = {k: html.unescape(v.strip()) for k, v in re.findall(r"<(filing-date|filing-type|filing-href|items-desc)>(.*?)</", entry, re.S)}
        if got.get("filing-href") and got.get("filing-date"):
            kind = got.get("filing-type") or form
            out.append({"filed": got["filing-date"], "form": kind, "what": in_words(kind, got.get("items-desc", "")) or None, "period": None, "url": got["filing-href"].replace("http://", "https://"), "accepted": None})
    return out


# A report from abroad (6-K) has no items: what it is about is the line that says so in the document, or in its list of exhibits
_COVER = re.compile(r"commission|form\s*6-?k|rule 13a|registrant|check mark|address of|exchange act|for the month|file number|signature|^exhibits?\b|exhibit (?:index|list|no|number)|washington|translation of (?:the )?registrant|"
                    r"united states|foreign private|^this report on form|^(?:date|by|title|name)\b|incorporated by reference|not applicable|telephone|principal executive|form (?:20|40)-f|^\W*$|^yes[\s_\[]|\.html?\b|^material contained|street|avenue|p\.?o\.? box", re.I)
TITLES, TITLES_S = 40, 3.5             # each filing is read for its subject once and never again: a second look names more of them


def _name_words(text):
    import news_entities
    return set(re.findall(r"\w+", news_entities.fold(text).casefold()))


def subject_of(doc, company=""):
    """The line of a 6-K that says what it is about; None when no line does."""
    first = max((i + 1 for i, b in enumerate(doc["blocks"][:60]) if re.search(r"form 40-f|12g3-2|annual reports under cover", b["text"], re.I)), default=0)
    end = next((i for i, b in enumerate(doc["blocks"]) if i >= first and re.match(r"signatures?\b", b["text"], re.I)), len(doc["blocks"]))
    blocks = doc["blocks"][first:min(first + 90, end)]
    found = _exhibit_line(blocks) or _headline(blocks, company) or _exhibit_line(doc["blocks"][end:end + 60])          # some put the list of exhibits under the signature
    return re.sub(r"[\s\u2014\u2013-]+$", "", found)[:180] if found else None


def _exhibit_line(blocks):
    for b in blocks:
        for r in b.get("rows", ()):
            cells = [_plain(c) for c in r["c"] if _plain(c)]
            if len(cells) >= 2 and re.match(r"(?:exhibit\s*)?\d{1,3}(?:\.\d+)?\.?$|\(?[a-z0-9]\)?\.?$", cells[0], re.I) and len(re.findall(r"[^\W\d_]", cells[-1])) > 10 and not _COVER.search(cells[-1]):
                return cells[-1]
    return None


def _headline(blocks, company):
    own = _name_words(company) | {"s", "a", "sa", "inc", "plc", "the"}
    for n, b in enumerate(blocks):
        text = re.sub(r"^(?:\W|exhibit|ex-?|\d+(?:\.\d+)?\s)+", "", b["text"], flags=re.I) if b["kind"] in ("h", "p") else ""
        if re.search(r"\b(?:to|of|the|and|for|in|by|with|on|a)$", text) and n + 1 < len(blocks) and len(blocks[n + 1]["text"]) < 120:
            text += " " + blocks[n + 1]["text"]             # a headline on two lines
        if (14 <= len(text) <= 260 and text.count(" ") >= (1 if b["kind"] == "h" else 2) and not re.search(r"/s/|_{4}", text) and not _COVER.search(text) and not _name_words(text) <= own
                and not re.match(r"[a-z]|(?:\w+ )?\w+ \d{1,2},? \d{4}$|\d{1,2} \w+ \d{4}$", text)):
            return text.capitalize() if text.isupper() else text
    return None


def _subjects(rows, company):
    """Names the newest reports from abroad by what they are about; those not read within TITLES_S keep their plain name until the next time."""
    want = [r for r in rows if _base(r["form"]) == "6-K"][:TITLES]
    def one(r):
        def run():
            doc = document(_get(r["url"], timeout=8) or "")
            return {"about": subject_of(doc, company)}
        return C.cached_disk("filing_subject_" + _address(r["url"])[2], 3650 * 86400, run)["about"]
    if not want:
        return
    pool = futures.ThreadPoolExecutor(4)
    try:
        asked = {pool.submit(contextvars.copy_context().run, one, r): r for r in want}
        done, _ = futures.wait(asked, timeout=TITLES_S)
        for f in done:
            if isinstance(f.exception(), C.CompositeError):
                continue                        # the page did not come: the plain name stays
            asked[f]["what"] = f.result() or asked[f]["what"]
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def filings(symbol="AAPL", show="news", **_):
    """What a company filed with the SEC, newest first."""
    sym = (C._syms(symbol, 1) or ["AAPL"])[0]
    show = show if show in SHOW else "news"
    cik, note = _filer(sym)
    if not cik and re.search(r"\.(?:TO|V|NE|CN)$", sym):
        home = _canada(sym, show)
        if home:
            return dict(home, notes=[note, "These are its papers at SEDAR+, the Canadian register, as TMX lists them. They open as PDF."])
    if not cik:
        return {"results": [], "symbol": sym, "notes": [note], "as_of_na": "No filings to date.", "sources": static_sources()}
    sub, rows, whole = _listed(cik, show)
    keep = [r for r in rows if show == "all" or (group_of(r["form"]) not in QUIET if show == "news" else group_of(r["form"]) == show)]
    notes = [note] if note else []
    if not whole and show in BY_FORM:
        got = next(filter(None, (_by_form(cik, form) for form in BY_FORM[show])), [])
        period = {_address(r["url"])[2]: r for r in keep}
        keep, whole = sorted([period.get(_address(r["url"])[2], r) for r in got], key=lambda r: r["filed"], reverse=True) or keep, bool(got)
    if show in ("news", "current"):
        _subjects(keep, sub.get("name") or "")
    if len(keep) > LIMIT:
        notes.append(f"The newest {LIMIT} of {len(keep):,} are listed, back to {keep[LIMIT - 1]['filed']}.")
    elif not whole and rows:
        notes.append(f"The list reaches back to {rows[-1]['filed']}: this company files thousands of papers a year.")
    out = {"results": [{k: r[k] for k in ("filed", "form", "what", "period", "url")} for r in keep[:LIMIT]], "symbol": sym, "company": _said(sub.get("name")),
           "sources": [C.src("SEC EDGAR", f"filings of {_said(sub.get('name'))}, CIK {int(cik)}", f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&owner=include&count=40")]}
    if notes:
        out["notes"] = notes
    if keep:
        return dict(out, as_of=keep[0]["filed"])
    return dict(out, as_of_na=f"No filing of this kind ({SHOW[show]}).", notes=notes + [f"{out['company']} filed nothing of this kind in the time looked at. “All” lists everything it filed."])


# ------------------------------------------------------------------ one filing
_PATH = re.compile(r"^/Archives/edgar/data/(\d{1,10})/(\d{10})-?(\d{2})-?(\d{6})(?:[/.-]|$)", re.I)


def _address(url):
    """(address on www.sec.gov/Archives, CIK, accession number) of a link to a filing; an input error for anything else."""
    u = urllib.parse.urlsplit(str(url or "").strip())
    doc = urllib.parse.parse_qs(u.query).get("doc", [""])[0] if u.path.rstrip("/").lower().endswith(("/ix", "/ixviewer/doc/action")) else ""
    path = doc if doc.startswith("/") else u.path
    m = _PATH.match(path)
    if u.scheme not in ("http", "https") or not re.fullmatch(r"(?:www\.)?sec\.gov", (u.hostname or "").lower()) or not m or ".." in path:
        raise C.CompositeError("Choose a filing from the list, or give the address of a document on www.sec.gov/Archives.", kind="input")
    return "https://www.sec.gov" + urllib.parse.quote(urllib.parse.unquote(path)), m.group(1), "-".join(m.groups()[1:])


_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.I | re.S)
_CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.I | re.S)


def _words(x):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", x or "")).split())


def index_page(page):
    """{form, filed, period, company, documents} of a filing's index page at the SEC."""
    said = {k.lower(): _words(v) for k, v in re.findall(r'<div class="infoHead">(.*?)</div>\s*<div class="info">(.*?)</div>', page, re.I | re.S)}
    m = re.search(r'<div id="formName">\s*<strong>(.*?)</strong>', page, re.I | re.S)
    who = re.search(r'<span class="companyName">(.*?)(?:\((?:Filer|Subject|Issuer|Reporting|Filed)|<acronym|<a\b)', page, re.I | re.S)
    docs = []
    for row in _ROW.findall(page):
        cells = _CELL.findall(row)
        link = re.search(r'href="([^"]+)"', cells[2]) if len(cells) >= 5 else None
        if link:
            path = html.unescape(link.group(1))
            path = path.split("doc=", 1)[1] if "/ix?doc=" in path else path
            docs.append({"type": _words(cells[3]), "about": _words(cells[1]), "url": urllib.parse.urljoin("https://www.sec.gov", path), "seq": _words(cells[0])})
    return {"form": re.sub(r"^Form\s+", "", _words(m.group(1))) if m else None, "filed": said.get("filing date"), "period": said.get("period of report"),
            "items": " ".join(re.findall(r"Item (\d{1,2}\.\d\d)", page)), "company": _said(_words(who.group(1)).rstrip(" (")) if who else None, "documents": docs}


def _index(cik, acc):
    return C.cached(("filing_index", acc), 86400, lambda: index_page(_get(filing_url(cik, acc)) or ""))


def _document(url):
    return C.cached(("filing_document", url), KEEP_DOC_S, lambda: document(_get(url, timeout=60) or ""))


def _exhibit(d, form=""):
    n = re.match(r"EX-(\d+)", d["type"], re.I)
    known = (EXHIBITS_20F if form == "20-F" else {} if form == "40-F" else EXHIBITS).get(n.group(1)) if n else None
    own = re.sub(r"^(?:EX|EXHIBIT)[-.\s]*\d+(?:[.-]\d+)?[\s:,.-]*", "", d["about"], flags=re.I)
    own = own if re.search(r"[a-z]{3}", own, re.I) else ""
    own = own.title() if own.isupper() else own
    return f"{d['type'].upper().replace('EX-', 'Exhibit ')}: {own or known}" if own or known else d["type"].upper().replace("EX-", "Exhibit ")


def _readable(d):
    return bool(d["type"]) and bool(re.search(r"\.(?:html?|txt|xml)$", d["url"], re.I)) and not re.match(r"EX-10[1-4]|XML|GRAPHIC|ZIP|EXCEL|EX-FILING", d["type"], re.I)


def quick(sections):
    """{part: section key} of the parts most asked for."""
    out = {}
    for name, _, patterns in QUICK:
        found = []
        for rx in patterns:
            hits = [s for s in sections if re.search(rx, s["title"], re.I)]
            found += hits
            long = [s for s in hits if s["chars"] >= STUB]
            if long:
                found = long
                break
        if found:
            best = max(found, key=lambda s: s["chars"]) if name != "figures" else found[0]
            i = sections.index(best)
            if best["chars"] < 200 and name in ("mda", "risk", "business"):          # a heading and a line: what stands under it
                i = next((k for k in range(i + 1, min(i + 4, len(sections))) if sections[k]["chars"] >= STUB and not re.match(r"(?:part|item)\b", sections[k]["title"], re.I)), i)
            out[name] = sections[i]["key"]
    return out


def _pattern(q):
    """The words looked for: any case, straight or curly quotes, any spacing (the card marks them by the same rule)."""
    q = " ".join(str(q or "").split())[:100]
    if len(q) < 2:
        return None
    out = "".join("['\u2018\u2019]" if c in "'\u2018\u2019" else '["\u201c\u201d]' if c in '"\u201c\u201d' else r"\s+" if c == " " else re.escape(c) for c in q)
    return re.compile(out, re.I)


def _said_in(b):
    return [b["text"]] if b["text"] else [_plain(c) for r in b.get("rows", ()) for c in r["c"]]


def filing(symbol="AAPL", url="", document="", section="", find="", **_):        # noqa: A002
    """One filing: its documents, sections and the words of one section."""
    sym, notes = (C._syms(symbol, 1) or ["AAPL"])[0], []
    asked = str(document or url or "").strip()
    if not asked:
        cik, note = _filer(sym)
        if not cik and re.search(r"\.(?:TO|V|NE|CN)$", sym):
            note = re.sub(r" Its reports are.*", " Its papers at SEDAR+, the Canadian register, are in the list and open as PDF.", note)
        if not cik:
            return {"results": [], "symbol": sym, "notes": [note], "as_of_na": "No filing to read.", "sources": static_sources()}
        notes += [note] if note else []
        rows = _listed(cik, "news")[1]
        newest = next((r for r in rows if MAIN.match(r["form"])), None) or next((r for r in rows if group_of(r["form"]) not in QUIET), None)
        if not newest:
            return {"results": [], "symbol": sym, "notes": notes + ["No report in the last year. Choose “All” in the list."], "as_of_na": "No filing to read.", "sources": static_sources()}
        asked = newest["url"]
    at, cik, acc = _address(asked)
    try:
        about = _index(cik, acc)
    except C.CompositeError as e:
        C.partial_from(e, "the filing's list of documents")
        about = {"documents": []}
    docs, seen = [], set()
    for d in about["documents"]:                # an ownership form is listed twice, as a page and as its bare data
        name = re.sub(r"\.\w+$", "", d["url"].rsplit("/", 1)[-1])
        if _readable(d) and name not in seen:
            seen.add(name)
            docs.append(d)
    if re.search(r"-index\.html?$|/$|/\d{18}$", at) or at.endswith(acc + ".txt") and docs:
        if not docs:
            raise C.CompositeError("This filing has no document that can be shown here. Open it at the SEC.", kind="not_covered")
        at = docs[0]["url"]
    main = docs[0]["url"] if docs else at
    if re.search(r"\.(?:pdf|jpg|gif|png|zip|xlsx?)$", at, re.I):
        raise C.CompositeError("This document is a PDF or a picture, not text. Open it at the SEC.", kind="not_covered")
    doc = _document(at)
    news = [d for d in docs[1:] if re.match(r"EX-99", d["type"], re.I)]
    if not document and at == main and news and _base(about.get("form") or "") in ("8-K", "6-K"):
        own = sum(s["chars"] for s in doc["sections"] if s["title"] != "Cover" and not re.search(r"signature|exhibits", s["title"], re.I)) if doc["sections"] else sum(len(b["text"]) for b in doc["blocks"])
        if own < 6000:
            at = news[0]["url"]
            doc = _document(at)
    elif not document and at == main and _base(about.get("form") or "") == "40-F":        # the form is a cover: the report is among its exhibits
        whole = next((d for rx in (r"management.s discussion|MD&A|financial review", r"annual report", r"annual information") for d in docs[1:] if re.search(rx, d["about"], re.I)), None)
        if whole:
            at = whole["url"]
            doc = _document(at)
    blocks, sections = doc["blocks"], doc["sections"]
    parts = quick(sections)
    form = about.get("form") or ""
    wanted = str(section or "").strip()
    keys = {s["key"]: s for s in sections}
    one = keys.get(parts.get(wanted, wanted)) or (keys.get(parts.get("mda") or parts.get("business") or "") if MAIN.match(_base(form)) else None)
    if not one and sections:
        one = next((s for s in sections if s["title"] != "Cover" and s["chars"] > 200), sections[0])
    shown = blocks[one["at"]:one["to"]] if one else blocks
    rx, hits = _pattern(find), []
    if rx:
        for s in sections or [{"key": "", "at": 0, "to": len(blocks)}]:
            n = sum(len(rx.findall(t)) for b in blocks[s["at"]:s["to"]] for t in _said_in(b))
            if n:
                hits.append({"section": s["key"], "n": n})
    company = about.get("company")
    out = {"results": [{"n": i + 1, "kind": b["kind"], "level": b.get("level"), "text": b["text"] or "\n".join(" | ".join(_plain(c) for c in r["c"]) for r in b.get("rows", ())),
                        **({"rows": b["rows"]} if b["kind"] == "table" else {})} for i, b in enumerate(shown)],
           "symbol": sym, "filing": {"company": company, "form": form or None, "what": in_words(form, about.get("items")) or None, "filed": about.get("filed"), "period": about.get("period"),
                                     "url": asked, "index": filing_url(cik, acc)},
           "document": at, "documents": [{"value": d["url"], "label": ("Report" if i == 0 else _exhibit(d, _base(form)))} for i, d in enumerate(docs)],
           "sections": [{"value": s["key"], "label": s["title"], "chars": s["chars"]} for s in sections], "section": one["key"] if one else "",
           "quick": [{"value": parts[k], "label": label, "part": k} for k, label, _ in QUICK if k in parts],
           "found": {"q": find, "hits": hits} if rx else None,
           "sources": [C.src("SEC EDGAR", " ".join(x for x in (company, form, f"filed {about['filed']}" if about.get("filed") else "") if x) or "filing", at)]}
    if not shown:
        notes.append("This document has no text that can be read here. Open it at the SEC.")
    if notes:
        out["notes"] = notes
    filed = about.get("filed") or ""
    return dict(out, as_of=filed) if re.fullmatch(r"\d{4}-\d\d-\d\d", filed) else dict(out, as_of_na="The SEC's page of this filing did not say when it was filed.")


def static_sources(name=None, params=None):
    return [C.src("SEC EDGAR", "filings of companies, as filed", "https://www.sec.gov/edgar/search/")]
