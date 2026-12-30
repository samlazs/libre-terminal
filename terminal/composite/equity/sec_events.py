"""SEC EDGAR ownership feeds read straight from EDGAR (no key): the market-wide latest insider buys, a company's
Schedule 13D / 13G filings and the sales its insiders propose (Form 144).

/x/insider_buys    Open-market or private purchases (Form 4 transaction code P covers both) across all issuers, from the EDGAR daily form index
                   (www.sec.gov/Archives/edgar/daily-index/YYYY/QTRn/form.YYYYMMDD.idx: every original Form 4 filed that
                   day) and each filing's complete submission text (the ownershipDocument XML inside it). Per filing the
                   P lots of the non-derivative table are summed: shares = sum of lot shares; value_usd = sum of lot
                   shares x lot price; price = value_usd / shares (the share-weighted average). A lot without a price
                   leaves the filing's value blank (never guessed) and the filing out of the size screen. Amendments
                   (4/A) are not read. A day's filings are read at most READ_CAP per request (SEC fair access: about
                   9 requests a second); what is read is saved per day, so later requests continue where the last one
                   stopped; an unfinished day makes the answer partial and `scan` says how much is read.
/x/schedule_13d    A company's Schedule 13D (active) and 13G (passive) beneficial-ownership filings by 5%+ holders, from
                   the company's EDGAR submissions list. Filings in the structured format (form SCHEDULE 13D / 13G, since
                   December 2024) give the filer, percent of class and shares from primary_doc.xml; older ones (SC 13D /
                   SC 13G) give the filer from the filing header and, where the cover page states them in the usual words,
                   percent and shares from the document; else these stay blank with a note. show=holders keeps the newest
                   filing of each holder, with the change against the one before it.
/x/form_144        Notices of proposed sale of a company's stock by officers, directors, 10% holders and other affiliates (Rule 144) over
                   twelve months: found with EDGAR full-text search (efts.sec.gov), read from each notice's primary_doc.xml. An
                   intention, not a trade.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import math
import os
import re
import statistics
import threading
import time
import xml.etree.ElementTree as ET

import composite as C
import valuation
from composite.core import names as N
from version import VERSION

ARCHIVES = "https://www.sec.gov/Archives/edgar"
DAILY_DIR = ARCHIVES + "/daily-index/{y}/QTR{q}/index.json"
DAILY_FORM = ARCHIVES + "/daily-index/{y}/QTR{q}/form.{d}.idx"
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik}.json"
# SEC fair access: a User-Agent naming the tool and a contact; set SEC_USER_AGENT to declare your own.
SEC_UA = (os.environ.get("SEC_USER_AGENT") or "").strip() or f"LibreTerminal/{VERSION} contact@libre-terminal.org"
PROVIDER = "sec_edgar"
# one policy for direct EDGAR requests: 4 in flight, 0.12 s apart (under SEC's 10 requests a second), 10 min pause after a 429
C.PROVIDERS.setdefault(PROVIDER, dict(timeout=15, attempts=2, retry_on=(500, 502, 503, 504, "net"), max_concurrency=4,
                                      min_interval=0.12, cooldown_on_429=600, down_for=60, ua=SEC_UA))

MIN_VALUE = 100_000
DAY_OPTIONS = (1, 2, 3, 5)
READ_CAP = 300                      # Form 4 documents read per request at most
WORKERS = 4
DAY_TTL = 400 * 86400               # a past day's filings do not change
VIEW_TTL = 15 * 60
LIMIT_13D = 40
PARSER_13 = 9                       # in the name of the saved filings: a new number reads them again
OLDER_LISTS = 6                     # older filing lists read per company, for those that file thousands a year
YEARS_13 = 3                        # a holder's last filing older than this is history, not a holding
SHOW_13 = {"holders": "Latest of each holder", "all": "All filings"}
EFTS = "https://efts.sec.gov/LATEST/search-index"
DAYS_144 = 365
LIMIT_144 = 60                      # notices read per company, newest first
PARSER_144 = 2                      # in the name of the saved notices: a new number reads them again
_FORM_13 = re.compile(r"^(SC 13[DG]|SCHEDULE 13[DG])(/A)?$")
_IDX_LINE = re.compile(r"^(?P<form>\S+(?: \S+)*)\s{2,}(?P<name>.*?)\s+(?P<cik>\d+)\s+(?P<date>\d{8})\s+(?P<path>edgar/data/\S+\.txt)\s*$")
_NO_TICKER = (None, "", "NONE", "N/A", "NA", "-", "NOT APPLICABLE")       # what filers of unlisted funds write
_lock = threading.Lock()
_file_locks: dict[str, threading.Lock] = {}


def _file_lock(key: str) -> threading.Lock:
    key = C.lane(key)
    with _lock:
        lk = _file_locks.get(key)
        if lk is None:
            lk = _file_locks[key] = threading.Lock()
        return lk

SRC_INDEX = C.src("SEC EDGAR", "daily form index and Form 4 filings (ownershipDocument XML), transaction code P", ARCHIVES + "/daily-index/")
SMALL_STAKE = "Reports 5 percent or less, without a figure."
NAMELESS = "Filed through the company itself: the holder is named in the document"
UNREAD = "Not read just now: open the filing."
LEGACY_NOTE = "Percent and shares are in the document only."


def _bad(msg):
    return C.CompositeError(msg, kind="input", status=400)


def _get(url, parse="text", timeout=None):
    return C.fetch(url, provider=PROVIDER, parse=parse, ua=SEC_UA, timeout=timeout)


def _iso(v):
    """'20261204' / '2026-12-04...' / '12/04/2026' -> '2026-12-04'; None when it is not a date."""
    s = str(v or "").strip()
    m = re.match(r"^(\d{4})-?(\d{2})-?(\d{2})", s) or None
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", s)
    return f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}" if m else None


def filing_url(cik, acc):
    return f"{ARCHIVES}/data/{int(cik)}/{acc.replace('-', '')}/{acc}-index.htm"


# ---------------------------------------------------------------- XML helpers (namespace-agnostic)
def _strip_ns(root):
    for el in root.iter():
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
    return root


def _xml(text):
    s = str(text or "")
    m = re.search(r"<XML>\s*(.*?)\s*</XML>", s, re.S | re.I)
    body = (m.group(1) if m else s).strip().lstrip("\ufeff").strip()
    if not body.startswith("<"):
        return None
    try:
        return _strip_ns(ET.fromstring(body.encode("utf-8")))
    except ET.ParseError:
        return None


def _t(el, path):
    if el is None:
        return ""
    x = el.find(path)
    return (x.text or "").strip() if x is not None and x.text else ""


def _flag(el, path):
    return _t(el, path).lower() in ("1", "true", "y")


# ---------------------------------------------------------------- Form 4: purchases
_SEE_REMARKS = re.compile(r"\(?\s*(?:please\s+)?\bsee\b[^()]{0,20}\bremarks\b[^()]{0,20}\)?", re.I)
_TITLE = re.compile(r"\b(?:chief|officer|president|director|counsel|secretary|treasurer|chair(?:man|woman|person)?|controller|head|[esa]?vp|c[efoit]o|manager|partner|executive|founder)\b", re.I)


def _title_in(remarks):
    """The officer's title a filing's remarks hold; "" when they hold something else (an exhibit list, a power of attorney)."""
    said = re.split(r"\bexhibits?\b|\b(?:limited )?power of attorney\b", " ".join(str(remarks or "").split()), flags=re.I)[0]
    said = re.sub(r"^(?:\W*(?:full |officer )?title\s*:?\s*)", "", said, flags=re.I).strip(" ,;.:-")
    return said if len(said) <= 100 and _TITLE.search(said) and not re.search(r"\b(?:signed|resigned|attorney|deemed|disclaims?)\b", said, re.I) else ""


def role_of(rel, remarks="") -> str:
    """A person's part in the company, as filed; a long title stands in the remarks of the filing."""
    out = []
    if _flag(rel, "isOfficer"):
        title = _t(rel, "officerTitle")
        if _SEE_REMARKS.search(title):
            title = _SEE_REMARKS.sub("", title).strip(" ,;.-") or _title_in(remarks)
        out.append(title or "Officer")
    if _flag(rel, "isDirector"):
        out.append("Director")
    if _flag(rel, "isTenPercentOwner"):
        out.append("10% owner")
    if _flag(rel, "isOther"):
        out.append(_t(rel, "otherText") or "Other")
    return ", ".join(dict.fromkeys(out))


def parse_form4(text):
    """The open-market or private purchases (code P) of one Form 4, summed; None when it has none or is not a Form 4."""
    root = _xml(text)
    if root is None or root.tag != "ownershipDocument":
        return None
    lots = []
    for tr in root.findall("./nonDerivativeTable/nonDerivativeTransaction"):
        if _t(tr, "transactionCoding/transactionCode").upper() != "P":
            continue
        shares = C.num(_t(tr, "transactionAmounts/transactionShares/value"))
        price = C.num(_t(tr, "transactionAmounts/transactionPricePerShare/value"))
        if shares is None or shares <= 0:
            continue
        lots.append((shares, price if price is not None and price > 0 else None, _iso(_t(tr, "transactionDate/value")),
                     _t(tr, "securityTitle/value")))
    if not lots:
        return None
    owners = root.findall("./reportingOwner")
    names = [_t(o, "reportingOwnerId/rptOwnerName") for o in owners]
    roles = [role_of(o.find("reportingOwnerRelationship")) for o in owners]
    shares = sum(s for s, _, _, _ in lots)
    priced = all(p is not None for _, p, _, _ in lots)
    value = sum(s * p for s, p, _, _ in lots) if priced else None
    dates = [d for _, _, d, _ in lots if d]
    return {
        "issuer": _t(root, "issuer/issuerName"), "ticker": _t(root, "issuer/issuerTradingSymbol").upper(),
        "issuer_cik": _t(root, "issuer/issuerCik"),
        "insider": "; ".join(n for n in names if n), "role": "; ".join(dict.fromkeys(r for r in roles if r)),
        "security": "; ".join(dict.fromkeys(t for _, _, _, t in lots if t)),
        "trade_date": max(dates) if dates else None, "lots": len(lots),
        "shares": shares, "value_usd": value, "price": value / shares if value is not None else None,
    }


def parse_index(text):
    """[(accession, filer cik, filed iso)] of the original Form 4 filings in a daily form index, each filing once."""
    out, seen = [], set()
    for line in str(text or "").splitlines():
        m = _IDX_LINE.match(line.rstrip())
        if not m or m.group("form") != "4":
            continue
        acc = m.group("path").rsplit("/", 1)[-1][:-4]
        if acc in seen:
            continue
        seen.add(acc)
        out.append((acc, m.group("path").split("/")[2], _iso(m.group("date"))))
    return out


def _qtr(day):
    return day.year, (day.month - 1) // 3 + 1


def index_days(today, n):
    """The newest n days that have a daily form index (this quarter's listing, then the quarter before)."""
    days = []
    y, q = _qtr(today)
    for _ in range(2):
        def run(y=y, q=q):
            got = _get(DAILY_DIR.format(y=y, q=q), parse="json")
            items = ((got or {}).get("directory") or {}).get("item") or []
            return sorted({m.group(1) for it in items for m in [re.fullmatch(r"form\.(\d{8})\.idx", str(it.get("name") or ""))] if m})
        try:
            names = C.cache(("sec_daily_dir", y, q), 1800, run)
        except C.CompositeError as e:
            if getattr(e, "http_status", None) not in (403, 404):
                raise
            names = []                              # a quarter not started yet on EDGAR
        days = sorted(set(days) | set(names), reverse=True)
        if len(days) >= n:
            break
        y, q = (y, q - 1) if q > 1 else (y - 1, 4)
    return days[:n]


def _day_path(d):
    return C.CACHE_DIR / f"sec_form4_{d}.json"


def _day_state(d):
    try:
        saved = json.loads(_day_path(d).read_text(encoding="utf-8"))
        if time.time() - float(saved["t"]) < DAY_TTL and isinstance(saved.get("v"), dict):
            return saved
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {"t": time.time(), "filings": None, "v": {}}


def _read_day(d, budget):
    """(the day's Form 4 count, {accession: purchase, None or {"failed": True}}, unread count, read now) after reading at
    most `budget` documents. Serialized per day so concurrent requests share saved progress without duplicating EDGAR traffic."""
    stop_at = C.time_left(None)
    wait_s = max(0.0, stop_at - 6) if stop_at is not None else 45.0
    lk = _file_lock(f"form4:{d}")
    if not lk.acquire(timeout=wait_s):
        with _lock:
            st = _day_state(d)
        if st.get("filings") is None:
            raise C.CompositeError(f"SEC Form 4 filings of {_iso(d)} are still being read; try again shortly.", kind="timeout")
        done = st["v"]
        return len(st["filings"]), done, sum(1 for f in st["filings"] if f[0] not in done), 0
    try:
        with _lock:
            st = _day_state(d)
        dirty = False
        if st.get("filings") is None:
            text = _get(DAILY_FORM.format(y=d[:4], q=(int(d[4:6]) - 1) // 3 + 1, d=d))
            st["filings"] = [list(f) for f in parse_index(text)]
            dirty = True
        done = st["v"]
        todo = [f for f in st["filings"] if f[0] not in done][:max(0, budget)]

        def one(f):
            acc, cik, filed = f
            try:
                txt = _get(f"{ARCHIVES}/data/{int(cik)}/{acc}.txt")
            except C.CompositeError as e:
                if C.kind_of(e) in ("rate_limited", "timeout") or getattr(e, "transient", False):
                    return acc, "skip"
                return acc, {"failed": True}
            got = parse_form4(txt)
            return acc, (dict(got, filed=filed, cik=cik) if got else None)

        rem = C.time_left(None)
        t_end = time.monotonic() + (rem - 6 if rem is not None else 45.0)
        i = read = 0
        if todo:
            with C.cf.ThreadPoolExecutor(max_workers=WORKERS) as ex:
                while i < len(todo) and time.monotonic() < t_end:
                    chunk = todo[i:i + WORKERS * 2]
                    i += len(chunk)
                    for acc, v in ex.map(one, chunk):
                        if v != "skip":
                            done[acc] = v
                            read += 1
        if dirty or read:
            st["t"] = st.get("t") or time.time()
            with _lock:
                done.update({k: v for k, v in _day_state(d)["v"].items() if k not in done})     # read meanwhile for another AI app
                C._write_json(_day_path(d), st)
        unread = sum(1 for f in st["filings"] if f[0] not in done)
        return len(st["filings"]), done, unread, read
    finally:
        lk.release()


def insider_buys(min_value=MIN_VALUE, days=1, **_):
    """Latest insider purchases, open-market or private (Form 4, code P) across all SEC issuers, at least min_value USD, newest first."""
    lo = C.num(min_value)
    if lo is None or lo < 0:
        raise _bad("Enter a minimum value in USD (0 or more).")
    n = C.num(days)
    if n is None or int(n) not in DAY_OPTIONS:
        raise _bad(f"Choose days: {', '.join(map(str, DAY_OPTIONS))}.")
    n = int(n)
    today = dt.datetime.now(dt.timezone.utc).date()
    return C.cache(("insider_buys", float(lo), n, today.isoformat()), VIEW_TTL, lambda: _buys(lo, n, today))


def _buys(lo, n, today):
    days = index_days(today, n)
    if not days:
        raise C.CompositeError("SEC EDGAR lists no daily form index for this quarter or the one before.", kind="upstream")
    rows, notes, budget, unpriced, total, left, read_days, last_err = [], [], READ_CAP, 0, 0, 0, [], None
    for d in days:
        try:
            count, done, unread, read = _read_day(d, budget)
        except C.CompositeError as e:
            if len(days) == 1:
                raise
            last_err = e
            C.partial_from(e, f"SEC Form 4 filings of {_iso(d)}")
            notes.append(f"{_iso(d)} could not be read: its filings are neither in the list nor in the count.")
            continue
        read_days.append(d)
        total += count
        left += unread
        budget -= read
        failed = sum(1 for v in done.values() if v and v.get("failed"))
        if unread:
            C.note_partial([f"the remaining {unread} of {count} Form 4 filings of {_iso(d)}"])
        if failed:
            notes.append(f"{failed} Form 4 filing(s) of {_iso(d)} could not be read.")
        for acc, v in done.items():
            if not v or v.get("failed"):
                continue
            if v.get("value_usd") is None:
                unpriced += 1
                continue
            if v["value_usd"] < lo:
                continue
            rows.append({"filing_date": v.get("filed"), "trade_date": v.get("trade_date"), "issuer": v.get("issuer"),
                         "ticker": None if v.get("ticker") in _NO_TICKER else v["ticker"], "insider": v.get("insider"), "role": v.get("role") or None,
                         "shares": v.get("shares"), "price": v.get("price"), "value_usd": v.get("value_usd"),
                         "lots": v.get("lots"), "security": v.get("security") or None, "document_url": filing_url(v["cik"], acc)})
    if not read_days:
        raise last_err
    rows.sort(key=lambda r: (r["filing_date"] or "", r["value_usd"] or 0), reverse=True)
    pct = 100 * (total - left) / total if total else 100.0
    if left:
        notes.insert(0, f"Scan {min(pct, 99.9):.1f}% complete: {total - left:,} of {total:,} Form 4 filings read. Each refresh reads up to {READ_CAP} more, so purchases can still be missing.")
    if unpriced:
        notes.append(f"{unpriced} purchase filing(s) without a price on every lot left out (value not computed).")
    out = {"results": rows, "sources": [SRC_INDEX], "currency": "USD", "as_of": _iso(read_days[0]), "scan": {"read": total - left, "total": total, "pct": pct},
           "convention": f"Open-market or private purchases (Form 4 code P, which does not tell the two apart) filed on {', '.join(_iso(d) for d in read_days)}: {total} original Form 4 "
                         f"filings; value = shares x price summed over the filing's purchase lots; price = value / shares; "
                         f"at least {lo:,.0f} USD. Amendments (4/A) not read."}
    if notes:
        out["notes"] = notes
    return out


# ---------------------------------------------------------------- Schedule 13D / 13G
def _tickers():
    def run():
        got = _get(TICKERS_URL, parse="json") or {}
        return {str(v.get("ticker") or "").upper(): str(v.get("cik_str") or "") for v in (got.values() if isinstance(got, dict) else [])}
    return C.cached_disk("sec_company_tickers", 86400, run)


def cik_for(sym):
    m = _tickers()
    s = sym.upper()
    for k in (s, s.replace(".", "-"), s.replace("-", ".")):
        if m.get(k):
            return m[k].zfill(10)
    return None


def _num(s):
    return C.num(str(s or "").replace(",", "").rstrip("%").strip())


def _joint(names):
    return names[0] + (f" (+{len(names) - 1} joint filer{'s' if len(names) > 2 else ''})" if len(names) > 1 else "")


def parse_schedule(text):
    """{filer, pct_class, shares, event_date} from a structured Schedule 13D / 13G primary_doc.xml; None when unreadable."""
    root = _xml(text)
    if root is None:
        return None
    people = []
    for p in root.iter("reportingPersonInfo"):                          # 13D
        people.append((_t(p, "reportingPersonName"), _num(_t(p, "percentOfClass")), _num(_t(p, "aggregateAmountOwned"))))
    for p in root.iter("coverPageHeaderReportingPersonDetails"):        # 13G
        people.append((_t(p, "reportingPersonName"), _num(_t(p, "classPercent")),
                       _num(_t(p, "reportingPersonBeneficiallyOwnedAggregateNumberOfShares"))))
    names = [n for n, _, _ in people if n]
    pct = shares = None
    item4 = root.find(".//items/item4")
    if item4 is not None and _num(_t(item4, "classPercent")) is not None:
        pct, shares = _num(_t(item4, "classPercent")), _num(_t(item4, "amountBeneficiallyOwned"))
        if shares is None:                                   # a sentence stands there: the count is on the cover pages
            shares = max((n for _, _, n in people if n is not None), default=None)
    elif people:
        top = max(people, key=lambda x: (x[1] is not None, x[1] or 0))  # the group total is the largest stake reported
        pct, shares = top[1], top[2]
    small = pct is None and any(str(x.text or "").strip().upper() in ("Y", "YES", "TRUE", "1") for x in root.iter("classOwnership5PercentOrLess"))
    filer = _joint(names) if names else _t(root, ".//item2/filingPersonName")
    ev = _t(root, ".//coverPageHeader/dateOfEvent") or _t(root, ".//coverPageHeader/eventDateRequiresFilingThisStatement")
    issuer = _t(root, ".//issuerInfo/issuerCIK") or _t(root, ".//issuerInfo/issuerCik")
    return {"filer": filer or None, "people": names, "pct_class": pct, "shares": shares, "event_date": _iso(ev), "subject": issuer.zfill(10) if issuer else None,
            "class": _class(_t(root, ".//securitiesClassTitle")) or None, "small": small,
            "cusip": next((c for c in (_cusip(x.text) for x in root.iter() if "cusip" in str(x.tag).lower()) if c), None)}


_PCT_ROW = re.compile(r"percent(?:age)?\s+of\s+class\s+represented\s+by\s+(?:the\s+)?amount\s+in\s+row[^%]{0,120}?(\d{1,3}(?:\.\d+)?|\.\d+)\s*%", re.I)
_SHARES_ROW = re.compile(r"aggregate\s+amount\s+(?:beneficially\s+)?owned\s+by\s+each\s+reporting\s+person\D{0,80}?(\d{1,3}(?:,\d{3})+|\d{4,})", re.I)


_PCT_ITEM = re.compile(r"(?:\bitem\s+11\s*:|percent(?:age)?\s+of\s+(?:the\s+)?class\s*:)[^%]{0,80}?(\d{1,3}(?:\.\d+)?|\.\d+)\s*%", re.I)
_SHARES_ITEM = re.compile(r"(?:\bitem\s+9\s*:|amount\s+beneficially\s+owned\s*:)\D{0,60}?(\d{1,3}(?:,\d{3})+|\d{4,})", re.I)


def parse_legacy(text):
    """(percent of class, shares) of a Schedule 13D / 13G filed as a document: the largest stake its cover pages state, (None, None) when they do not."""
    plain = " ".join(html.unescape(re.sub(r"<[^>]*>", " ", str(text or ""))).split())
    people = [m for m in _PCT_ROW.finditer(plain) if float(m[1]) <= 100]
    if not people:                                           # the cover page by item numbers only, or item 4 of the document
        shares = [_num(m[1]) for m in _SHARES_ITEM.finditer(plain)]
        said = [float(m[1]) for m in _PCT_ITEM.finditer(plain) if float(m[1]) <= 100]
        return (max(said), max(shares, default=None)) if said else (None, None)
    top = max(people, key=lambda m: float(m[1]))
    counts = [m for m in _SHARES_ROW.finditer(plain) if m.start() < top.start()]      # on the same cover page, a few lines up
    near = counts[-1] if counts and top.start() - counts[-1].start() < 900 and not _PCT_ROW.search(plain, counts[-1].start(), top.start()) else None
    return float(top[1]), _num(near[1]) if near else None


_COVER_NAME = re.compile(r"\bnames?\s+of\s+reporting\s+persons?\b[\s.:]*(?:\(?\s*(?:s\.s\.\s+or\s+)?i\.?r\.?s\.?\s+identification\s+nos?\.?\s+of\s+above\s+persons?(?:\s*\(entities\s+only\))?[\s.:)]*)?"
                         r"(\w.{1,300}?)\s*(?:\(?2[.)]*\s*)?check\s+the\s+appropriate", re.I)


def parse_legacy_people(text):
    """The reporting persons the cover pages of a Schedule 13D / 13G document name, in their order; [] when they do not."""
    plain = " ".join(re.sub(r"[\u200b\ufeff]", " ", html.unescape(re.sub(r"<[^>]*>", " ", str(text or "")))).split())
    names = [m[1].strip(" .-:") if not re.search(r"\b(?:inc|corp|ltd|co|l\.p|jr|sr|m\.d)\.$", m[1], re.I) else m[1] for m in _COVER_NAME.finditer(plain)]
    return list(dict.fromkeys(n if len(n) <= 90 else n[:90].rsplit(" ", 1)[0] + "…" for n in names if n))


_DATE = r"((?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+\d{4}|\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d\d-\d\d)"
_EVENT = re.compile(_DATE + r"[\s\-_=*]*\(?\s*date\s+of\s+(?:the\s+)?event|date\s+of\s+(?:the\s+)?event\s+which\s+requires\s+filing\s+(?:of\s+)?(?:this\s+)?(?:statement\s*)?\)?[\s:\-_]*" + _DATE, re.I)


def parse_legacy_event(text, filed):
    """The day a Schedule 13D / 13G document speaks of (its cover page's date of event); None when it does not say, or names one that cannot be."""
    plain = " ".join(re.sub(r"[\u200b\ufeff]", " ", html.unescape(re.sub(r"<[^>]*>", " ", str(text or "")))).split())
    m = _EVENT.search(plain)
    said = " ".join((m[1] or m[2]).replace(",", " ").split()) if m else ""
    for form in ("%B %d %Y", "%m/%d/%Y", "%Y-%m-%d"):
        try:
            day = dt.datetime.strptime(said, form).date().isoformat()
        except ValueError:
            continue
        late = (dt.date.fromisoformat(filed) - dt.timedelta(days=400)).isoformat() if filed else ""
        return day if late <= day <= str(filed or "9999") else None
    return None


UNLISTED_NOTE = "Later filings do not fit this count: a split is missing from the list of splits, or the filing has a slip. The count is not shown."
DEBT_NOTE = "The filing names a convertible note, not the shares: its count is not shown."
SPLIT_NOTE = "A split fell between the count and the filing, and the filing does not say which shares it counts."


_CUSIP = re.compile(r"\b((?:[0-9]{3}|[A-Z][0-9]{2})[0-9A-Z]{3})[ -]?([0-9A-Z]{2})[ -]?([0-9])\b")


def _cusip(text):
    """The first CUSIP number in a text; None for none or a row of zeros."""
    m = next((m for m in _CUSIP.finditer(str(text or "").upper()) if len(set(m[0])) > 2), None)
    return m[1] + m[2] + m[3] if m else None


def parse_legacy_paper(text):
    """(CUSIP number, class letter) of a Schedule 13D / 13G document's cover page; a letter only when it names one class."""
    plain = " ".join(html.unescape(re.sub(r"<[^>]*>", " ", str(text or ""))).split())
    at = re.search(r"\bcusip\b", plain, re.I)
    if not at:
        return None, None
    near = plain[max(0, at.start() - 200):at.end() + 80]
    numbers, letters = {"".join(m.groups()) for m in _CUSIP.finditer(near.upper()) if len(set(m[0])) > 2}, {m.upper() for m in re.findall(r"(?i)\bclass\s+([a-z])\b", near)}
    return numbers.pop() if len(numbers) == 1 else None, letters.pop() if len(letters) == 1 else None


def restated(rows, factor):
    """The rows with their share counts in today's shares. A split that fell between the event and the filing (or in the 60 days before one that gives no date)
    may or may not be in the count already: the reading whose shares and percent fit the company's other filings is taken, no count when neither does."""
    def readings(r):
        filed = r["filing_date"]
        day = r["event_date"] or filed and (dt.date.fromisoformat(filed) - dt.timedelta(days=60)).isoformat()
        return r["shares"] * factor(min(day, filed) if day and filed else day or filed), r["shares"] * factor(filed)

    both = [readings(r) if r["shares"] else None for r in rows]
    sure = [(r["filing_date"] or "", r.get("class"), b[1] / r["pct_class"]) for r, b in zip(rows, both) if b and b[0] == b[1] and (r["pct_class"] or 0) >= 1]
    out = []
    for r, b in zip(rows, both):
        if not b or b[0] == b[1]:
            out.append(dict(r, shares=b[0]) if b else r)
            continue
        peers = [s for s in sure if s[1] == r.get("class")] or [s for s in sure if s[1] is None or r.get("class") is None]
        near = min((s for s in peers if abs(_days(s[0]) - _days(r["filing_date"])) <= 365), key=lambda s: abs(_days(s[0]) - _days(r["filing_date"])), default=None)
        fits = sorted((abs(math.log(x / r["pct_class"] / near[2])), x) for x in b) if near and r["pct_class"] else None
        shares = fits[0][1] if fits and fits[0][0] < 0.4 * abs(math.log(b[0] / b[1])) else None
        out.append(dict(r, shares=shares, note=r.get("note") or (SPLIT_NOTE if shares is None else None)))
    out = [dict(r, shares=None, note=r.get("note") or DEBT_NOTE) if _is_debt(r.get("cusip")) and r["shares"] else r for r in out]
    named = any(r.get("class") for r in out)                 # several classes: a filing that names none could be of either

    def unlisted(r):
        """Whether the company had a fifth of the shares in a later filing, and the filings of the half year after that one agree that it had far fewer (one slip proves nothing)."""
        later = [s for s in out if _whole(s) and (s["filing_date"] or "") > (r["filing_date"] or "") and s.get("class") == r.get("class") and (s.get("class") or not named)]
        for s in later:
            if _whole(s) < 0.2 * _whole(r):
                after = [_whole(x) for x in later if x is not s and 0 <= _days(x["filing_date"]) - _days(s["filing_date"]) <= 180]
                if after and statistics.median(after) < 0.7 * _whole(r):
                    return True
        return False

    return [dict(r, shares=None, note=r.get("note") or UNLISTED_NOTE) if _whole(r) and unlisted(r) else r for r in out]


def _days(day):
    return dt.date.fromisoformat(day).toordinal() if day else 0


def parse_header_filer(text):
    """The first FILED-BY company name of an EDGAR filing header (.hdr.sgml)."""
    m = re.search(r"<FILED-BY>.*?<CONFORMED-NAME>([^\r\n<]+)", str(text or ""), re.S)
    return m.group(1).strip() if m else None


def list_13(sub, limit):
    """The newest Schedule 13D / 13G filings about a company in a submissions JSON's recent list: [(form, filed, accession, primary doc)].
    The list also holds those the company made about others (its stakes): only a filing about it carries its own file number, 005-..."""
    r = ((sub or {}).get("filings") or {}).get("recent") or {}
    forms, numbers = r.get("form") or [], r.get("fileNumber") or []
    about = [str(n or "").startswith("005-") for n in numbers] if len(numbers) == len(forms) else []
    about = about if any(a and _FORM_13.match(str(f or "").strip()) for a, f in zip(about, forms)) else [True] * len(forms)
    out = []
    for i, f in enumerate(forms):
        if about[i] and _FORM_13.match(str(f or "").strip()):
            out.append((str(f).strip(), _iso((r.get("filingDate") or [None] * len(forms))[i]),
                        str((r.get("accessionNumber") or [""] * len(forms))[i]), str((r.get("primaryDocument") or [""] * len(forms))[i])))
    out.sort(key=lambda x: (x[1] or "", x[2]), reverse=True)
    return out[:limit]


def _since(cik, start):
    """(submissions JSON of a company with its lists reaching back to start, whether they do). The first list ends after a year or 1,000 filings; older ones are files of their own."""
    sub = C.cached_disk(f"sec_submissions_{cik}", 6 * 3600, lambda: _get(SUBMISSIONS.format(cik=cik), parse="json"))
    filings = (sub or {}).get("filings") or {}
    recent = filings.get("recent") or {}
    older = sorted((f for f in filings.get("files") or [] if str(f.get("filingTo") or "") >= start and re.fullmatch(r"CIK\d{10}-submissions-\d+\.json", str(f.get("name") or ""))),
                   key=lambda f: f["filingTo"], reverse=True)
    if not older:
        return sub, True
    whole, reached = {k: list(v) for k, v in recent.items() if isinstance(v, list)}, len(older) <= OLDER_LISTS
    for f in older[:OLDER_LISTS]:
        try:
            more = C.cached_disk(f"sec_submissions_{f['name'][3:-5]}", 30 * 86400, lambda f=f: _get(SUBMISSIONS.rsplit("/", 1)[0] + "/" + f["name"], parse="json"))
        except C.CompositeError as e:
            C.partial_from(e, "the company's older filings")
            reached = False
            break
        n = len(more.get("form") or [])
        for k in whole:
            col = more.get(k) or []
            whole[k] += col if len(col) == n else [None] * n
    return dict(sub, filings=dict(filings, recent=whole)), reached


def _read_13(cik, form, acc, doc, filed=None):
    base = f"{ARCHIVES}/data/{int(cik)}/{acc.replace('-', '')}"
    if form.startswith("SCHEDULE"):
        got = parse_schedule(_get(f"{base}/{doc.rsplit('/', 1)[-1] or 'primary_doc.xml'}"))
        if got is None:
            return {"filer": None, "pct_class": None, "shares": None, "event_date": None,
                    "note": "The structured document could not be read: open the filing."}
        return dict(got, note=SMALL_STAKE if got["small"] else None)
    head = _get(f"{base}/{acc}.hdr.sgml")
    name, subject = parse_header_filer(head), re.search(r"<SUBJECT-COMPANY>.*?<CONFORMED-NAME>([^\r\n<]+)(?:\s*<CIK>(\d+))?", head or "", re.S)
    if name and subject and name == subject.group(1).strip():
        name = None                                         # sent in through the company's own account: who holds is in the document
    page = _get(f"{base}/{doc.rsplit('/', 1)[-1]}") if doc else ""
    pct, shares = parse_legacy(page)
    people = [name] if name else parse_legacy_people(page)
    cusip, letter = parse_legacy_paper(page)
    return {"filer": _joint(people) if people else None, "people": people, "pct_class": pct, "shares": shares,
            "event_date": parse_legacy_event(page, filed), "subject": subject[2].zfill(10) if subject and subject[2] else None, "class": letter, "cusip": cusip, "note": None if pct is not None else LEGACY_NOTE}


def _holder_key(name):
    """One key for the ways a filer is written: 'VANGUARD GROUP INC' and 'The Vanguard Group'; 'ICAHN CARL C' and 'Carl C. Icahn'."""
    words = re.sub(r"[^a-z0-9]+", " ", str(name or "").lower().replace(".", "")).split()
    kept = [w for w in words if len(w) > 1 and w not in ("the", "inc", "llc", "lp", "llp", "ltd", "corp", "corporation", "co", "company", "plc", "limited", "sa", "ag", "nv", "jr", "sr", "dr", "md", "phd", "esq", "cfa", "ii", "iii", "iv")]
    return " ".join(sorted(kept or words))


_FIRM = re.compile(r"\b(funds?|capital|partners?|management|group|trust|trustees?|holdings?|advis[eo]rs?|investors?|investments?|bank|associates|financial|international|estate|foundation|"
                   r"ventures?|asset|securities|equity|global|family|master|enterprises|gp|plan|insurance|life|sciences|therapeutics|pharma|technologies|systems)\b")


def same_holder(a, b):
    """Whether two holder keys are one: the same words, or a person written with and without a middle name."""
    if a == b:
        return True
    x, y = set(a.split()), set(b.split())
    return min(len(x), len(y)) >= 2 and (x <= y or y <= x) and abs(len(x) - len(y)) == 1 and not _FIRM.search(a) and not _FIRM.search(b)


def _whole(r):
    """What a filing's shares and percent make of the company's own count, in hundredths; 0 when they do not say."""
    return (r["shares"] or 0) / r["pct_class"] if (r["pct_class"] or 0) >= 0.1 else 0


def _apart(a, b):
    """Whether two filings' share counts cannot be of one basis: for their percents the company would have five times as many shares in one (a split nobody listed)."""
    x, y = _whole(a), _whole(b)
    return bool(x and y) and not 0.2 < x / y < 5


def by_class(rows):
    """The rows with the class of shares of each. Many filers write 'Common Stock' for every class of a company: where filings of one time carry different CUSIP
    numbers these tell the classes apart, by the letter another filing gives for the number. A number that only follows another (after a split) is the same class."""
    spans, letters = {}, {}
    for r in rows:
        c = r.get("cusip")
        if c:
            first, last = spans.get(c, ("9999", ""))
            spans[c] = (min(first, r["filing_date"] or "9999"), max(last, r["filing_date"] or ""))
            if r.get("class"):
                letters.setdefault(c, []).append(r["class"])

    def together(a, b):
        return _days(min(spans[a][1], spans[b][1])) - _days(max(spans[a][0], spans[b][0])) > 120 or any(
            x.get("cusip") == a and y.get("cusip") == b and set(x.get("people") or [x["filer"]]) & set(y.get("people") or [y["filer"]]) and abs(_days(x["filing_date"]) - _days(y["filing_date"])) <= 10
            for x in rows for y in rows)

    several = {c for c in spans for d in spans if any(r.get("class") for r in rows) and c != d and c[:6] == d[:6] and not _is_debt(c) and not _is_debt(d) and together(c, d)}
    return [dict(r, **{"class": statistics.mode(letters[r["cusip"]]) if letters.get(r["cusip"]) else f"CUSIP {r['cusip']}"}) if r.get("cusip") in several else r for r in rows]


def _is_debt(cusip):
    """Whether a CUSIP is of a bond or note: letters in its seventh and eighth place, where shares have digits."""
    return bool(cusip) and cusip[6:8].isalpha()


def latest_13(rows):
    """The newest filing of each holder, with its percent before; rows: newest first. Joint filers are one holder: a filing belongs to the holder one of its
    persons filed with later. Each class of shares is a stake of its own (a filing from before December 2024 does not say which: it counts when there is one only).
    Two filers that state the same shares and percent have one stake. Those of 5% or more come first, 13D before 13G, then those that fell under it, last those with nothing left."""
    groups = []
    for r in rows:
        keys, cls = {k for k in map(_holder_key, r.get("people") or [r["filer"]]) if k} or {r["document_url"]}, r.get("class")
        mine = [g for g in groups if any(same_holder(a, b) for a in g[0] for b in keys)]
        same = [g for g in mine if cls is None or g[1].get("class") in (None, cls)]
        got = same[0] if len(same) == 1 or same and cls else None
        if got is None and same:
            continue                                         # it could be either class
        if got is None:
            twin = next((g for g in groups if r["shares"] and r["pct_class"] and g[2] == (r["shares"], r["pct_class"], cls)), None)
            if twin:
                twin[0].update(keys)
                twin[1]["note"] = f"{r['filer']} reports the same shares in a filing of {r['filing_date']}: one stake."
                continue
            groups.append([keys, dict(r, pct_prev=None, pct_chg=None, shares_chg=None), (r["shares"], r["pct_class"], cls)])
            continue
        got[0].update(keys)
        top = got[1]
        if top["pct_prev"] is None and r["pct_class"] is not None:
            top["pct_prev"] = r["pct_class"]
            top["pct_chg"] = top["pct_class"] - r["pct_class"] if top["pct_class"] is not None else None
            top["shares_chg"] = top["shares"] - r["shares"] if top["shares"] is not None and r["shares"] is not None and not _apart(top, r) else None
            if not r["filer"] or r["filer"] == NAMELESS:     # it need not be the same one
                top["pct_prev"] = top["pct_chg"] = top["shares_chg"] = None
    return sorted((g[1] for g in groups), key=lambda r: (not has_left(r), (r["pct_class"] or 0) >= 5, r["kind"].startswith("13D"), r["pct_class"] or 0, r["filing_date"] or ""), reverse=True)


def has_left(r):
    """Whether a filing reports that nothing is held any more."""
    return not r["pct_class"] and not r["shares"] and (r["pct_class"] == 0 or r["shares"] == 0)


def readable_13(r, newest):
    """A row with the holder's name in its readable form; newest: the row stands for the holder, who may have left."""
    return N.shown(r, filer=N.person(r["filer"]), **(dict(kind="Left", pct_class="none", shares="none") if newest and has_left(r) else {}))


def schedule_13d(symbol="AAPL", limit=LIMIT_13D, show="holders", **_):
    """A company's Schedule 13D / 13G filings by 5%+ holders: the newest of each holder, or all of them, newest first."""
    show = str(show or "holders").strip().lower()
    if show not in SHOW_13:
        raise _bad(f"Choose what to show: {', '.join(SHOW_13)}.")
    sym = (C._syms(symbol, 1) or [""])[0]
    if not sym:
        raise _bad("Enter a ticker (U.S. SEC filer).")
    C.us_only(sym, "SEC EDGAR Schedule 13D / 13G")
    n = C.num(limit)
    n = int(min(max(n, 1), 40)) if n is not None else LIMIT_13D
    since = (dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=YEARS_13 * 365)).isoformat()
    out = dict(C.cache(("schedule_13d", sym, n, show), VIEW_TTL, lambda: _schedule(sym, n, since, show == "holders")))
    if show == "holders" and out["results"]:
        unread = sum(r["note"] == UNREAD for r in out["results"])
        if unread == len(out["results"]):
            raise C.CompositeError(f"The Schedule 13D and 13G filings about {sym} are still being read from SEC EDGAR: refresh in a minute.", kind="timeout")
        if unread:
            out["notes"] = [f"{unread} filing(s) are not read yet: a holder may be missing. Refresh in a minute.", *out.get("notes", [])]
        out["unread"] = unread
        nameless = sum(not r["filer"] and r["note"] != UNREAD for r in out["results"])
        out["results"] = latest_13([r if r["filer"] else dict(r, filer=NAMELESS, people=[NAMELESS]) for r in out["results"] if r["note"] != UNREAD])
        if out.pop("as_reported", False):                    # a split could stand between two counts
            out["results"] = [dict(r, shares_chg=None) for r in out["results"]]
        if nameless > 1:
            out["notes"] = [*out.get("notes", []), f"{nameless} filings do not name their holder in the header: the newest is shown, the others are under All filings."]
    out.pop("as_reported", None)
    out["results"] = [readable_13({k: v for k, v in r.items() if k not in ("people", "cusip")}, show == "holders") for r in out["results"]]
    return out


def _documents(name, what, found, key, read):
    """{accession: read(filing)} of the filings found, each read once and kept in local/cache/<name>.json. One that fails is left out and makes the
    answer partial. key(filing) -> accession."""
    path = C.CACHE_DIR / f"{name}.json"
    stop_at = C.time_left(None)
    lk = _file_lock(name)
    if not lk.acquire(timeout=max(0.0, stop_at - 6) if stop_at is not None else 45.0):
        raise C.CompositeError(f"{what} are still being read; try again shortly.", kind="timeout")
    try:
        def read_saved():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                return data if isinstance(data, dict) else {}
            except (OSError, ValueError):
                return {}

        with _lock:
            saved = read_saved()

        def one(f):
            acc = key(f)
            if acc in saved:
                return acc, saved[acc], False
            try:
                return acc, read(f), True
            except C.CompositeError as e:
                C.partial_from(e, f"SEC filing {acc}")
                return acc, None, False

        with C.cf.ThreadPoolExecutor(max_workers=WORKERS) as ex:
            res = list(ex.map(one, found))
        fetched = {acc: v for acc, v, fresh in res if fresh and v is not None}
        if fetched:
            with _lock:
                cur = read_saved()
                cur.update(fetched)
                C._write_json(path, cur)
        return {acc: v for acc, v, _ in res if v is not None}
    finally:
        lk.release()


def _schedule(sym, n, start, recent):
    cik = cik_for(sym)
    if not cik:
        raise C.CompositeError(f"{sym} is not in SEC EDGAR's company ticker list.", kind="not_covered")
    (sub, reached), since = _since(cik, start), start if recent else ""
    every = list_13(sub, 10 ** 6)
    found = [f for f in every if (f[1] or "") >= since][:n]
    src = C.src("SEC EDGAR", f"{sym} Schedule 13D / 13G filings (submissions list; structured primary_doc.xml since Dec 2024, "
                             f"filing header and cover page before)", f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type=SC+13&dateb=&owner=include&count=40")
    if not found:
        return {"results": [], "sources": [src],
                "as_of_na": f"No Schedule 13D or 13G about {sym} since {since}: {len(every)} older filing(s) are under All filings." if every else
                f"No Schedule 13D or 13G filings about {sym} among its latest {len(((sub or {}).get('filings') or {}).get('recent', {}).get('form') or [])} EDGAR filings."}
    got = _documents(f"sec_13dg{PARSER_13}_{cik}", f"SEC Schedule 13D / 13G filings for {sym}", found, lambda f: f[2], lambda f: _read_13(cik, f[0], f[2], f[3], f[1]))
    rows = []
    for form, filed, acc, _doc in found:
        v = got.get(acc) or {"filer": None, "pct_class": None, "shares": None, "event_date": None, "note": UNREAD}
        if v.get("subject") and v["subject"] != cik:         # the company's own stake in another one
            continue
        rows.append({"filing_date": filed, "form": form, "kind": "13D (active)" if "13D" in form else "13G (passive)",
                     "filer": v.get("filer"), "people": v.get("people"), "class": v.get("class"), "cusip": v.get("cusip"), "pct_class": v.get("pct_class"), "shares": v.get("shares"),
                     "event_date": v.get("event_date"), "note": v.get("note"), "document_url": filing_url(cik, acc)})
    rows = by_class(rows)
    from composite.equity import insiders                    # imported late: it imports this module
    as_reported = False
    try:
        factor = insiders._factors(valuation._splits(sym, ttl=86400))
        rows = restated(rows, factor)
    except C.CompositeError as e:
        as_reported = True
        C.partial_from(e, "stock splits (Yahoo Finance): share counts are as reported")
    recents, notes = sum((f[1] or "") >= since for f in every), []
    if recents > len(found):
        notes.append(f"The {len(found)} newest of {recents} filings are read, back to {found[-1][1]}: a holder that has not filed since may be missing.")
    if len(every) > recents:
        notes.append(f"{len(every) - recents} filing(s) older than {YEARS_13} years are under All filings: a holder that has not filed since may still hold.")
    if not reached:
        notes.append("The company makes so many filings that its lists do not reach back three years here: a holder that filed long ago may be missing.")
    if not rows:
        return {"results": [], "sources": [src], **({"notes": notes} if notes else {}), "as_of_na": f"No Schedule 13D or 13G about {sym}: those found are about its own stakes in other companies."}
    return {"results": rows, "sources": [src], "as_of": C.newest_date([r["filing_date"] for r in rows]), **({"notes": notes} if notes else {}), **({"as_reported": True} if as_reported else {}),
            "convention": "Percent of class and shares as the filer reports them on the cover page (the largest joint filer's "
                          "stake, which is the group total), share counts restated for splits since; blank where a filing from before December 2024 does not state them in the usual words. 13D: the holder may "
                          "seek influence; 13G: it says it does not. A stake that falls under 5% is reported once, then no longer."}


# ---------------------------------------------------------------- Form 144: proposed sales
def parse_144(text):
    """The proposed sales of one Form 144, a dict per class of security: [] for a filing without them. A page that is no EDGAR filing (maintenance, a
    refusal sent as a page) is an error, so that it is asked for again."""
    root = _xml(text)
    if root is None or root.tag != "edgarSubmission":
        raise C.CompositeError("SEC EDGAR returned an unreadable Form 144.", kind="upstream")
    info = root.find(".//issuerInfo")
    if info is None:
        return []
    n = lambda el, path: _num(_t(el, path))  # noqa: E731
    sold = [n(x, "amountOfSecuritiesSold") for x in root.iter("securitiesSoldInPast3Months")]
    plans = [d for d in (_iso(x.text) for x in root.iter("planAdoptionDate")) if d]
    how = dict.fromkeys(_t(x, "natureOfAcquisitionTransaction") for x in root.iter("securitiesToBeSold"))
    base = {"replaces": _t(root, ".//previousAccessionNumber") or None, "issuer_cik": _t(info, "issuerCik").zfill(10), "seller": _t(info, "nameOfPersonForWhoseAccountTheSecuritiesAreToBeSold") or None,
            "relationship": ", ".join(dict.fromkeys(x.text.strip() for x in info.iter("relationshipToIssuer") if x.text and x.text.strip())) or None,
            "acquired_by": "; ".join(h for h in how if h) or None, "plan_date": max(plans) if plans else None,
            "sold_3m": sum(x for x in sold if x is not None) if sold and any(x is not None for x in sold) else
            0.0 if _flag(root, ".//nothingToReportFlagOnSecuritiesSoldInPast3Months") else None}
    out = []
    for x in root.iter("securitiesInformation"):
        shares, value, count = n(x, "noOfUnitsSold"), n(x, "aggregateMarketValue"), n(x, "noOfUnitsOutstanding")
        out.append(dict(base, security=_t(x, "securitiesClassTitle") or None, shares=shares, value_usd=value, sale_date=_iso(_t(x, "approxSaleDate")),
                        price=value / shares if shares and value and shares > 0 else None, pct_out=100 * shares / count if shares and count and count > 0 else None,
                        broker=_t(x, "brokerOrMarketmakerDetails/name") or None))
    return out


def _class(title):
    """'Class A Common Stock' and 'Common Class A' -> 'A'; 'Common', 'Common Stock, par value $0.01' -> ''."""
    m = re.search(r"(?i)\bclass\s+([a-z])\b", title or "")
    return m[1].upper() if m else ""


def _odd_prices(rows):
    """Rows whose value / shares is under half or over twice the median of at least three other notices of the same class filed within 30 days."""
    out = []
    for r in rows:
        day = dt.date.fromisoformat(r["filing_date"])
        near = [x["price"] for x in rows if x["price"] and x["document_url"] != r["document_url"] and _class(x["security"]) == _class(r["security"])
                and abs((dt.date.fromisoformat(x["filing_date"]) - day).days) <= 30]
        if r["price"] and len(near) >= 3 and not 0.5 <= r["price"] / statistics.median(near) <= 2:
            out.append(r)
    return out


def form_144(symbol="AAPL", **_):
    """Proposed sales of a company's stock by insiders and other affiliates (Form 144) over the last twelve months, newest first."""
    sym = (C._syms(symbol, 1) or [""])[0]
    if not sym:
        raise _bad("Enter a ticker (U.S. SEC filer).")
    C.us_only(sym, "SEC EDGAR Form 144")
    answer = C.cache(("form_144", sym), VIEW_TTL, lambda: _proposed(sym))
    # Use one SEC lookup for both class spellings, but echo the requested
    # ticker in an empty result without changing the cached answer.
    requested = str(symbol).strip().upper()
    if requested != sym and requested.replace(".", "-") == sym and answer.get("as_of_na"):
        return dict(answer, as_of_na=answer["as_of_na"].replace(f"about {sym} ", f"about {requested} "))
    return answer


def _proposed(sym):
    cik = cik_for(sym)
    if not cik:
        raise C.CompositeError(f"{sym} is not in SEC EDGAR's company ticker list.", kind="not_covered")
    today = dt.datetime.now(dt.timezone.utc).date()
    start = today - dt.timedelta(days=DAYS_144)

    def search():
        got = C.fetch(f"{EFTS}?forms=144&ciks={cik}&dateRange=custom&startdt={start}&enddt={today}", provider="sec_efts", parse="json", ua=SEC_UA)
        hits = (got or {}).get("hits") if isinstance(got, dict) else None
        if not isinstance(hits, dict) or not isinstance(hits.get("hits"), list):
            raise C.CompositeError("SEC EDGAR's search returned an unreadable answer.", kind="upstream")
        return {"total": hits.get("total"), "hits": [{"_id": h.get("_id"), "_source": {k: (h.get("_source") or {}).get(k) for k in ("adsh", "form", "file_date")}} for h in hits["hits"]]}
    hits = C.cached_disk(f"sec_144_list_{cik}", VIEW_TTL, search)             # kept: the search often fails, the last list is then shown with its age
    found = {}
    for h in hits["hits"]:
        x = h.get("_source") or {}
        if x.get("adsh") and _iso(x.get("file_date")):
            found.setdefault(x["adsh"], (str(x.get("form") or "144"), _iso(x["file_date"]), x["adsh"], str(h.get("_id") or "").partition(":")[2] or "primary_doc.xml"))
    listed = sorted(found.values(), key=lambda f: (f[1], f[2]), reverse=True)
    total = max(int(C.num((hits.get("total") or {}).get("value")) or 0), len(listed))
    src = C.src("SEC EDGAR", f"{sym} Form 144 notices of proposed sale", f"https://www.sec.gov/edgar/search/#/forms=144&ciks={cik}")
    docs = _documents(f"sec_144_{PARSER_144}_{cik}", f"Form 144 notices for {sym}", listed[:LIMIT_144], lambda f: f[2],
                      lambda f: parse_144(_get(f"{ARCHIVES}/data/{int(cik)}/{f[2].replace('-', '')}/{f[3].rsplit('/', 1)[-1]}")))
    replaced = {x["replaces"] for lines in docs.values() for x in lines[:1] if x["replaces"]}          # by a later 144/A
    rows, unread, other, void = [], 0, 0, 0
    for form, filed, acc, _doc in listed[:LIMIT_144]:
        lines = docs.get(acc)
        if lines and lines[0]["issuer_cik"] != cik:         # the company is the seller here, of another company's stock
            other += 1
            continue
        if acc in replaced or (lines and form.endswith("/A") and not any(v["shares"] for v in lines)):
            void += acc in replaced                         # by a later notice; the one that only withdraws it says nothing more
            continue
        if not lines:
            unread += 1
            lines = [{}]
        for v in lines:
            rows.append({"filing_date": filed, "sale_date": v.get("sale_date"), "seller": v.get("seller"), "relationship": v.get("relationship"), "shares": v.get("shares"),
                         "value_usd": v.get("value_usd"), "price": v.get("price"), "pct_out": v.get("pct_out"), "sold_3m": v.get("sold_3m"), "plan_date": v.get("plan_date"),
                         "acquired_by": v.get("acquired_by"), "broker": v.get("broker"), "security": v.get("security"), "form": form, "document_url": filing_url(cik, acc)})
    notes = []
    if total > LIMIT_144:
        start = listed[LIMIT_144 - 1][1]
        notes.append(f"The {LIMIT_144} newest of {total} notices of the last twelve months are read, back to {start}.")
    if other:
        notes.append(f"{other} notice(s) in which {sym} itself is the seller, of another company's stock, are left out.")
    if void:
        notes.append(f"{void} notice(s) replaced or withdrawn by a later one (144/A) are left out.")
    if not rows:
        return {"results": [], "sources": [src], "currency": "USD", "as_of_na": f"No Form 144 notice about {sym} since {start}.", **({"notes": notes} if notes else {})}
    if unread:
        notes.append(f"{unread} notice(s) could not be read as data: open the filing.")
    odd = _odd_prices(rows)
    if odd:
        notes.append("Stated value and shares give a price far from the other notices of those weeks (an error in the filing, or a stock split in between): " + ", ".join(f"{N.person(r['seller'])} on {r['filing_date']} ({r['price']:,.2f} USD)" for r in odd[:4]) + ".")
    out = {"results": [N.shown(r, seller=N.person(r["seller"])) for r in rows], "sources": [src], "currency": "USD", "as_of": C.newest_date([r["filing_date"] for r in rows]),
           "convention": f"Proposed sales, not confirmed executions: a Form 144 announces an intention, and the sale may be smaller, later or never happen (sales by "
                         f"officers and directors are confirmed on Form 4). Since {start}. Shares and value as the seller states them; price = value / shares."}
    if notes:
        out["notes"] = notes
    return out


def static_sources(name=None, p=None):
    if name == "insider_buys":
        return [SRC_INDEX]
    if name == "form_144":
        return [C.src("SEC EDGAR", "Form 144 notices of proposed sale", "https://www.sec.gov/edgar/search/#/forms=144")]
    sym = (C._syms((p or {}).get("symbol") or "AAPL", 1) or ["AAPL"])[0]
    return [C.src("SEC EDGAR", f"{sym} Schedule 13D / 13G filings", "https://www.sec.gov/edgar/search/")]
