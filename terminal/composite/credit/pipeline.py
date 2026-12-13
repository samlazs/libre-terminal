"""/x/abs_pipeline: the securitization pipeline from SEC EDGAR Form ABS-15G filings (EDGAR full-text search index).

Item 2.01 (Rule 15Ga-2): the findings of a third-party due-diligence report, furnished at least five business days before
the first sale of a registered or Rule 144A asset-backed deal (RMBS, CMBS, auto, cards, HELOC, data centers...), so a
2.01 filing is an early sign of a new issue. Items 1.01-1.03 (Rule 15Ga-1): repurchase demands on assets of earlier deals.
Offshore (Cayman) broadly syndicated loan CLOs sold under Rule 144A generally fall outside Rule 15Ga-2 and are missing here.
The asset class is read from the depositor's name by keywords: a guess, 'Other' when the name does not say.
"""

from __future__ import annotations

import datetime as dt
import re
import urllib.parse

import composite as C
from composite.equity import sec_events as SE

EFTS = "https://efts.sec.gov/LATEST/search-index"
PROVIDER = "sec_efts"
PAGE = 100                          # hits per EFTS page
MAX_PAGES = 10
DAY_OPTIONS = (30, 60, 90)
RULES = {"new_issue": ("Rule 15Ga-2 due diligence (new issue)", lambda items: any(i.startswith("2.") for i in items)),
         "repurchase": ("Rule 15Ga-1 repurchase demands", lambda items: any(i.startswith("1.") for i in items)),
         "all": ("All ABS-15G filings", lambda items: True)}
SECTORS = {"all": "All", "rmbs": "RMBS", "cmbs": "CMBS / CRE", "auto": "Auto", "clo": "CLO / loan funds", "consumer": "Consumer",
           "infra": "Infrastructure / energy"}
# first match wins: CMBS before RMBS ('commercial mortgage' contains 'mortgage'), auto before RMBS ('auto ... acceptance')
CLASS_RULES = [
    ("cmbs", re.compile(r"commercial mortgage|commercial asset|large loan|\bcre\b|capital i inc|net lease|realty|\breit\b|\bcmbs\b|"
                        r"mortgage securities corp ii|goldman sachs mortgage co|morgan stanley mortgage capital|commercial funding|lmf commercial", re.I)),
    ("clo", re.compile(r"\bclo\b|loan funding|credit fund|revolver|middle market|direct lending|private credit|\bbdc\b", re.I)),
    ("infra", re.compile(r"data cent|vantage|stack infra|\bswitch\b|fiber|communications|tower|solar|sunrun|sunnova|goodleap|"
                         r"\bhasi\b|sunstrong|renewable|energy|infrastructure|digital|zayo", re.I)),
    ("auto", re.compile(r"\bauto|vehicle|carmax|carvana|motor|toyota|hyundai|honda|nissan|ford credit|\bbmw\b|mercedes|stellantis|"
                        r"\bdrive\b|world omni|bridgecrest|afs sensub|westlake|exeter|harley|credit acceptance|usaa acceptance", re.I)),
    ("rmbs", re.compile(r"mortgage|\bresi\b|residential|\bnqm\b|heloc|home equity|\brpl\b|\bsfr\b|onslow bay|sequoia|\bcolt\b|verus|"
                        r"gcat|efmt|pennymac|mello|hometap|saluda|redwood|kiavi|vontive|\baomt\b|\bobx\b|prp depositor|\bprpm\b|"
                        r"acceptance corp ii|morgan acceptance|fannie mae|visio|imperial fund|towd point|brean|loandepot|saxon asset", re.I)),
    ("consumer", re.compile(r"affirm|upstart|oportun|onemain|lendmark|sofi|lending|consumer|card|student|education|navient|"
                            r"timeshare|resorts|sierra|\baven\b|newday|powerpay|marlette|best egg|pagaya|mission lane|prosper|regional management|"
                            r"mariner finance|heights finance|\bavant\b|greensky|aqua finance|verizon", re.I)),
    ("equipment", re.compile(r"equipment|\bdell\b|wingspire|stonebriar|auxilior|crossroads asset|alliance funding|leasing", re.I)),
]
CLASS_LABELS = dict(SECTORS, equipment="Equipment", other="Other")
SRC = C.src("SEC EDGAR", "Form ABS-15G filings (full-text search index): Item 2.01 third-party due diligence (Rule 15Ga-2), "
            "Items 1.01-1.03 repurchase demands (Rule 15Ga-1)", "https://www.sec.gov/edgar/search/#/forms=ABS-15G")
SCOPE_NOTE = ("Offshore (Cayman) broadly syndicated loan CLOs sold under Rule 144A generally fall outside Rule 15Ga-2, so most "
              "BSL CLO new issues are missing. The asset class is a keyword guess from the depositor's name.")


def classify(name):
    """Asset-class key ('rmbs', 'cmbs', 'auto', 'clo', 'consumer', 'infra', 'equipment' or 'other') from a depositor's name."""
    s = str(name or "")
    for key, rx in CLASS_RULES:
        if rx.search(s):
            return key
    return "other"


def rule_of(items):
    """'new_issue' when the filing has a 2.xx item (Rule 15Ga-2), 'repurchase' for 1.xx only (Rule 15Ga-1), else None."""
    items = [str(i) for i in items or []]
    if any(i.startswith("2.") for i in items):
        return "new_issue"
    if any(i.startswith("1.") for i in items):
        return "repurchase"
    return None


def _name(display):
    """'PRP Depositor 2026-RCF7, LLC  (CIK 0002169957)' -> 'PRP Depositor 2026-RCF7, LLC' (trailing tickers in brackets too)."""
    s = str(display or "").strip()
    while True:
        cut = re.sub(r"\s*\((?:CIK \d+|[A-Z0-9 ,.\-]+)\)\s*$", "", s).strip()
        if cut == s:
            return s
        s = cut


def filing_rows(hits):
    """EFTS hits -> one row per filing (accession number), newest first."""
    rows = {}
    for h in hits or []:
        s = h.get("_source") or {}
        adsh = str(s.get("adsh") or "")
        if not adsh or adsh in rows:
            continue
        ciks = s.get("ciks") or []
        cik = str(ciks[0]).lstrip("0") if ciks else ""
        doc = str(h.get("_id") or "").partition(":")[2]
        items = [str(i) for i in s.get("items") or []]
        name = _name((s.get("display_names") or [""])[0])
        cls = classify(name)
        rk = rule_of(items)
        url = (f"https://www.sec.gov/Archives/edgar/data/{cik}/{adsh.replace('-', '')}/{doc}" if cik and doc
               else f"https://www.sec.gov/Archives/edgar/data/{cik}/{adsh.replace('-', '')}/" if cik else "")
        rows[adsh] = {"filing_date": str(s.get("file_date") or "")[:10], "depositor": name, "asset_class": CLASS_LABELS[cls],
                      "rule": RULES[rk][0] if rk else "Other item", "items": ", ".join(items), "form": s.get("form") or s.get("file_type"),
                      "accession": adsh, "document_url": url, "_class": cls, "_rule": rk}
    return sorted(rows.values(), key=lambda r: (r["filing_date"], r["accession"]), reverse=True)


def _search(start, end):
    """Every ABS-15G hit filed between start and end (inclusive), up to MAX_PAGES pages."""
    hits, total = [], None
    for page in range(MAX_PAGES):
        q = urllib.parse.urlencode({"forms": "ABS-15G", "dateRange": "custom", "startdt": start, "enddt": end, "from": page * PAGE})
        j = C.fetch(f"{EFTS}?{q}", provider=PROVIDER, parse="json", ua=SE.SEC_UA)
        h = (j or {}).get("hits") or {}
        got = h.get("hits") or []
        total = (h.get("total") or {}).get("value") if isinstance(h.get("total"), dict) else h.get("total")
        hits += got
        if len(got) < PAGE or (isinstance(total, int) and len(hits) >= total):
            break
    return hits, total


def abs_pipeline(days="30", rule="new_issue", sector="all", today=None, **_):
    """Form ABS-15G filings of the last 30, 60 or 90 days, newest first, with the asset class guessed from the name."""
    try:
        n = int(str(days or "30").strip())
    except ValueError:
        n = 30
    n = n if n in DAY_OPTIONS else 30
    rk = str(rule or "new_issue").strip().lower()
    if rk not in RULES:
        raise C.CompositeError(f"Choose a rule: {', '.join(RULES)} ('{rk[:20]}' is not one).", kind="input", status=400)
    sk = str(sector or "all").strip().lower()
    if sk not in SECTORS:
        raise C.CompositeError(f"Choose a sector: {', '.join(SECTORS)} ('{sk[:20]}' is not one).", kind="input", status=400)
    today = dt.date.fromisoformat(str(today)[:10]) if today else dt.date.today()
    start, end = (today - dt.timedelta(days=n)).isoformat(), today.isoformat()
    hits, total = C.cached(("abs_pipeline", start, end), 1800, lambda: _search(start, end))
    rows = filing_rows(hits)
    notes = [SCOPE_NOTE]
    if isinstance(total, int) and total > len(hits):
        notes.append(f"EDGAR lists {total} documents in the window; the first {len(hits)} were read.")
    shown = [r for r in rows if (rk == "all" or r["_rule"] == rk) and (sk == "all" or r["_class"] == sk)]
    counts = {}
    for r in rows:
        if rk == "all" or r["_rule"] == rk:
            counts[r["asset_class"]] = counts.get(r["asset_class"], 0) + 1
    if counts:
        notes.append("By asset class (" + RULES[rk][0] + "): " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])) + ".")
    out = [{k: v for k, v in r.items() if not k.startswith("_")} for r in shown]
    as_of = rows[0]["filing_date"] if rows else None
    base = {"results": out, "sources": [SRC], "notes": notes, "window": {"from": start, "to": end},
            "filter": {"days": n, "rule": rk, "sector": sk}}
    if as_of:
        return dict(base, as_of=as_of)
    return dict(base, as_of_na=f"No Form ABS-15G filings between {start} and {end}.")


def static_sources(name, params=None):
    return [SRC]
