"""Registered offerings and late-filing notices, read from SEC EDGAR full-text search (efts.sec.gov, no key).

/x/offerings       Prospectus supplements (Forms 424B5 and 424B2) of the last days: shares, corporate debt, asset-backed deals and
                   structured notes, each named apart. Structured notes (some 2,000 a week, nearly all bank 424B2) must state the
                   issuer's estimated value of the note; a 424B2 found by those words is one, and is listed from the index alone. The cover
                   page of every filing found without them is read once: it gives the type, the securities as printed, a preliminary or final
                   prospectus, a sale at the market or by holders. A filing is an offer, not a completed sale.
/x/late_filings    Notices that a 10-K or 10-Q will be late (Forms NT 10-K and NT 10-Q), each against the report the company filed since
                   for the same period: days from the notice to the report, or to today while none is found.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import re
import urllib.parse

import composite as C
from composite.equity import sec_events as SE

EFTS = SE.EFTS
PAGE = 100                          # hits per answer of the search
MAX_PAGES = 12
VIEW_TTL = 15 * 60
PARENT_TICKER = {"0000312070": "BCS", "0001114446": "UBS"}      # Barclays Bank PLC, UBS AG
SEARCH_URL = "https://www.sec.gov/edgar/search/#/"


def _bad(msg):
    return C.CompositeError(msg, kind="input", status=400)


def _today():
    return dt.datetime.now(dt.timezone.utc).date()


def choice(value, options, what):
    v = str(value or "").strip().lower()
    if v not in options:
        raise _bad(f"Choose {what}: {', '.join(options)} ('{v[:20]}' is not one).")
    return v


# ---------------------------------------------------------------- EDGAR full-text search
def _page(params, start):
    url = f"{EFTS}?{urllib.parse.urlencode({**params, 'from': start})}"
    try:
        got = C.fetch(url, provider="sec_efts", parse="json", ua=SE.SEC_UA)
    except C.CompositeError as e:
        if (getattr(e, "http_status", None) or 0) < 500:
            raise
        got = C.fetch(url, provider="sec_efts", parse="json", ua=SE.SEC_UA)         # it answers 500 now and then, several times in a row
    hits = got.get("hits") if isinstance(got, dict) else None
    if not isinstance(hits, dict) or not isinstance(hits.get("hits"), list) or not isinstance(hits.get("total"), dict):
        raise C.CompositeError("SEC EDGAR's search returned an unreadable answer.", kind="upstream")
    return hits["hits"], int(C.num(hits["total"].get("value")) or 0)


def _asked(forms, start, end, q=None):
    return {"forms": ",".join(forms), "dateRange": "custom", "startdt": str(start), "enddt": str(end), **({"q": q} if q else {})}


def count(forms, start, end, q=None):
    """How many documents the search counts."""
    return _page(_asked(forms, start, end, q), 0)[1]


def search(forms, start, end, what, q=None, whole=False):
    """({accession: hit}, documents counted, documents counted but not listed) of the filings of these forms between two days, exhibits left out,
    newest first without q (by relevance with one). EDGAR's servers do not hold quite the same index, so a filing can fall between two pages: when
    the pages hold fewer than counted, they are read again from other places. More than a few still missing, or any after a failed request, make the
    answer partial (whole=True: raise); the third value is then 0, else the few to tell of (gap_note)."""
    params = _asked(forms, start, end, q)
    hits, total = _page(params, 0)

    def more(at):
        try:
            return _page(params, at)
        except C.CompositeError as e:
            return e
    last = min(total, MAX_PAGES * PAGE)
    short = lambda: min(total, MAX_PAGES * PAGE) - len({h.get("_id") for h in hits})        # noqa: E731
    slack, failed = max(3, last // 100) if last > PAGE else 0, None      # over several pages the servers' counts differ by a few, the filings listed being the same
    for at in (PAGE, PAGE // 2, PAGE // 4) if last > PAGE else (0,) if short() else ():
        if 0 < at < PAGE and short() <= (0 if at == PAGE // 2 or failed else slack):
            break
        with C.cf.ThreadPoolExecutor(max_workers=2) as ex:
            for got in ex.map(more, range(at, last, PAGE)):
                if isinstance(got, C.CompositeError):
                    failed = failed or got
                else:
                    hits, total = hits + got[0], max(total, got[1])
    gap = max(0, short())
    if gap > slack or (gap and failed):
        why = f"{short():,} of the {total:,} {what}"
        if whole:
            raise failed or C.CompositeError(f"SEC EDGAR's search did not list {why}.", kind="upstream")
        C.note_partial([why])
        gap = 0
    return _filings(hits), total, gap


def _filings(hits):
    """{accession: hit} of the filings themselves, not of their exhibits."""
    out = {}
    for h in hits:
        x = h.get("_source") or {}
        form = str(x.get("form") or "")
        if x.get("adsh") and SE._iso(x.get("file_date")) and str(x.get("file_type") or form) == form:
            if x["adsh"] not in out or str(out[x["adsh"]].get("_id")).lower().endswith(".pdf"):              # a PDF copy of the same document
                out[x["adsh"]] = h
    return out


def gap_note(n):
    return f"EDGAR's search counts {n:,} more document(s) than it lists: its servers' counts differ by a few, but a filing can be missing."


def company_hits(params, ciks, start_with=PAGE, asks=16):
    """(hits, {CIK whose list may not be complete}, error or None) of a search about these companies. An answer that fits on one page lists all it
    counts, one of several pages may not: a longer one is asked for again by halves of the companies, never more than asks
    pages (each may be tried again when the server fails), and none after three that failed."""
    hits, doubt, error, failed = [], set(), None, 0
    queue = [ciks[i:i + start_with] for i in range(0, len(ciks), start_with)]
    while queue:
        part, whole, total, ids = queue.pop(0), False, 0, set()
        for _try in range(2):                                  # an answer shorter than its own count is asked for once more
            if not asks or failed == 3:
                break
            asks -= 1
            try:
                got, counted = _page({**params, "ciks": ",".join(part)}, 0)
            except C.CompositeError as e:
                error, failed = error or e, failed + 1
                break
            hits += got
            ids |= {h.get("_id") for h in got}
            total = max(total, counted)                        # a server that counts fewer does not make the other's filings go away
            whole = len(ids) >= total
            if whole or total > PAGE:
                break
        if not whole and total > PAGE and len(part) > 1 and asks:
            queue += [part[:len(part) // 2], part[len(part) // 2:]]
        elif not whole:
            doubt.update(part)
    return hits, doubt, error


def parties(source):
    """[(name, [tickers], CIK)] of a hit's registrants: 'Oatly Group AB  (OTLY)  (CIK 0001843586)'."""
    out = []
    for s in source.get("display_names") or []:
        m = re.match(r"^(.*?)(?:\s{2,}\(([A-Z0-9][A-Z0-9 ,.\-]*)\))?\s+\(CIK (\d+)\)\s*$", str(s))
        out.append((re.sub(r"\s*[/\\][A-Z]{2,4}[/\\]?$", "", m[1].strip()), [t.strip() for t in (m[2] or "").split(",") if t.strip()], m[3]) if m else (str(s).strip(), [], None))
    return out


def _main_first():
    """{CIK: its tickers, the main one first} in the order of the SEC's own list."""
    def run():
        out = {}
        for t, cik in SE._tickers().items():
            out.setdefault(cik.zfill(10), []).append(t)
        return out
    return C.cache(("sec_tickers_by_company",), 1800, run)


def _main_ticker(tickers, cik):
    """The common stock among a company's tickers: the search lists them by name, a note (PFH) before the shares (PRU). The one the others are made
    from (TAVI of TAVIR, TAVIU), else the first in the SEC's own list; None when that list cannot be read."""
    failed = next((t for t in tickers if len(t) == 5 and t[4] == "Q" and t[:4] in tickers), None)      # CRMTQ beside CRMT: the shares since a bankruptcy filing
    if failed:
        return failed
    stem = min(tickers, key=len)
    if all(t.startswith(stem) for t in tickers):
        return stem
    try:
        order = _main_first().get(cik) or []
    except C.CompositeError as e:
        C.partial_from(e, "the ticker of companies with several securities")
        return None
    return next((t for t in order if t in tickers), order[0] if order else tickers[0])


def ticker_of(who):
    """The ticker to show for a filing's registrants. Two banks list only their notes under their own name: the parent's shares stand for them."""
    for _name, tickers, cik in who:
        if cik in PARENT_TICKER:
            return PARENT_TICKER[cik]
        if tickers:
            return _main_ticker(tickers, cik)
    return None


def document_url(hit):
    x = hit["_source"]
    doc = str(hit.get("_id") or "").partition(":")[2]
    base = f"{SE.ARCHIVES}/data/{int(x['ciks'][0])}/{x['adsh'].replace('-', '')}" if x.get("ciks") else None
    return f"{base}/{doc}" if base and doc else base


# ---------------------------------------------------------------- offerings
DAY_OPTIONS = ("3", "7")
KINDS = {"offers": "All but structured notes", "equity": "Shares and preferred", "debt": "Corporate debt", "abs": "Asset-backed", "structured": "Structured notes"}
TYPES = {"Equity": "equity", "Preferred": "equity", "Debt": "debt", "Convertible debt": "debt", "Asset-backed": "abs", "Structured notes": "structured"}
ESTIMATED = ' -"estimated value" -"estimated initial value"'
STRUCTURED = '"estimated value" OR "estimated initial value"'
NOT_STRUCTURED = "prospectus" + ESTIMATED + ' -"Filing Fee Tables"'
ASSET_BACKED = '"asset-backed" OR "asset backed" OR "pass-through certificates"'                      # their property values are "estimated" too
STRUCTURED_SHOWN = 300
READ_CAP = 160                      # new cover pages read per request, newest first (SEC fair access: some 30 s)
PARSER = 4                          # in the name of the saved covers: a new number reads them again
SRC_424 = C.src("SEC EDGAR", "Forms 424B5 and 424B2 (full-text search index and cover pages)", SEARCH_URL + "forms=424B2%2C424B5")

_DEBT = re.compile(r"(?i)\b(?:notes?|bonds?|debentures?|internotes|debt securities)\b")
_PREF = re.compile(r"(?i)(?<!\bnon.)(?<!\bnon)\b(?:preferred|preference)\b(?! (?:(?!stock|shares?\b|securities|units?\b)[\w.%/-]+ ){0,6}(?:notes?|bonds?|debt)\b)")     # a bank's senior preferred and non-preferred notes are debt
_EQUITY = re.compile(r"(?i)\b(?:common stock|common shares?|ordinary shares?|class [a-z] shares?|shares?|units?|warrants?|american depositary|adss?|subscription rights)\b")
_ABS = re.compile(r"(?i)asset[- ]backed|pass-through certificates")
_LINKED = re.compile(r"(?i)(?<!\bnot be )(?<!\bnot )\blinked to (?!(?:the )?(?:compounded |daily |term )?(?:sofr|sonia|estr|€str|u\.s\. treasury|cms))|\bexchange[- ]traded (?:notes?|access securities)\b|\bETNs?\b|\bprincipal amount per unit\b")
_ESTIMATE = re.compile(r"(?i)\bestimated (?:initial )?value of (?:the|your) (?:notes|securities)")
_SKIP = re.compile(r"(?i)rule 424|registration|file no|not an offer|not complete|may be changed|soliciting|where the offer|subject to completion|preliminary|"
                   r"^\(?to (?:the )?prospectus|prospectus supplement|pricing supplement|prospectus dated|\bseries [a-z]{1,2} mtn\b|^supplement|cusip|\bisin\b|table of contents|^424b|exact name|^terms of|^fully and unconditionally|\?$|^[●•·▪]")
_PROGRAM = re.compile(r"(?i)^(?:(?:global|senior|subordinated|unsecured) )*medium[- ]term notes?(?:,? series [a-z0-9]{1,3})?,?$")       # the note itself is named after it
_AMOUNT = re.compile(r"(?i)^(?:up to )?(?:(?:US|C|A)?[$€£¥]|EUR|GBP)?\s*[\d,.]+(?: (?:million|billion|shares|units|depositary shares|american depositary shares|class [a-z]))?$")
_ATM = re.compile(r"(?i)\bat[- ](?:the[- ])?market[,\x22\u201d\u2019']{0,3}(?: issuance)?(?: equity)? (?:offering|sales|issuance)|\bdeemed to be \W?at[- ]the[- ]market\b|\bATM equity offering|equity distribution (?:and \w+ )?agreement|sales agency (?:financing )?agreement|at the market offering|\b(?:pursuant to|under|terms of) (?:the|a|an|our)(?: certain| several)?(?: open market| equity)? sales agreements?\b")
_HOLDERS = re.compile(r"(?i)\bselling (?:share|stock|security|securities|unit)[- ]?holders?\b(?!\s*\d)")          # with a number: a line of the contents
_COVER_END = re.compile(r"(?i)\babout this prospectus|\bthe date of this (?:prospectus|pricing)?\s*(?:supplement)? is\b")
COVER = 4500                        # characters at most: what follows can tell of other offerings


def cover_lines(raw):
    """The text lines of the start of a filed document (HTML or plain text)."""
    try:
        s = raw.decode("utf-8")
    except UnicodeDecodeError:
        s = raw.decode("cp1252", "replace")
    s = s[:400_000]
    s = re.sub(r"(?is)<(style|script|head|title|ix:header)\b.*?</\1\s*>|<!--.*?-->", " ", s)
    s = re.sub(r"(?is)^.*?<text>", " ", s, count=1)
    if re.search(r"(?i)<(?:p|div|td|br)\b", s):
        s = re.sub(r"\s+", " ", s)
        s = re.sub(r"(?i)<br\s*/?>|</?(?:p|div|tr|td|h\d|li|table|center)\b[^>]*>", "\n", s)
    s = html.unescape(re.sub(r"<[^>]*>", "", s))
    s = re.sub(r"[ \t\xa0\u200b\u2002-\u200a]+", " ", s)
    return [ln for ln in (x.strip(" \u200b") for x in s.split("\n")) if ln][:400]


def kind_of_text(text):
    """The type of security a line names, by what comes first: 'Debt', 'Convertible debt', 'Preferred', 'Equity' or None."""
    first = [(m.start(), k) for k, rx in (("Debt", _DEBT), ("Preferred", _PREF), ("Equity", _EQUITY)) for m in [rx.search(text)] if m]
    if not first:
        return None
    kind = min(first)[1]
    if kind == "Equity" and _PREF.search(text) and not re.search(r"(?i)common|ordinary", text[:_PREF.search(text).start()]):
        kind = "Preferred"                          # depositary shares, each a part of a share of preferred stock
    if kind == "Debt" and re.search(r"(?i)\b(?:convertible|exchangeable)\b", text[:_DEBT.search(text).start()]):
        kind = "Convertible debt"
    return kind


def read_cover(raw):
    """{type, security, method, stage} from the cover page of a prospectus supplement. security: the line(s) naming what is offered, as printed."""
    if raw[:5] == b"%PDF-":
        return {"type": None, "security": None, "method": None, "stage": None}
    lines = cover_lines(raw)
    head = " ".join(lines)[:9000]
    if not re.search(r"(?i)prospectus|supplement", head):                       # a maintenance page: asked for again
        raise C.CompositeError("SEC EDGAR returned an unreadable prospectus.", kind="upstream")
    end = _COVER_END.search(head, 600)
    cover = head[:min(end.start() if end else COVER, COVER)]
    title, prev, program, since = [], "", "", 0
    for ln in lines[:120]:
        since += bool(program)
        if since > 8 and not title:
            break
        if not title and _PROGRAM.match(ln):
            program, prev = ln, ""
            continue
        if title and re.match(r"(?i)due\b", ln) and len(ln) < 60:
            title[-1] += " " + ln
            continue
        if _SKIP.search(ln) or (len(ln) > 220 and not title):
            prev = ""
            continue
        named = len(ln) <= 220 and kind_of_text(ln) and not re.search(r"(?i)^(?:we|this|our|the notes|investing|interest|unless|in accordance)\b|\b(?:is|are|will|have) (?:offering|listed|quoted|traded|entered|been|be)\b", ln)
        if named:
            if title and (ln[0].islower() or re.search(r"(?i)(?:,|\b(?:of|and|or|an?|the|to))$", title[-1])):
                title[-1] += " " + ln
            else:
                title.append(f"{prev} {ln}" if not title and _AMOUNT.match(prev) and not re.match(r"[$€£]\s*\d", ln) else ln)
        elif title and not _AMOUNT.match(ln) and ln not in ("$", "€", "£"):
            break
        prev = ln
        if len(title) == 4:
            break
    text = "; ".join(title) or program
    if not text:
        m = re.search(r"(?i)\b(?:is|are) offering (?:to sell )?(.{15,200}?)(?:[,.;](?=\s)|\bpursuant\b|$)|\brelat(?:es|ing) to (?:the )?(?:offer|issuance|sale|resale)[a-z ,]*? of (.{15,200}?)(?:[,.;](?=\s)|\bpursuant\b|$)", head)
        text = (m[1] or m[2]).strip() if m else ""
    if re.search(r"(?i)\bproxy statement\s*/\s*prospectus|\bsolicitation of proxies", head[:4000]):         # a merger put to a vote, not an offer for sale
        text = ""
    kind = kind_of_text(text) if text else None
    if _ABS.search(head[:4000]):
        kind = "Asset-backed"
    elif _LINKED.search(text) or kind != "Equity" and (_LINKED.search(cover) or _ESTIMATE.search(head)):
        kind = "Structured notes"
    text = re.sub(r"^\$ (?=[\d.]+ ?%)", "", text)                               # a preliminary prospectus leaves the amount blank
    text = re.sub(r"\s+(?=,)", "", re.sub(r"\s+", " ", re.sub(r"[®™]|\((?:the|each)[^)]*\)", "", text))).strip(" ,;")
    return {"type": kind, "security": (text[:177] + "...") if len(text) > 180 else text or None,
            "method": "At the market" if _ATM.search(cover) else "Sale by holders" if _HOLDERS.search(cover) else None,
            "stage": "Preliminary" if re.search(r"(?i)subject to completion|\bpreliminary (?:prospectus|pricing) supplement", head[:4000]) else "Final"}


def offerings(kind="offers", days="7", **_):
    """Prospectus supplements (424B5, 424B2) of the last days by type of security, newest first."""
    k = choice(kind, tuple(KINDS), "a type")
    n = int(choice(days, DAY_OPTIONS, "days"))
    today = _today()
    listed = C.cache(("offerings", n, today.isoformat()), VIEW_TTL, lambda: _offers(today - dt.timedelta(days=n), today))
    return _structured(listed, today - dt.timedelta(days=n), today) if k == "structured" else _shown(listed, k)


def _saved(name):
    try:
        got = json.loads((C.CACHE_DIR / f"{name}.json").read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _offers(start, end):
    """The filings of the window that are not structured notes, with what their cover says, and the counts."""
    b5, _n, gap = search(("424B5",), start, end, "424B5 filings")
    out, structured = dict(b5), None
    try:
        plain, _n, gap_plain = search(("424B2",), start, end, "424B2 filings", q=NOT_STRUCTURED, whole=True)
        backed, _n, gap_backed = search(("424B2",), start, end, "asset-backed 424B2 filings", q=ASSET_BACKED, whole=True)
        structured = count(("424B2",), start, end, STRUCTURED) - len(backed.keys() - plain.keys())
        out.update({**plain, **backed})
        gap += gap_plain + gap_backed
    except C.CompositeError as e:
        C.partial_from(e, "424B2 filings")
    by_month = {}
    for acc, h in out.items():
        by_month.setdefault(SE._iso(h["_source"]["file_date"])[:7].replace("-", ""), []).append((acc, h))
    covers, room = {}, READ_CAP
    for month, found in sorted(by_month.items(), reverse=True):
        name = f"sec_424_{PARSER}_{month}"
        saved = _saved(name)
        new = sorted((f for f in found if f[0] not in saved), key=lambda f: (f[1]["_source"]["file_date"], f[0]), reverse=True)[:room]
        room -= len(new)
        covers.update(SE._documents(name, "SEC prospectus supplements", [f for f in found if f[0] in saved] + new, lambda f: f[0],
                                    lambda f: read_cover(SE._get(document_url(f[1]), parse="bytes"))))
    if not room and len(covers) < len(out):
        C.note_partial([f"the cover pages of {len(out) - len(covers)} filings (each refresh reads up to {READ_CAP} more)"])
    rows = []
    for acc, h in out.items():
        x, v = h["_source"], covers.get(acc)
        kind = "Asset-backed" if "6189" in (x.get("sics") or []) else (v or {}).get("type")
        rows.append({**_who(h), "type": kind or ("Not read" if v is None else "Not identified"), **{c: (v or {}).get(c) for c in ("security", "method", "stage")}})
    rows.sort(key=lambda r: (r["filing_date"], r["accession"]), reverse=True)
    read_as = sum(r["type"] == "Structured notes" and r["form"].startswith("424B2") for r in rows)
    return {"rows": rows, "from": start.isoformat(), "to": end.isoformat(), "structured": None if structured is None else max(structured + read_as, 0), "gap": gap}


def _who(h):
    x, who = h["_source"], parties(h["_source"])
    return {"filing_date": SE._iso(x["file_date"]), "issuer": " / ".join(p[0] for p in who[:2]) or None, "ticker": ticker_of(who),
            "form": x["form"], "accession": x["adsh"], "document_url": document_url(h)}


def _answer(rows, listed, notes):
    since = f"filed since {listed['from']}"
    out = {"results": rows, "sources": [SRC_424], "window": {"from": listed["from"], "to": listed["to"]}, "structured_count": listed["structured"],
           "convention": f"Prospectus supplements (Forms 424B5 and 424B2) {since}. A filing is an offer, not a completed sale: a preliminary prospectus can be priced, "
                         "changed or dropped, and a program at the market sells over months. A preliminary and its final version are two filings. EDGAR's search can miss filings of the last hours."}
    if listed["gap"]:
        notes = [*notes, gap_note(listed["gap"])]
    if notes:
        out["notes"] = notes
    if rows:
        return dict(out, as_of=C.newest_date([r["filing_date"] for r in rows]))
    return dict(out, as_of_na=f"No such prospectus supplement {since}.")


def _shown(listed, k):
    want = {t for t, g in TYPES.items() if g == k}
    rows = [r for r in listed["rows"] if (r["type"] != "Structured notes" if k == "offers" else r["type"] in want)]
    count = {}
    for r in listed["rows"]:
        if r["type"] != "Structured notes":
            count[r["type"]] = count.get(r["type"], 0) + 1
    notes = ["Filings by type: " + ", ".join(f"{t} {n}" for t, n in sorted(count.items(), key=lambda kv: (-kv[1], kv[0]))) + "."] if count else []
    if listed["structured"]:
        notes.append(f"About {listed['structured']:,} structured notes (nearly all 424B2 of banks) are left out: pick them under Type. A bank's plain note whose "
                     "prospectus states an estimated value is one of them.")
    unknown = count.get("Not identified", 0) + count.get("Not read", 0)
    if k not in ("offers", "structured") and unknown:
        notes.append(f"{unknown} filing(s) whose cover could not be read or does not name the security are only under '{KINDS['offers']}'.")
    return _answer(rows, listed, notes)


def _newest_structured(start, end):
    """({accession: hit} of the 424B2 filings that state an estimated value, the first day read, documents counted but not listed): whole days from the newest back until STRUCTURED_SHOWN are found (a search
    by words is not sorted by date)."""
    out, day, first, gap = {}, end, end, 0
    while day >= start and len(out) < STRUCTURED_SHOWN:
        if day.weekday() < 5:
            try:
                found, _n, missing = search(("424B2",), day, day, f"structured notes of {day}", q=STRUCTURED)
                out.update(found)
                gap += missing
            except C.CompositeError as e:
                if not out:
                    raise
                C.partial_from(e, f"structured notes filed up to {day}")
                break
        first = day
        day -= dt.timedelta(days=1)
    return out, first.isoformat(), gap


def _structured(listed, start, end):
    hits, oldest, gap = C.cache(("offerings_structured", start.isoformat(), end.isoformat()), VIEW_TTL, lambda: _newest_structured(start, end))
    known = {r["accession"]: r for r in listed["rows"]}
    rows = [known.get(acc) or {**_who(h), "type": "Structured notes", "security": None, "method": None, "stage": None} for acc, h in hits.items()
            if acc in known or "6189" not in (h["_source"].get("sics") or [])]
    rows += [r for acc, r in known.items() if acc not in hits and r["filing_date"] >= oldest]
    rows = sorted((r for r in rows if r["type"] == "Structured notes"), key=lambda r: (r["filing_date"], r["accession"]), reverse=True)[:STRUCTURED_SHOWN]
    notes = ["A 424B2 that states the issuer's estimated value of the note, as structured notes must; the cover of these is not read, so the note is not described."]
    if (listed["structured"] or 0) > len(rows):
        notes.append(f"The newest {len(rows):,} of about {listed['structured']:,} are listed.")
    return _answer(rows, {**listed, "gap": gap}, notes)


# ---------------------------------------------------------------- late-filing notices
LATE_DAYS = ("30", "60", "90")
LATE_SHOW = {"all": "All notices", "open": "No report found yet", "filed": "Report filed since"}
LATE_ASKS = 30                      # requests for the reports of all companies that gave notice (90 days of notices take about 10)
SAME_PERIOD = 7                     # days two statements of one period end may differ (a 52-week year)
SRC_NT = C.src("SEC EDGAR", "Forms NT 10-K and NT 10-Q, and the 10-K and 10-Q reports of the same companies (full-text search index)", SEARCH_URL + "forms=NT%2010-K%2CNT%2010-Q")


def _day(s):
    v = SE._iso(s)
    try:
        return dt.date.fromisoformat(v) if v else None
    except ValueError:
        return None


def match_report(notice, reports):
    """(the first report for the notice's period, the first later report for another period) among [(form, filed, period, hit)]. Both of the notice's
    form family. A notice whose period is its own filing week names no period: the next report of that form is taken."""
    form, filed, period = notice
    fam = "10-K" if "10-K" in form else "10-Q"
    named = period if period and (filed - period).days > SAME_PERIOD else None
    same = other = None
    for r in sorted((r for r in reports if r[0].startswith(fam) and not r[0].endswith("/A")), key=lambda r: r[1]):
        fits = abs((r[2] - named).days) <= SAME_PERIOD if named and r[2] else named is None and r[1] >= filed
        if fits:
            same = same or r
        elif r[1] >= filed:
            other = other or r
    return same, other


def late_filings(days="30", show="all", **_):
    """Late-filing notices (NT 10-K, NT 10-Q) and the report filed since for the same period, newest first."""
    n = int(choice(days, LATE_DAYS, "days"))
    s = choice(show, tuple(LATE_SHOW), "what to show")
    today = _today()
    rows, notes = C.cache(("late_filings", n, today.isoformat()), VIEW_TTL, lambda: _late(today - dt.timedelta(days=n), today))
    shown = [r for r in rows if s == "all" or r["status"] == LATE_SHOW[s]]
    start = today - dt.timedelta(days=n)
    out = {"results": shown, "sources": [SRC_NT], "window": {"from": start.isoformat(), "to": today.isoformat()},
           "convention": f"Notices (Rule 12b-25) filed since {start}. Days run from the notice to the first report of that form for the same period, or to today. A notice "
                         "gives 15 more days for an annual report and 5 for a quarterly one, counted from the day the report was due, not from the notice: this list "
                         "does not say whether a company is within that time. No report found means none in EDGAR's index yet, nothing more."}
    if notes:
        out["notes"] = notes
    if rows:
        return dict(out, as_of=C.newest_date([r["filing_date"] for r in rows]))
    return dict(out, as_of_na=f"No late-filing notice since {start}.")


def _late(start, today):
    hits, total, gap = search(("NT 10-K", "NT 10-Q"), start, today, "late-filing notices")
    first, again = {}, 0
    for acc, h in sorted(hits.items(), key=lambda kv: (kv[1]["_source"]["file_date"], kv[0])):
        x = h["_source"]
        key = ((x.get("ciks") or [acc])[0], "10-K" in x["form"], _day(x.get("period_ending")))
        again += key in first
        first.setdefault(key, h)
    ciks = sorted({c for h in first.values() for c in h["_source"].get("ciks") or []})
    got, unknown, error = company_hits(_asked(("10-K", "10-Q", "10-KT", "10-QT"), start - dt.timedelta(days=15), today), ciks, asks=LATE_ASKS)
    if error:
        C.partial_from(error, "10-K and 10-Q reports")
    elif unknown:
        C.note_partial([f"the 10-K and 10-Q reports of {len(unknown)} companies"])
    reports = {}
    for h in _filings(got).values():
        x = h["_source"]
        for c in x.get("ciks") or []:
            reports.setdefault(c, []).append((x["form"], _day(x["file_date"]), _day(x.get("period_ending")), h))

    def found(h):
        x = h["_source"]
        return match_report((x["form"], _day(x["file_date"]), _day(x.get("period_ending"))), reports.get((x.get("ciks") or [""])[0], []))
    rows = []
    for h in first.values():
        x = h["_source"]
        cik, filed, period = (x.get("ciks") or [""])[0], _day(x["file_date"]), _day(x.get("period_ending"))
        same, other = found(h)
        if same:
            status, days, note = LATE_SHOW["filed"], (same[1] - filed).days, None
            if days < 0:
                days, note = None, "The report was filed before the notice."
            elif same[2] and period and abs((same[2] - period).days) > SAME_PERIOD:
                note = f"The notice names {period} as the period; the report is for {same[2]}."
        else:
            status, days = (None, None) if cik in unknown else (LATE_SHOW["open"], (today - filed).days)
            note = "The company's reports could not be searched just now." if cik in unknown else f"A {other[0]} for {other[2]} was filed on {other[1]}." if other else None
        who = parties(x)
        rows.append({"filing_date": filed.isoformat(), "company": who[0][0] if who else None, "ticker": ticker_of(who), "form": x["form"], "period": period.isoformat() if period else None, "status": status,
                     "days": days, "report_date": same[1].isoformat() if same else None, "report_form": same[0] if same else None, "note": note,
                     "report_url": document_url(same[3]) if same else None, "document_url": document_url(h)})
    rows.sort(key=lambda r: (r["filing_date"], r["company"] or ""), reverse=True)
    notes = []
    if rows:
        done = sum(r["status"] == LATE_SHOW["filed"] for r in rows)
        notes.append(f"{len(rows)} notices: a report followed for {done}, none found yet for {sum(r['status'] == LATE_SHOW['open'] for r in rows)}.")
    if again:
        notes.append(f"{again} repeated or corrected notice(s) for the same period are left out: the first one counts.")
    if total > MAX_PAGES * PAGE:
        notes.append(f"The newest {MAX_PAGES * PAGE:,} of {total:,} notices are read.")
    if gap:
        notes.append(gap_note(gap))
    return rows, notes


def static_sources(name=None, params=None):
    return [SRC_NT if name == "late_filings" else SRC_424]
