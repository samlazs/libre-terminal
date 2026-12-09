"""SEC EDGAR ownership feeds read straight from EDGAR (no key): the market-wide latest insider buys and a company's
Schedule 13D / 13G filings.

/x/insider_buys    Open-market purchases (Form 4 transaction code P) across all issuers, from the EDGAR daily form index
                   (www.sec.gov/Archives/edgar/daily-index/YYYY/QTRn/form.YYYYMMDD.idx: every original Form 4 filed that
                   day) and each filing's complete submission text (the ownershipDocument XML inside it). Per filing the
                   P lots of the non-derivative table are summed: shares = sum of lot shares; value_usd = sum of lot
                   shares x lot price; price = value_usd / shares (the share-weighted average). A lot without a price
                   leaves the filing's value blank (never guessed) and the filing out of the size screen. Amendments
                   (4/A) are not read. A day's filings are read at most READ_CAP per request (SEC fair access: about
                   9 requests a second); what is read is saved per day, so later requests continue where the last one
                   stopped, and an unfinished day makes the answer partial.
/x/schedule_13d    A company's Schedule 13D (active) and 13G (passive) beneficial-ownership filings by 5%+ holders, from
                   the company's EDGAR submissions list. Filings in the structured format (form SCHEDULE 13D / 13G, since
                   December 2024) give the filer, percent of class and shares from primary_doc.xml; older ones (SC 13D /
                   SC 13G) give only the filer, from the filing header, and leave percent and shares blank with a note.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import threading
import time
import xml.etree.ElementTree as ET

import composite as C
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
LIMIT_13D = 20
_FORM_13 = re.compile(r"^(SC 13[DG]|SCHEDULE 13[DG])(/A)?$")
_IDX_LINE = re.compile(r"^(?P<form>\S+(?: \S+)*)\s{2,}(?P<name>.*?)\s+(?P<cik>\d+)\s+(?P<date>\d{8})\s+(?P<path>edgar/data/\S+\.txt)\s*$")
_lock = threading.Lock()
_file_locks: dict[str, threading.Lock] = {}


def _file_lock(key: str) -> threading.Lock:
    with _lock:
        lk = _file_locks.get(key)
        if lk is None:
            lk = _file_locks[key] = threading.Lock()
        return lk

SRC_INDEX = C.src("SEC EDGAR", "daily form index and Form 4 filings (ownershipDocument XML), transaction code P", ARCHIVES + "/daily-index/")
LEGACY_NOTE = "Filed before the structured Schedule 13D/G format (December 2024): percent and shares are in the document only."


def _bad(msg):
    return C.CompositeError(msg, kind="input", status=400)


def _get(url, parse="text"):
    return C.fetch(url, provider=PROVIDER, parse=parse, ua=SEC_UA)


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


# ---------------------------------------------------------------- Form 4: open-market purchases
def role_of(rel) -> str:
    out = []
    if _flag(rel, "isOfficer"):
        out.append(_t(rel, "officerTitle") or "Officer")
    if _flag(rel, "isDirector"):
        out.append("Director")
    if _flag(rel, "isTenPercentOwner"):
        out.append("10% owner")
    if _flag(rel, "isOther"):
        out.append(_t(rel, "otherText") or "Other")
    return ", ".join(dict.fromkeys(out))


def parse_form4(text):
    """The open-market purchases (code P) of one Form 4, summed; None when it has none or is not a Form 4."""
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
                C._write_json(_day_path(d), st)
        unread = sum(1 for f in st["filings"] if f[0] not in done)
        return len(st["filings"]), done, unread, read
    finally:
        lk.release()


def insider_buys(min_value=MIN_VALUE, days=1, **_):
    """Latest open-market insider purchases (Form 4, code P) across all SEC issuers, at least min_value USD, newest first."""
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
    rows, notes, budget, unpriced, total, read_days, last_err = [], [], READ_CAP, 0, 0, [], None
    for d in days:
        try:
            count, done, unread, read = _read_day(d, budget)
        except C.CompositeError as e:
            if len(days) == 1:
                raise
            last_err = e
            C.partial_from(e, f"SEC Form 4 filings of {_iso(d)}")
            continue
        read_days.append(d)
        total += count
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
                         "ticker": v.get("ticker") or None, "insider": v.get("insider"), "role": v.get("role") or None,
                         "shares": v.get("shares"), "price": v.get("price"), "value_usd": v.get("value_usd"),
                         "lots": v.get("lots"), "security": v.get("security") or None, "document_url": filing_url(v["cik"], acc)})
    if not read_days:
        raise last_err
    rows.sort(key=lambda r: (r["filing_date"] or "", r["value_usd"] or 0), reverse=True)
    if unpriced:
        notes.append(f"{unpriced} purchase filing(s) without a price on every lot left out (value not computed).")
    out = {"results": rows, "sources": [SRC_INDEX], "currency": "USD", "as_of": _iso(read_days[0]),
           "convention": f"Open-market purchases (Form 4 code P) filed on {', '.join(_iso(d) for d in read_days)}: {total} original Form 4 "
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
    elif people:
        top = max(people, key=lambda x: (x[1] is not None, x[1] or 0))  # the group total is the largest stake reported
        pct, shares = top[1], top[2]
    filer = names[0] if names else _t(root, ".//item2/filingPersonName")
    if len(names) > 1:
        filer += f" (+{len(names) - 1} joint filer{'s' if len(names) > 2 else ''})"
    ev = _t(root, ".//coverPageHeader/dateOfEvent") or _t(root, ".//coverPageHeader/eventDateRequiresFilingThisStatement")
    return {"filer": filer or None, "pct_class": pct, "shares": shares, "event_date": _iso(ev)}


def parse_header_filer(text):
    """The first FILED-BY company name of an EDGAR filing header (.hdr.sgml)."""
    m = re.search(r"<FILED-BY>.*?<CONFORMED-NAME>([^\r\n<]+)", str(text or ""), re.S)
    return m.group(1).strip() if m else None


def list_13(sub, limit):
    """The newest Schedule 13D / 13G filings in a submissions JSON's recent list: [(form, filed, accession, primary doc)]."""
    r = ((sub or {}).get("filings") or {}).get("recent") or {}
    forms = r.get("form") or []
    out = []
    for i, f in enumerate(forms):
        if _FORM_13.match(str(f or "").strip()):
            out.append((str(f).strip(), _iso((r.get("filingDate") or [None] * len(forms))[i]),
                        str((r.get("accessionNumber") or [""] * len(forms))[i]), str((r.get("primaryDocument") or [""] * len(forms))[i])))
    out.sort(key=lambda x: (x[1] or "", x[2]), reverse=True)
    return out[:limit]


def _read_13(cik, form, acc, doc):
    base = f"{ARCHIVES}/data/{int(cik)}/{acc.replace('-', '')}"
    if form.startswith("SCHEDULE"):
        got = parse_schedule(_get(f"{base}/{doc.rsplit('/', 1)[-1] or 'primary_doc.xml'}"))
        if got is None:
            return {"filer": None, "pct_class": None, "shares": None, "event_date": None,
                    "note": "The structured document could not be read: open the filing."}
        return dict(got, note=None)
    return {"filer": parse_header_filer(_get(f"{base}/{acc}.hdr.sgml")), "pct_class": None, "shares": None,
            "event_date": None, "note": LEGACY_NOTE}


def schedule_13d(symbol="AAPL", limit=LIMIT_13D, **_):
    """A company's Schedule 13D / 13G filings by 5%+ holders: filer, percent of class, shares, newest first."""
    sym = (C._syms(symbol, 1) or [""])[0]
    if not sym:
        raise _bad("Enter a ticker (U.S. SEC filer).")
    C.us_only(sym, "SEC EDGAR Schedule 13D / 13G")
    n = C.num(limit)
    n = int(min(max(n, 1), 40)) if n is not None else LIMIT_13D
    return C.cache(("schedule_13d", sym, n), VIEW_TTL, lambda: _schedule(sym, n))


def _schedule(sym, n):
    cik = cik_for(sym)
    if not cik:
        raise C.CompositeError(f"{sym} is not in SEC EDGAR's company ticker list.", kind="not_covered")
    sub = C.cached_disk(f"sec_submissions_{cik}", 6 * 3600, lambda: _get(SUBMISSIONS.format(cik=cik), parse="json"))
    found = list_13(sub, n)
    src = C.src("SEC EDGAR", f"{sym} Schedule 13D / 13G filings (submissions list; structured primary_doc.xml since Dec 2024, "
                             f"filing header before)", f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type=SC+13&dateb=&owner=include&count=40")
    if not found:
        return {"results": [], "sources": [src],
                "as_of_na": f"No Schedule 13D or 13G filings about {sym} among its latest {len(((sub or {}).get('filings') or {}).get('recent', {}).get('form') or [])} EDGAR filings."}
    path = C.CACHE_DIR / f"sec_13dg_{cik}.json"
    stop_at = C.time_left(None)
    wait_s = max(0.0, stop_at - 6) if stop_at is not None else 45.0
    lk = _file_lock(f"13dg:{cik}")
    if not lk.acquire(timeout=wait_s):
        raise C.CompositeError(f"SEC Schedule 13D / 13G filings for {sym} are still being read; try again shortly.", kind="timeout")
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
            form, _filed, acc, doc = f
            if acc in saved:
                return acc, saved[acc], False
            try:
                return acc, _read_13(cik, form, acc, doc), True
            except C.CompositeError as e:
                C.partial_from(e, f"SEC filing {acc}")
                return acc, None, False

        with C.cf.ThreadPoolExecutor(max_workers=WORKERS) as ex:
            res = list(ex.map(one, found))
        got = {acc: v for acc, v, _ in res}
        fetched = {acc: v for acc, v, fresh in res if fresh and v is not None}
        if fetched:
            with _lock:
                cur = read_saved()
                cur.update(fetched)
                C._write_json(path, cur)
    finally:
        lk.release()
    rows = []
    for form, filed, acc, _doc in found:
        v = got.get(acc) or {"filer": None, "pct_class": None, "shares": None, "event_date": None, "note": "Not read just now: open the filing."}
        rows.append({"filing_date": filed, "form": form, "kind": "13D (active)" if "13D" in form else "13G (passive)",
                     "filer": v.get("filer"), "pct_class": v.get("pct_class"), "shares": v.get("shares"),
                     "event_date": v.get("event_date"), "note": v.get("note"), "document_url": filing_url(cik, acc)})
    return {"results": rows, "sources": [src], "as_of": C.newest_date([r["filing_date"] for r in rows]),
            "convention": "Percent of class and shares as the filer reports them on the cover page (the largest joint filer's "
                          "stake, which is the group total); blank for filings before the structured format (December 2024)."}


def static_sources(name=None, p=None):
    if name == "insider_buys":
        return [SRC_INDEX]
    sym = (C._syms((p or {}).get("symbol") or "AAPL", 1) or ["AAPL"])[0]
    return [C.src("SEC EDGAR", f"{sym} Schedule 13D / 13G filings", "https://www.sec.gov/edgar/search/")]
