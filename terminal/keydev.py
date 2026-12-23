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
_DATE = r"(?:[a-z]{3,9}\.? \d{1,2},? \d{4}|\d{1,2} [a-z]{3,9},? \d{4})"
_RELEASE = r"(?:news|press|media) releases?"
_FRONT_6K = re.compile(r"(?i)address of (?:registrant.s )?principal|indicate by check ?mark|\bform 40-F\b|submitting the form 6-K|rule 12g3-2|^yes\b.*\bno\b|^(?:yes|no)(?: [\W\dx]{1,2})?$")
_NOISE_6K = re.compile(r"(?i)^\||\\|^(?:form 6-K|\(?registrant\)?|signatures?|exhibits?(?: no\.?| index| list)?|index (?:to|of) exhibits|explanatory note|(?:exhibit )?description(?: of exhibits?)?|exhibit|number|item|page|by:?|name:?.*|title:.*|title|dated?\b\W*(?:" + _DATE + r")?|"
                       r"(?:by:? ?)?/s/.*|\(signature\)|list of materials|documents attached.*|documents included.*|material contained.*)$|"
                       r"incorporated (?:herein |therein )?by reference|forward-looking statement|pursuant to the requirements|registration statement|file number assigned|regulation S-T|information contained [io]n th|copy of which is|^issued:|"
                       r"\b(?:CNPJ|NIRE|taxpayer)\b|tables? of (?:contents?|documents?)\b|table of document|index to\b|^(?:and|or|of|in|to|for|with|as|which|the|by)\s(?-i:[a-z])|"
                       r"https?:|\bwww\.|\S@\S|^(?:tel|phone|fax|attn|attention|dear|to|re)\b[.:]|\bnot for (?:release|publication|distribution|dissemination)|\b(?:communicat|notif|disclos|inform|report|announc)\w* the following\W*$|communicates? the following|\( ?x? ?\) \( ?x? ?\)|^6-?K\b|^exhibit (?:title|name)|^description of |^(?:(?!of\b|as\b)[\w&,/-]+ ){0,6}(?:officer|director|president|secretary|counsel|chairman)$|^securities registered|^(?:financial statements? and|liabilities and shareholders\S*) (?:exhibits|equity)|^except (?:where|as)|appears? immediately|"
                       r"\bis (?:filing|submitting|furnishing) this .{0,60}?\bto (?:furnish|provide|file|submit)\b|^\d{3,6} ?[A-Z]{2} (?-i:[A-Z])|^attached (?:hereto|to|as exhibit)\b|\bsecurities exchange act\b|^" + _DATE + r",|"
                       r"^(?:this|the) (?:(?:current )?report|document|form 6-K)\b|^(?:the )?english (?:versions?|translations?)\b|^information furnished on|furnishing this|^(?:furnished|filed) (?:herewith|as|with)\b|^translation (?:for reference|of this report)|^(?:qualification|position|(?:company|issuer) name)\b.{0,3}:|^PR no\b|\bregistry no\b|^incorporation by reference|^documents? (?:to be )?(?:filed|furnished)|^the (?:[a-z]+ )?stock exchange,|^\(\d\) an? press release|^city of|^p\.? ?o\.? ?box|^see the exhibit|^pursuant to the terms|^under the (?:\w+ )?agreement|^\( ?x? ?\)|^securities for which|^certain terms and|^(?:three|six|nine|twelve)-month period|^ratio of|(?-i:\d{4,7}, ?[A-Z]{4,}$)|\bindustrial (?:park|zone|area)$|\bthe following\W*$|^the (?:issuer|registrant|company) is (?:filing|furnishing)|(?-i:^COMPANHIA )(?-i:[^a-z]+)$|^ad hoc announcement|\b(?:share|stock) code\b|^(?:ISIN|LEI)\b|following (?:exhibits?|documents?|information)\b|^when used in|^unless\b|"
                       r"identifying information required|authorized (?:share )?capital$|^public(?:ly)?[- ](?:held |traded )?company|^incorporated in|organized under the laws|national(?: securities)? commission|comisi[o\u00f3]n nacional|sub-department|"
                       r"^\(.*\)$|^[,;)]|^(?:[\w.\u00c0-\u024f]+,? ){0,4}[\w.\u00c0-\u024f]+, \W?" + _DATE + r"$|"
                       r"^(?!.*\b(?:in|the) company$|(?:acquisition|disposal|sale|merger|offer|investment|agreement|partnership|completion|notice)\b|.*\b(?:to (?:acquire|buy|sell|merge|divest|invest|supply|deliver)|acquire[sd]|complete[sd]|divest(?:s|ed)|invest(?:s|ed) in|delivers|agrees|announces|enters|(?:sells|buys|signs|launches|wins)(?! (?:limited|ltd|inc|corp|corporation|company|plc|llc|holdings?|group|international|global|finance|financial|capital|media|entertainment|technolog(?:y|ies))\b))\b)(?:[\w&.,()'\u2019\u00c0-\u024f/-]+ ){0,6}(?:limited|ltd|inc|corp|corporation|company|plc|n\.?v|s\.?a|s\.?p\.?a|s\.?a\.?a|a/s|s\.?e|a\.?g|lp|l\.p|llc|c\.?v|ab|oyj|asa|gmbh)\.?(?: \([^)]*\))?$")
_LISTS_6K = re.compile(r"(?i)^(?:documents attached hereto|material contained in this report|index to exhibits|table of document\S* submitted)")
_EXHIBIT_6K = re.compile(r"(?i)^(?:\([a-z]\)\s*)?(?:(?:exhibit\s*)?(?:no\.?\s*)?99(?:\.\d{1,2})?|exhibit\s*(?:no\.?\s*)?\d)(?![\d.]*\s*%)(?!\d)\s*[.:\u2013\u2014-]?\s*(.*)$")
_SIGNER = re.compile(r"(?i)\b(?:officer|president|secretary|director|manager|counsel|chair(?:man|woman|person)?|treasurer|division|controller|head|representative|oversight|relations|signatory|attorney|founder|partner|C[EFO]O)\b")
# a heading over the news, not the news
_LABEL_6K = re.compile(r"(?i)^(?:" + _RELEASE + r"|(?:material|relevant) (?:fact|event)s?|notice to (?:the )?(?:market|shareholders)|(?:other )?(?:relevant|inside|privileged|regulated) information|announcement|disclosure|(?:london )?stock exchange announcement|for immediate release)(?: notice)?\W*$")
_PARTY = r"(?:(?!\b(?:regarding|announcing|reporting|concerning|relating|entitled|titled)\b)[^\u201c\u2018\":])"
_TABLE_6K = re.compile(r"(?i)(?:cash and cash equivalents|(?:total |non-?)?(?:current )?(?:assets|liabilities)(?: and .{0,30}equity)?)\W*$|thank you\b|good (?:morning|afternoon)\b")
# a paragraph about the report, not about the company
_BOILER = re.compile(r"(?i)incorporated (?:herein |therein )?by reference|forward-looking statement|pursuant to the requirements|registration statements? on form|^(?:this|the) (?:(?:current )?report|document|form 6-K|information)\b|"
                     r"\bis (?:filing|submitting|furnishing) this\b|copy of which is|^(?:attached|furnished|filed) |^exhibit|https?:|\S@\S|^the (?:following|issuer|registrant) |\bnot for (?:release|publication|distribution)|^incorporated in|securities exchange act|\bthe following\W*$|^\W|regulation S-T|^when used|^unless\b|^enclosures?:|website address|^translation (?:for reference|of this)|^(?:the )?attached|^(?:ratio of|date on)\b|national(?: securities)? commission")
# names the document, not its subject
_BARE_6K = re.compile(r"(?i)^(?:(?:an? |the )?(?:copy|translation) of (?:an? |the )?)?(?:the )?(?:(?:registrant|company)\S* )?(?:" + _RELEASE + r"(?:\W+(?:issued |made |furnished )?(?:by|of|from) " + _PARTY + r"{2,70}?)?|"
                      r"(?:(?:asx |stock exchange )?announcement|disclosure|intimation|material (?:fact|event)|(?:no\. ?\d+ )?regulatory news service announcement|submission)(?:\W+(?:issued |made )?(?:by|from) " + _PARTY + r"{2,70}?)?)"
                      r"(?:\W+(?:dated |issued )?(?:on |as of )?" + _DATE + r")?(?:\W+(?:issued |made )?(?:by|from) " + _PARTY + r"{2,70})?\W*$")
_NAMED_6K = re.compile(r"(?i)\b(?:" + _RELEASE + r"|announcement)\b(?:\([^)]{0,80}\)|[^\u201c\u201d\"(]){0,140}?\b(?:entitled|titled|headed|captioned)[:,]? ?(?:[\u201c\"](.{8,}?)[\u201d\"](?!\))|[\u2018'](.{8,}?)[\u2019'](?=[\s.,;]|$))")
_ABOUT_6K = re.compile(r"(?i)\b" + _RELEASE + r"\b.{0,110}?\b(?:announcing|regarding|reporting|concerning|relating to|with respect to|in relation to)(?: that)? (.{12,}?)(?=\.?$|\. (?-i:[A-Z])|,? (?:a copy|copies|which|and is|and furnish)\b|,? (?:is |are )?(?:attached|furnished|filed)\b)")


# a term defined on the way, a listing: '(the "Company")', '(NYSE: VIST)'
_DEFINED = re.compile(r"\s*\((?:[^()\"\u201c\u201d]{0,120}[\"\u201c][^()]{0,150}[\"\u201d][.,]?|(?:[A-Z][A-Za-z]{1,9}: ?[\w.]{1,12}[;,/] ?){0,3}[^():]{0,20}\b(?:NYSE|B3|BMV|LSE|TSX|ASX|HKEX|Euronext|(?i:nasdaq))\b[^():]{0,20}: ?[A-Z0-9][^()]{0,170})\)")
# what a job title of one line never says: that something happened to it
_JOB_NEWS = re.compile(r"(?i)\d|\b(?:appoint|resign|depart|retire|chang|elect|nominat|join|name[sd]\b|notice|notif|transact|dealings?\b|(?:share)?holding\b|declar|reports?\b|meeting|succe|transition|compos|interest|remunerat|step|cessation|agreement|plans?\b|purchases?\b|shares?\b)")
_VERB = re.compile(r"(?<![\w-])(?:[a-z]{2,}(?:ed|ces|rms|rts|res|nds|hes|tes|des|ves|gns)|held|sold|bought|won|took|gave|will|would|has|have|is|are|was|were)\b")
_CONTEXT = re.compile(r"(?i)^(?:.{0,80}?, (?:further to|in (?:accordance|compliance|light))|further to|as (?:previously|(?:first |already )?(?:disclosed|announced|reported))|pursuant to|under the|in (?:accordance|compliance|connection|relation)|with (?:reference|respect)|reference is made|in addition)\b")
_GENERIC = re.compile(r"(?i)^(?:(?:safe harbor|explanatory|cautionary|forward).*|(?:other|recent|additional|general|further|important|company|business|corporate|supplemental) (?:information|events?|matters?|developments?|updates?|items?|notes?))$")
_FIGURE = re.compile(r"(?:[$\u20ac\u00a3R(-]{0,4}\d{1,3}(?:[.,]\d{3})+(?:[.,]\d+)?\)?|\(\d+[.,]\d+\)|\d+[.,]\d+ ?%|\d{3,}[.,]\d+|20\d\d|\d{1,2} ?\([a-z]\))$")


def _words(ln):
    return len(re.findall(r"[^\W\d_]{2,}", ln))


_OPEN_6K = re.compile(r"(?i)\b(?:and|or|of|in|the|a|to|for|with|on|by|at|from|as|is|are|its|their|which|that|dated|reports|announces)$")


def _joined(lines):
    """The lines of a text, a sentence broken in the file being one line again."""
    out = []
    for ln in lines:
        if out and 20 < len(out[-1]) < 600 and not _job(out[-1]) and out[-1][-1] not in ".:;" and (re.match(r"[a-z]|\d{4}\b(?<=20\d\d)", ln) or _OPEN_6K.search(out[-1]) and _words(ln)) and not re.search(r"(?i)^/s/|https?:", ln):
            out[-1] += " " + ln
        else:
            out.append(ln)
    return out


def _whole(ln, more):
    """A title that goes on in the next line: an open quotation, or a last word that cannot end it."""
    return f"{ln} {more}" if _words(more) and (ln.count("\u201c") > ln.count("\u201d") or _OPEN_6K.search(ln)) else ln


def _tidy_6k(text):
    s = re.sub(r"\s+", " ", text[:3000]).strip()
    s = re.sub(r"(?i)\s*[*\u2020(]+ ?(?:filed|furnished) herewith\W*$", "", s)
    s = re.sub(r"(?i)^(?:\d{1,2}[.)] |enclosures?: ?)(?:\(i\) ?)?", "", s)
    s = re.sub(r"(?i)^(?:an? )?(?:english )?translation of (?:an? |the )?(?:press release(?: dated " + _DATE + r",?)? (?:with respect to|regarding|entitled) )?(?:the |an? )?", "", s)
    s = re.sub(r"(?i)^\(english translation\) ", "", s)
    quoted = re.search(r"(?i)\b(?:entitled|titled|headed|announcing|regarding|releases?|dated " + _DATE + r")(?: of)?[:,]? ?[\"\u201c\u2018'](?!\))(.{8,})", s) or re.match(r"[\"\u201c](.{8,})", s)
    if quoted:
        s = re.split(r"[\"\u201d](?!\))|\u2019(?=\W*$|,? dated)", quoted[1])[0]
    elif not _BARE_6K.match(s):
        told = re.sub(r"(?i)^(?:an? )?" + _RELEASE + r"(?:(?:,? (?:issued )?(?:by|of|from) .{2,70}?)?(?:,? dated " + _DATE + r")?,? (?:announcing|regarding|reporting|relat(?:ing|ed) to|concerning)\b|(?:,? dated " + _DATE + r")?[\s,:\u2013\u2014-]+(?!of\b|by\b|from\b|issued\b|dated\b))\s*", "", s)
        s = told if _words(told) >= 3 else s
        s = re.sub(r"(?i),? dated (?:on )?" + _DATE + "$", "", s) if _words(s) > 4 else s
    s = _DEFINED.sub("", s)
    s = re.sub(r"^(.{20,}?) \1.*$", r"\1", s)
    s = re.sub(r"(?i)^" + _DATE + r"\s*[\u2013\u2014-]\s*(?=\S+ \S+ \S+)", "", s).strip(" .;,\"\u201c\u201d\u2018")
    s = s[:1].upper() + s[1:] if re.match(r"[a-z]+\b", s) else s
    return (s[:157].rsplit(" ", 1)[0].rstrip(" ,;") + "...") if len(s) > 160 else s


def _job(ln):
    return len(ln) < 90 and bool(_SIGNER.search(ln)) and not _JOB_NEWS.search(ln)


def _fit(text, names=(), told=False):
    """The candidate for a title, tidied; None for a job title, a company's name, the text of a slide or, unless it was told of as the subject, boilerplate."""
    s = _tidy_6k(text or "")
    plain = _plain(s)
    return None if not _words(s) or _job(s) or (not told and _NOISE_6K.search(s)) or any(n.startswith(plain) for n in names) or re.search(r"\d (?:st|nd|rd|th)\b|[\u00b2\u00b3\u25a0-\u25ff\ue000-\uf8ff]|\( ?\)|(?i:^(?:and|or) |\band (?:its )?(?:consolidated )?subsidiaries$|submitted to the SEC\b)", s) else s


def _sentence(ln):
    """The first sentence of a paragraph of news, without its date and the terms it defines; None when it starts from an earlier event, says only that there
    is a release, or is too long to tell what happened."""
    s = _DEFINED.sub("", re.sub(r"(?i)^on (?:or about )?" + _DATE + r",? ", "", ln[:3000]))
    s = re.split(r"(?<!\b[A-Z])(?<!\b(?:Mr|Ms|Dr|No|Co))(?<!\b(?:Mrs|Ltd|Inc|Pte|Bhd|Sdn))(?<!\bCorp)\. (?=[A-Z])", s)[0]
    if _CONTEXT.match(s) or re.search(r"(?i)\b(?:issued|published|released) (?:an? |the )?(?:following )?" + _RELEASE + r"(?:\W*$| which is (?:filed|furnished|attached))", s):
        return None
    told = re.sub(r"(?i)^.{0,120}?\b(?:announce[sd]?|report(?:s|ed)|inform(?:s|ed)|disclose[sd]?)\b.{0,60}? that\b|\bwholly owned\b", "", s)
    return s if len(s) <= 160 or _VERB.search(told[:100]) else None


def _release_named(lines):
    """The title or the subject of the press release a report tells of in its own text."""
    text = " ".join(ln for ln in lines if _words(ln) > 5)[:6000]
    m = _NAMED_6K.search(text)
    if m:
        return m[1] or m[2]
    about = (re.split(r"(?i),? as exhibit\b", re.sub(r"(?i),? dated (?:as of )?" + _DATE, "", m[1]))[0] for m in _ABOUT_6K.finditer(text))
    said = next((a for a in about if _words(a) >= (6 if re.match(r"(?i)its?\b", a) else 4) and not re.search(r"(?i)described (?:in|above|below|herein)|this report|\bexhibit\b|^the (?:entry into|execution of) the \w+$", a)), None)
    return said


def _plain(ln):
    return re.sub(r"[\W_]+", " ", ln).strip().casefold()


def _listed_exhibit(part):
    """(the first exhibit a list names, as printed, the line it is on, the line after its name); (None, 0, "") when there is none."""
    usable = lambda ln: _words(ln) >= 1 and len(ln) > 5 and not _NOISE_6K.search(ln) and not _EXHIBIT_6K.match(ln)                     # noqa: E731
    for i, ln in enumerate(part[:40]):
        if re.match(r"\d$", ln) and i and re.match(r"(?i)(?:exhibit )?description\b", part[i - 1]):
            ln = "Exhibit " + ln                               # a table of exhibits numbered 1, 2, 3
        listed = _LISTS_6K.match(ln)
        m = None if listed else _EXHIBIT_6K.match(ln)
        at = None
        if m and usable(m[1]) and not re.match(r"(?i)(?:to|of|is|and|hereto|attached|contains?)\b", m[1]):
            at, text = i, m[1]
        elif listed or (m and not m[1].strip()):
            at = next((j for j in range(i + 1, min(i + 5, len(part))) if usable(part[j])), None)
            text = part[at] if at else ""
        if at is not None:
            more = [*part[at + 1:at + 3], "", ""]
            text, whole = _whole(text, more[0]), text
            return text, i, more[0] if text == whole else more[1]
    return None, 0, ""


def _news_of(ln):
    """'Example is submitting this report on Form 6-K to announce X': X."""
    m = (re.search(r"(?i)\bis (?:filing|submitting|furnishing) this .{0,60}?\bto (?:report|announce|disclose)(?: that)? (.{12,})", ln)
         or re.match(r"(?i)(?:the )?english translations? of .{0,170}?\bwith respect to (?:the )?(.{12,})", ln))
    return m[1][:1].upper() + m[1][1:] if m else ln


def _heading(part, names=(), short=False):
    """The first line that reads like a title, else the first sentence of the first paragraph of news; of a letter, its subject line only.
    short: a title of two or three words counts when a paragraph follows."""
    if any(re.match(r"(?i)dear\b", ln) for ln in part[:25]):
        about = next((m[1] for ln in part[:25] for m in [re.match(r"(?i)(?:ref|re|subject|sub)\W{1,3}(.+)", ln)] if m), "")
        return about if _words(about) >= 2 and not _LABEL_6K.match(about) else None
    past = False                                               # after a paragraph that says nothing new only titles count, not what a later paragraph tells
    for i, ln in enumerate(part[:25]):
        told, plain, more = _news_of(ln), _plain(ln), part[i + 1] if i + 1 < len(part) else ""
        if told != ln and _words(told) >= 4:
            return told
        if _TABLE_6K.match(ln) or _FIGURE.match(ln):           # the figures themselves: no title came before them
            return None
        if any(n.startswith(plain) for n in names):            # the company's name
            continue
        if len(ln) > 150 or (len(ln) > 90 and ln[-1] == "."):
            said = None if past or _BOILER.search(ln) else _sentence(ln)
            if said:
                return said
            past = past or not _BOILER.search(ln)
            continue
        whole = _whole(ln, more)
        if (ln[-1] == ":" and len(ln) < 160) or _NOISE_6K.search(ln) or _NOISE_6K.search(_tidy_6k(ln)) or _LABEL_6K.match(ln) or _BARE_6K.match(ln) or _EXHIBIT_6K.match(ln) or _job(ln):
            continue
        if past and (ln[-1] in ".;," or not (any(len(x) > 100 for x in part[i + 1:i + 3]) or (i and re.match(r"\d{1,2}\.\d{1,2}\W*$", part[i - 1])))):
            continue
        if _words(whole) < (3 if ln.isupper() else 4):
            if short and _words(ln) >= 2 and "_" not in ln and ln[-1] not in ".:;," and all(w[0].isupper() for w in re.findall(r"[^\W\d_]{4,}", ln)) and not _GENERIC.match(ln) and any(len(x) > 150 for x in part[i + 1:i + 3]):
                return ln
            continue
        if whole != ln:
            return whole
        if len(ln) < 120 and ln[-1] not in ".:" and 2 <= _words(more) and len(more) < 60 and not re.search(r"[\d.:]", more) and not _NOISE_6K.search(more):
            return ln + " " + more                             # a heading on two lines
        return ln
    return None


def headline_6k(raw):
    """What a Form 6-K says it holds, in its own words: its first exhibit (for a press release without a title, what the text says it announces), else
    the heading of the report, else that of the text attached after the signature. None when it names nothing. raw: the primary document's bytes."""
    from composite.equity.offerings import cover_lines
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in cover_lines(raw)]
    front = [i for i, ln in enumerate(lines[:70]) if _FRONT_6K.search(ln)]
    if not front:                                            # not the form's front page: nothing is guessed from it
        return None
    names = [n for n in map(_plain, lines[:front[-1] + 1]) if 5 < len(n) < 120]
    body = _joined([ln for ln in lines[front[-1] + 1:] if ln])
    end = next((i for i, ln in enumerate(body) if re.match(r"(?i)signatures?\W*$", ln)), len(body))
    signed = max((i for i, ln in enumerate(body[:end + 40]) if re.match(r"(?i)(?:by:? ?)?/s/", ln)), default=end)
    # Names and job titles follow the signature: a heading counts only after what ends that block
    after = next((i + 1 for i in range(signed + 1, min(signed + 15, len(body))) if re.match(r"(?i)\d{1,3}$|dated?\b|tables? of contents|exhibit", body[i])), len(body))
    dated = lambda i: i < len(body) and (len(body[i]) > 150 or re.search("(?i)" + _DATE + ("" if len(body[i]) > 80 else r"\W{1,4}[\u2013\u2014-]"), body[i][:110]))                     # noqa: E731
    title = lambda ln: _words(ln) >= 4 and not _NOISE_6K.search(ln) and (len(ln) > 90 or not _SIGNER.search(ln)) and not any(n.startswith(_plain(ln)) for n in names)                                      # noqa: E731
    # or at a title (of one or two lines) over a paragraph or a line that opens with place and date
    after = min(after, next((i for i in range(signed + 1, min(signed + 30, len(body))) if title(body[i]) and (dated(i + 1) or dated(i + 2))), len(body)))
    named = _fit(_release_named(body[:end]), names, True)
    for part, heads, attached in ((body[:end], body[:end], False), (body[signed:], [ln for ln in body[after:] if len(ln) > 90 or not _SIGNER.search(ln)], True)):
        said, at, under = _listed_exhibit(part)
        said = _fit(said, names)
        if said:
            if not (_BARE_6K.match(said) or _LABEL_6K.match(said)):
                return said
            # a title printed under 'Press Release dated ...'
            under = _fit(_heading([under], names), names, True) if under and len(under) < 300 and not re.search("(?i)" + _RELEASE + r"|\bexhibit\b|^the\b", under) else None
            if under:
                return under
            title = None if attached else _fit(_heading(part[:min([at] + [i for i, ln in enumerate(part[:at]) if re.match(r"(?i)(?:exhibits?|index)\b|\d{1,2}\.\d{1,2}$", ln)])], names, True), names, True)     # 'Press Release': what the report says itself comes first
            if title and len(title) < 120 and title[-1] != "." and not re.search("(?i)" + _RELEASE, title):
                return title                                   # a heading; else the subject of the release, else a sentence
            return named or title or said
        said = _fit(_heading(heads, names, not attached), names, True)
        if said:
            return named if named and re.search("(?i)" + _RELEASE, said) else said
    return named


def described_6k(r):
    """EDGAR's own description of a Form 6-K (OpenBB SEC filings row), when it says more than the form's name."""
    desc = str(r.get("primary_doc_description") or "").strip()
    return None if len([w for w in desc.split() if _words(w)]) < 2 or re.search(r"(?i)6-?K\b|^(?:primary|main) document|\breport of (?:an? )?foreign|^(?:current|periodic) report$|^batch filing$|_", desc) or _LABEL_6K.match(desc) else _fit(desc)


def filed_6k(r):
    """The headline of one Form 6-K read from its document, kept by accession number; None when the document names nothing."""
    url = str(r.get("report_url") or "")
    if not _DOC.fullmatch(url) or url.endswith(".pdf"):
        return None
    from composite.equity import sec_events
    return C.cached(("form_6k", r.get("accession_number") or url), 86400, lambda: headline_6k(sec_events._get(url, parse="bytes")) or "") or None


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
