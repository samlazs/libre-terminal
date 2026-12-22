"""/x/filer_13f, /x/holders_13f: what investment managers report on Form 13F, quarter against quarter.

Managers of 100 million USD or more list their long U.S. stock, option and convertible positions at each quarter end, within 45 days
after it. No short positions, no cash, no foreign listings. Two views, two SEC sources:
  /x/filer_13f     one manager: the information tables (XML) of its last two reports, compared line by line
  /x/holders_13f   one stock: all managers together over eight quarters, from the SEC's Form 13F Data Sets (one ZIP of ~110 MB per
                   quarter). A ZIP is read once, as a stream by byte ranges; only counts and sums per security are kept (~2 MB).

A report is changed by amendments: a RESTATEMENT replaces it, NEW HOLDINGS adds lines to it. Puts and calls are lines of their own
(shares and value are those of the underlying stock) and never count as stock held. A security is known by its CUSIP; the ticker of
a CUSIP comes from the SEC's fails-to-deliver files. Shares are as reported at each quarter end; across a stock split the older
count is restated with the split Yahoo Finance reports.
"""

from __future__ import annotations

import datetime as dt
import io
import re
import statistics
import xml.etree.ElementTree as ET
import zipfile
import zlib
from array import array
from collections import Counter
from urllib.parse import urljoin, urlsplit

import composite as C
import valuation
from composite.credit import bdc_soi
from composite.equity import sec_events, shorts

INDEX = "https://www.sec.gov/data-research/sec-markets-data/form-13f-data-sets"
QUARTERS = 8
QUARTER_S = 25                      # seconds a quarter's file needs (download and reading): none is begun with less left
BLOCK = 8 * 1024 * 1024
MEMBER_MAX = 1200 * 1024 * 1024     # an INFOTABLE.tsv longer than this is not read (438 MB for September 2026)
FILE_TTL = 400 * 86400              # a filed report, a finished quarter: neither changes
VIEW_TTL = 6 * 3600
ROWS_MAX = 500
DOLLARS_FROM = "2023-01-03"         # reports filed before give values in thousands of dollars
SPLITS_MAX = 40                     # positions whose price moved like a split that are looked up

SRC = C.src("SEC EDGAR", "Form 13F-HR information tables", "https://www.sec.gov/edgar/search/#/forms=13F-HR")
SRC_SETS = C.src("SEC", "Form 13F Data Sets: all managers' reports of a quarter", INDEX)
SRC_MAP = C.src("SEC", "fails-to-deliver files (ticker of a CUSIP)", shorts.SEC_INDEX)
SRC_SPLITS = C.src("Yahoo Finance", "stock splits", "https://finance.yahoo.com/")

# CIK -> name shown. Concentrated, long-horizon or activist managers: a report with thousands of lines says little
FILERS = {
    "0001067983": "Berkshire Hathaway (Buffett / Abel)", "0002026053": "Pershing Square (Ackman)", "0001656456": "Appaloosa (Tepper)",
    "0001536411": "Duquesne Family Office (Druckenmiller)", "0001040273": "Third Point (Loeb)", "0001061768": "Baupost (Klarman)",
    "0001489933": "DME / Greenlight (Einhorn)", "0001649339": "Scion (Burry)", "0000921669": "Carl Icahn", "0001791786": "Elliott (Singer)",
    "0001345471": "Trian (Peltz)", "0001418814": "ValueAct", "0001517137": "Starboard Value", "0001647251": "TCI (Hohn)",
    "0001167483": "Tiger Global", "0001135730": "Coatue", "0001061165": "Lone Pine", "0001103804": "Viking Global", "0001747057": "D1 Capital",
    "0001541617": "Altimeter", "0001777813": "Atreides", "0002045724": "Situational Awareness", "0001709323": "Himalaya (Li Lu)",
    "0001112520": "Akre Capital", "0001569205": "Fundsmith", "0001358706": "Abrams Capital", "0001029160": "Soros Fund Management",
    "0001350694": "Bridgewater", "0001697748": "ARK Invest", "0001166559": "Gates Foundation Trust",
}
CHANGES = {"all": "All", "moves": "Changes", "new": "New", "added": "Added", "trimmed": "Trimmed", "exited": "Exited"}

_SET = re.compile(r"/files/(?:[\w-]+/)+(\d{2}[a-z]{3}\d{4})-(\d{2}[a-z]{3}\d{4})_form13f\.zip", re.ASCII)


def _bad(msg):
    return C.CompositeError(msg, kind="input", status=400)


def _unreadable(what):
    return C.CompositeError(f"SEC returned an unreadable {what}.", kind="upstream")


def static_sources(name=None, params=None):
    return [SRC, SRC_MAP, SRC_SPLITS] if name == "filer_13f" else [SRC_SETS, SRC_MAP, SRC_SPLITS]


# ---------------------------------------------------------------- ticker and CUSIP
def _plain(sym):
    return re.sub(r"[^A-Z0-9]", "", str(sym or "").upper())


def _tickers():
    """{CUSIP: ticker} of the securities with a fail to deliver in the last two months: nearly every U.S. listing."""
    def run():
        out = {}
        page = C.fetch(shorts.SEC_INDEX, provider=sec_events.PROVIDER, parse="text", ua=sec_events.SEC_UA)
        for url in reversed(shorts._files(page)):            # the newest file has the last word
            raw = C.fetch(url, provider=sec_events.PROVIDER, ua=sec_events.SEC_UA)
            try:
                with zipfile.ZipFile(io.BytesIO(raw)) as z, z.open(next(n for n in z.namelist() if n.lower().endswith(".txt"))) as f:
                    for line in f:
                        r = line.split(b"|", 3)
                        if len(r) == 4 and len(r[1]) == 9 and r[2].strip():
                            out[r[1].decode("ascii", "replace").upper()] = r[2].decode("ascii", "replace").strip().upper()
            except (StopIteration, zipfile.BadZipFile, zlib.error, EOFError) as e:
                raise _unreadable("fails-to-deliver file") from e
        if not out:
            raise _unreadable("fails-to-deliver file")
        return out
    return C.cached_disk("sec_cusip_ticker", 7 * 86400, run)


def _splits(sym, after, until=None):
    """Shares now per share at the end of `after`: the product of the splits after that day (and up to `until`)."""
    f = 1.0
    for day, ratio in valuation._splits(sym, ttl=86400):
        if day > after and (until is None or day <= until) and ratio > 0:
            f *= ratio
    return f


# ---------------------------------------------------------------- one manager's reports
def _local(tag):
    return str(tag).rsplit("}", 1)[-1]


def _fields(el):
    return {_local(x.tag): (x.text or "").strip() for x in el.iter()}


def parse_table(xml):
    """Lines of an information table: [[cusip, issuer, class, "" / "Put" / "Call", "SH" / "PRN", shares, value]], one manager's lines per security summed."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as e:
        raise _unreadable("13F information table") from e
    out = {}
    for el in root.iter():
        if _local(el.tag) != "infoTable":
            continue
        f = _fields(el)
        cusip, n, v = f.get("cusip", "").upper().zfill(9), C.num(f.get("sshPrnamt")), C.num(f.get("value"))
        if n is None or v is None or not cusip.strip("0"):
            continue
        kind = "PRN" if f.get("sshPrnamtType", "").upper() == "PRN" else "SH"
        row = out.setdefault((cusip, f.get("putCall", "").title(), kind), [cusip, f.get("nameOfIssuer", ""), f.get("titleOfClass", ""), f.get("putCall", "").title(), kind, 0.0, 0.0])
        row[5] += n
        row[6] += v
    return list(out.values())


def _in_thousands(rows):
    """Whether values are in thousands although dollars are asked for since 2023: half the stocks would then cost less than 1 USD a share."""
    prices = [r[6] / r[5] for r in rows if r[4] == "SH" and r[5] > 0 and r[6] > 0]
    return len(prices) >= 3 and statistics.median(prices) < 1


def _report(cik, f):
    """One filing: {"rows", "amendment", "others", "total", "thousands"}, kept on disk. A notice (13F-NT) has no rows and names who reports instead."""
    base = f"{sec_events.ARCHIVES}/data/{int(cik)}/{f['acc'].replace('-', '')}"

    def run():
        cover = _cover(sec_events._get(f"{base}/primary_doc.xml"))
        if f["form"].startswith("13F-NT"):
            return dict(cover, rows=[])
        listing = sec_events._get(f"{base}/index.json", parse="json") or {}
        names = [str(i.get("name") or "") for i in ((listing.get("directory") or {}).get("item") or [])]
        name = next((n for n in names if n.lower().endswith(".xml") and n.lower() != "primary_doc.xml"), None)
        if not name:
            raise C.CompositeError(f"The 13F filed on {f['filed']} has no structured holdings table (filed before 2013).", kind="not_covered")
        rows = parse_table(sec_events._get(f"{base}/{name}"))
        old = f["filed"] < DOLLARS_FROM
        scale = 1000.0 if old or _in_thousands(rows) else 1.0
        return dict(cover, rows=[[*r[:6], r[6] * scale] for r in rows], total=(cover["total"] or 0) * scale or None, thousands=scale > 1 and not old)
    return C.cache(("sec_13f", f["acc"]), FILE_TTL, run, disk=f"sec13f_{f['acc']}")


def _cover(xml):
    try:
        root = ET.fromstring(xml)
    except (ET.ParseError, TypeError, ValueError) as e:
        raise _unreadable("13F cover page") from e
    f = _fields(root)
    others = []
    for el in root.iter():
        if _local(el.tag) == "otherManager":
            o = _fields(el)
            if o.get("name"):
                others.append([o["name"], o.get("cik", "")])
    return {"amendment": f.get("amendmentType", "").upper(), "total": C.num(f.get("tableValueTotal")), "others": others}


def _filings(sub):
    """13F filings of a manager, newest first: [{"form", "acc", "filed", "period"}]."""
    r = ((sub or {}).get("filings") or {}).get("recent") or {}
    out = [{"form": f, "acc": a, "filed": d, "period": p} for f, a, d, p in zip(r.get("form") or [], r.get("accessionNumber") or [], r.get("filingDate") or [], r.get("reportDate") or [])
           if str(f).startswith("13F-") and a and d and p]
    return sorted(out, key=lambda f: (f["filed"], f["acc"]), reverse=True)


def holdings(cik, filings, period):
    """{(cusip, put/call, kind): line} at a quarter end, amendments applied, and the filings used, oldest first."""
    base, used = {}, []
    for f in sorted((x for x in filings if x["period"] == period and x["form"].startswith("13F-HR")), key=lambda x: (x["filed"], x["acc"])):
        rep = _report(cik, f)
        if f["form"].endswith("/A") and rep["amendment"].startswith("NEW") and base:
            for r in rep["rows"]:
                k = (r[0], r[3], r[4])
                base[k] = [*base[k][:5], base[k][5] + r[5], base[k][6] + r[6]] if k in base else r
            used.append(f)
        else:
            base, used = {(r[0], r[3], r[4]): r for r in rep["rows"]}, [f]
    return base, used


def _same_name(now, was):
    """{key of now: key of was} of securities whose CUSIP changed: one line gone and one line new with the same issuer, class and type."""
    def index(keys, rows):
        by = {}
        for k in keys:
            by.setdefault((re.sub(r"\W+", " ", rows[k][1]).upper().strip(), _plain(rows[k][2]), k[1], k[2]), []).append(k)
        return {n: ks[0] for n, ks in by.items() if len(ks) == 1}
    a, b = index(set(now) - set(was), now), index(set(was) - set(now), was)
    return {a[n]: b[n] for n in a if n in b}


def _like_split(times, move):
    """Shares `times` as many at a price `move` times the old one: a position worth about the same, or a whole number of shares for one."""
    r = max(times, 1 / times)
    return 0.85 < times * move < 1.15 or (r > 1.9 and abs(r - round(r)) < 1e-3 and 0.6 < times * move < 1.6)


def compare(now, was, tickers, factor):
    """Lines of both quarters side by side: [{...}], largest first, positions no longer held last. factor(ticker) -> shares per old share, None when unknown."""
    moved = _same_name(now, was)
    held, before = (sum(r[6] for k, r in q.items() if not k[1]) for q in (now, was))
    rows = []
    for k in [*now, *(k for k in was if k not in now and k not in moved.values())]:
        a, b = now.get(k), was.get(moved.get(k, k))
        line = a or b
        n0, n1 = a[5] if a else 0.0, b[5] if b else None
        f, hint = 1.0, False
        if a and b and k[2] == "SH" and a[5] > 0 and b[5] > 0 and a[6] > 0 and b[6] > 0:
            move, times = (a[6] / a[5]) / (b[6] / b[5]), a[5] / b[5]            # price and shares now / then
            if not 0.7 < move < 1.4:
                known = factor(tickers[k[0]]) if tickers.get(k[0]) else None
                f, hint = known or 1.0, known is None and _like_split(times, move)
        if n1 is not None:
            n1 *= f
        status = ("Exited" if not a else "New" if n1 is None else "Unchanged" if abs(n0 - n1) <= 0.5 + 1e-6 * n1 else "Added" if n0 > n1 else "Trimmed") if was else None
        w0, w1 = (a[6] / held if a and held and not k[1] else None), (b[6] / before if b and before and not k[1] else None)
        rows.append({"status": status, "issuer": line[1], "ticker": tickers.get(k[0]), "class": line[2],
                     "type": k[1] or ("Note" if k[2] == "PRN" else "Stock"), "shares": n0 if a else 0, "shares_prev": n1,
                     "shares_chg": n0 / n1 - 1 if a and n1 else None, "value_mn": a[6] / 1e6 if a else None, "value_prev_mn": b[6] / 1e6 if b else None,
                     "weight": w0, "weight_chg": 100 * ((w0 or 0) - (w1 or 0)) if was and not k[1] else None,
                     "price": a[6] / a[5] if a and a[5] > 0 and k[2] == "SH" else None, "cusip": k[0], "_split": f, "_hint": hint})
    rows.sort(key=lambda r: (r["value_mn"] is None, -(r["value_mn"] if r["value_mn"] is not None else r["value_prev_mn"] or 0)))
    return rows


def _prev_quarter(day):
    d = dt.date.fromisoformat(day)
    return (dt.date(d.year, 3 * ((d.month - 1) // 3) + 1, 1) - dt.timedelta(days=1)).isoformat()


def _due(today):
    """The newest quarter end whose 45 days to report are over (a few days' grace for a deadline on a weekend)."""
    q = _prev_quarter(today.isoformat())
    return q if today > dt.date.fromisoformat(q) + dt.timedelta(days=49) else _prev_quarter(q)


def _filer(filer, cik):
    text = str(cik or "").strip() or str(filer or "").strip()
    digits = re.sub(r"(?i)^cik", "", text).strip()
    if not digits.isdigit() or not 0 < int(digits) <= 9_999_999_999:
        raise _bad("Choose a manager, or enter the SEC CIK number of another one (digits only).")
    return digits.zfill(10)


def _compare_filer(cik):
    try:
        sub = C.cached_disk(f"sec_submissions_{cik}", 6 * 3600, lambda: sec_events._get(sec_events.SUBMISSIONS.format(cik=cik), parse="json"))
    except C.CompositeError as e:
        if getattr(e, "http_status", None) == 404:
            raise C.CompositeError(f"SEC EDGAR has no filer with CIK {int(cik)}.", kind="not_covered") from e
        raise
    name = str((sub or {}).get("name") or f"CIK {int(cik)}")
    filings = _filings(sub)
    periods = sorted({f["period"] for f in filings if f["form"].startswith("13F-HR")}, reverse=True)
    notice = next((f for f in filings if f["form"].startswith("13F-NT") and (not periods or f["period"] > periods[0])), None)
    others = []
    if notice:
        try:
            others = _report(cik, notice)["others"]
        except C.CompositeError as e:
            C.partial_from(e, "the notice naming who reports the holdings")
    who = " and ".join(f"{n}" + (f" (CIK {int(c)})" if str(c).isdigit() else "") for n, c in others[:3]) or "another manager"
    if not periods:
        raise C.CompositeError(f"{name} files no holdings of its own on Form 13F" + (f": they are in the report of {who}." if notice else "."), kind="not_covered")
    now, used = holdings(cik, filings, periods[0])
    was, used_was = holdings(cik, filings, periods[1]) if len(periods) > 1 else ({}, [])
    notes = []
    try:
        tickers = _tickers()
    except C.CompositeError as e:
        tickers = {}
        C.partial_from(e, "tickers (SEC fails-to-deliver files)")
    asked = {}

    def factor(sym):
        if sym not in asked:
            asked[sym] = None
            if len(asked) <= SPLITS_MAX:
                try:
                    asked[sym] = _splits(sym, periods[1], periods[0])
                except C.CompositeError as e:
                    C.partial_from(e, f"splits of {sym}")
        return asked[sym]
    rows = compare(now, was, tickers, factor)
    if notice:
        notes.append(f"Later holdings are in the report of {who}.")
    elif periods[0] < _due(C._today()):
        notes.append(f"{name} has filed no holdings report for a quarter after {periods[0]}.")
    if len(periods) < 2:
        notes.append("This is the manager's only holdings report: nothing to compare with.")
    elif periods[1] != _prev_quarter(periods[0]):
        notes.append(f"Compared with {periods[1]}: there is no report for the quarter in between.")
    split = [r for r in rows if r["_split"] != 1.0]
    if split:
        notes.append("Earlier share counts are restated for the split of " + ", ".join(f"{r['ticker']} ({r['_split']:g} for 1)" for r in split[:6]) + ".")
    hint = [r["issuer"] for r in rows if r.pop("_hint")]
    if hint:
        notes.append("Shares and price moved like a stock split, not verified: " + ", ".join(hint[:6]) + ".")
    for r in rows:
        r.pop("_split")
    if any(_report(cik, f)["thousands"] for f in (*used, *used_was)):
        notes.append("Values were filed in thousands of dollars, seen from the prices they imply, and are shown in full.")
    added = [f for f in (*used, *used_was) if f["form"].endswith("/A")]
    if added:
        notes.append("Amended: " + ", ".join(f"{f['period']} on {f['filed']}" for f in added[:4]) + ".")
    return {"name": name, "period": periods[0], "prev": periods[1] if len(periods) > 1 else None, "rows": rows, "notes": notes,
            "filed": used[-1]["filed"], "splits": bool(split),
            "sources": [C.src("SEC EDGAR", f"{name}: Form {f['form']} for {f['period']}, filed {f['filed']}", sec_events.filing_url(cik, f["acc"])) for f in (*used[::-1], *used_was[::-1])],
            "total": sum(r[6] for k, r in now.items() if not k[1]), "total_prev": sum(r[6] for k, r in was.items() if not k[1])}


def filer_13f(filer="0001067983", cik="", change="all", **_):
    """A manager's reported positions at the latest quarter end against the quarter before: new, added, trimmed, exited."""
    who = _filer(filer, cik)
    change = str(change or "all").strip().lower()
    if change not in CHANGES:
        raise _bad(f"Choose the positions to show: {', '.join(CHANGES)}.")
    d = C.cache(("filer_13f", who), VIEW_TTL, lambda: _compare_filer(who))
    n = Counter(r["status"] for r in d["rows"])
    rows = [dict(r) for r in d["rows"] if change == "all" or (r["status"] not in (None, "Unchanged") if change == "moves" else str(r["status"]).lower() == change)]
    held = sum(r["value_mn"] is not None for r in d["rows"])
    notes = [f"{d['name']}: {held} lines, stock worth {d['total'] / 1e9:,.2f} USD bn at {d['period']}"
             + (f" ({d['total_prev'] / 1e9:,.2f} at {d['prev']}). New {n['New']}, added {n['Added']}, trimmed {n['Trimmed']}, exited {n['Exited']}." if d["prev"] else ".")]
    notes += d["notes"]
    if len(rows) > ROWS_MAX:
        notes.append(f"The {ROWS_MAX} largest of {len(rows)} lines are shown.")
    return {"results": rows[:ROWS_MAX], "as_of": d["period"], "filed": d["filed"], "previous": d["prev"], "manager": d["name"], "currency": "USD",
            "sources": [*d["sources"], SRC_MAP, *([SRC_SPLITS] if d["splits"] else [])], "notes": notes,
            "convention": f"Positions at the quarter end {d['period']}, filed {d['filed']}: not the trade dates, and they may have changed since. Long U.S. "
                          "stock, options and convertible notes only. Weight = value / all stock and notes reported. Puts and calls show the underlying shares, without a weight"}


# ---------------------------------------------------------------- one stock, all managers
def set_urls(page):
    """[(name, url)] of the quarterly data sets the SEC lists, newest first."""
    out = {}
    for href in re.findall(r"""(?i)href\s*=\s*['"]([^'"]+)['"]""", page or ""):
        url = urlsplit(urljoin(INDEX, href))
        m = _SET.fullmatch(url.path)
        if m and url.scheme == "https" and url.netloc == "www.sec.gov":
            try:
                end = dt.datetime.strptime(m[2], "%d%b%Y").date()
            except ValueError:
                continue
            out[end] = (f"{m[1]}-{m[2]}", f"https://www.sec.gov{url.path}")
    if not out:
        raise C.CompositeError("SEC lists no quarterly Form 13F data set.", kind="upstream")
    return [out[k] for k in sorted(out, reverse=True)]


def _tsv(z, name, limit=80 * 1024 * 1024):
    info = next(i for i in z.infolist() if i.filename.rsplit("/", 1)[-1].upper() == name)
    if info.file_size > limit:
        raise ValueError(name + " is too long")
    return z.open(info)


def _head(f, *names):
    cols = f.readline().decode("utf-8", "replace").rstrip("\r\n").split("\t")
    return [cols.index(n) for n in names]


def _pick(z):
    """(quarter end, {accession: manager number}): the reports that count for the file's own quarter. Per manager the latest full report
    (original or restatement) and the additions filed after it."""
    amend = {}
    with _tsv(z, "COVERPAGE.TSV") as f:
        a, t = _head(f, "ACCESSION_NUMBER", "AMENDMENTTYPE")
        for line in f:
            r = line.decode("utf-8", "replace").rstrip("\r\n").split("\t")
            if len(r) > t:
                amend[r[a]] = r[t].strip().upper()
    subs = []
    with _tsv(z, "SUBMISSION.TSV") as f:
        a, d, t, c, p = _head(f, "ACCESSION_NUMBER", "FILING_DATE", "SUBMISSIONTYPE", "CIK", "PERIODOFREPORT")
        for line in f:
            r = line.decode("utf-8", "replace").rstrip("\r\n").split("\t")
            if len(r) > max(a, d, t, c, p) and r[t].startswith("13F-HR"):
                subs.append((r[c], dt.datetime.strptime(r[d].title(), "%d-%b-%Y").date(), r[a], r[p].title(), r[t].endswith("/A")))
    period = Counter(s[3] for s in subs).most_common(1)[0][0]
    keep = {}
    for c, _, acc, p, amended in sorted(subs):
        if p != period:
            continue
        if amended and amend.get(acc, "").startswith("NEW") and c in keep:
            keep[c].append(acc)
        else:
            keep[c] = [acc]
    return dt.datetime.strptime(period, "%d-%b-%Y").date().isoformat(), {acc.encode(): i for i, accs in enumerate(keep.values()) for acc in accs}


def _settle(shares, prices):
    """(shares, price) of a security from all managers' lines. The price is the median of value / shares: some managers still report thousands.
    A line whose own price is far off has a wrong share count and is left out, unless it is off by 1000 (the value is)."""
    px = statistics.median(prices)
    if px <= 0:
        return sum(shares), 0.0
    return sum(n for n, p in zip(shares, prices) if 0.5 <= p / px <= 2 or 0.5 <= 1000 * p / px <= 2 or 0.5 <= p / px / 1000 <= 2), px


def read_set(raw):
    """A quarterly ZIP -> {"period", "rows"}: rows is one text, "\\nCUSIP,holders,shares,price,call shares,put shares" per security (compact on disk and in memory)."""
    held, calls, puts = {}, {}, {}
    try:
        with zipfile.ZipFile(raw) as z:
            period, keep = _pick(z)
            with _tsv(z, "INFOTABLE.TSV", MEMBER_MAX) as f:
                at = _head(f, "ACCESSION_NUMBER", "CUSIP", "VALUE", "SSHPRNAMT", "SSHPRNAMTTYPE", "PUTCALL")
                if at != [0, 4, 6, 7, 8, 9]:
                    raise ValueError("unexpected SEC columns")
                for line in f:
                    acc, _, _, _, cusip, _, value, n, kind, side, _ = line.split(b"\t", 10)
                    who = keep.get(acc)
                    if who is None or kind != b"SH":
                        continue
                    try:
                        n, value = float(n), float(value)
                    except ValueError:
                        continue
                    if n <= 0:
                        continue
                    cusip = cusip.strip().upper().rjust(9, b"0")     # some managers write it in small letters or without the leading zeros
                    if side:
                        by = calls if side in (b"Call", b"CALL") else puts
                        by[cusip] = by.get(cusip, 0.0) + n
                        continue
                    got = held.get(cusip)
                    if got is None:
                        got = held[cusip] = [-1, 0, array("d"), array("d")]      # last manager seen (its lines stand together), managers, shares, prices
                    if got[0] != who:
                        got[0] = who
                        got[1] += 1
                    got[2].append(n)
                    got[3].append(value / n)
    except (StopIteration, ValueError, IndexError, zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError) as e:
        raise _unreadable("Form 13F data set") from e
    if not held:
        raise _unreadable("Form 13F data set")
    out = []
    for cusip, (_, holders, shares, prices) in held.items():
        n, px = _settle(shares, prices)
        out.append(f"{cusip.decode('ascii', 'replace')},{holders},{n:.0f},{px:.6g},{calls.get(cusip, 0):.0f},{puts.get(cusip, 0):.0f}")
    return {"period": period, "rows": "\n" + "\n".join(out) + "\n"}


def _quarters():
    """The data sets of the last QUARTERS quarters, newest first, as far as this request's time allows: [{"period", "rows"}]."""
    sets = C.cached_disk("sec_13f_sets", 12 * 3600, lambda: [list(x) for x in set_urls(C.fetch(INDEX, provider=sec_events.PROVIDER, parse="text", ua=sec_events.SEC_UA))])[:QUARTERS]
    out = []
    for i, (name, url) in enumerate(sets):
        disk = f"sec13fq_{name}"
        left = C.time_left(None)
        if i and left is not None and left < QUARTER_S and not (C.CACHE_DIR / f"{disk}.json").exists():
            C.note_partial([f"{len(sets) - i} older quarters (one large SEC file each, read once: refresh to go on)"])
            break
        out.append(C.cache(("sec_13f_set", name), FILE_TTL, lambda url=url: read_set(io.BufferedReader(bdc_soi._RangeFile(url, "Form 13F data set"), BLOCK)), disk=disk))
    return out


def _find(rows, cusip):
    at = rows.find(f"\n{cusip},")
    return [float(x) for x in rows[at + 11:rows.index("\n", at + 1)].split(",")] if at >= 0 else None


def _history(sym):
    want = _plain(sym)
    cusips = sorted(c for c, t in _tickers().items() if _plain(t) == want)
    if not cusips:
        raise C.CompositeError(f"The SEC files give no CUSIP for {sym}, so its 13F holders cannot be looked up.", kind="not_covered")
    rows, blank = [], []
    for q in _quarters():
        got = [x for x in (_find(q["rows"], c) for c in cusips) if x]
        if not got:
            blank.append(q["period"])
            continue
        top = max(got, key=lambda x: x[1])                   # after a CUSIP change a few managers still use the old one
        rows.append({"period": q["period"], "holders": int(max(x[0] for x in got)), "shares": sum(x[1] for x in got), "price": top[2],
                     "calls": sum(x[3] for x in got), "puts": sum(x[4] for x in got)})
    if not rows:
        raise C.CompositeError(f"No manager reports {sym} on Form 13F.", kind="not_covered")
    notes = []
    try:
        for r in rows:
            f = _splits(sym, r["period"])
            r.update(shares=r["shares"] * f, calls=r["calls"] * f, puts=r["puts"] * f, price=r["price"] / f, split=f)
    except C.CompositeError as e:
        C.partial_from(e, "stock splits (Yahoo Finance): share counts are as reported")
    split = [r for r in rows if r.get("split", 1.0) != 1.0]
    if split:
        notes.append(f"Share counts to {split[0]['period']} are restated for later stock splits.")
    if blank:
        notes.append(f"No holder under this CUSIP at {', '.join(blank)}: the company was not listed yet, or its CUSIP has changed.")
    return {"rows": rows, "notes": notes, "cusips": cusips, "splits": bool(split)}


def holders_13f(symbol="AAPL", **_):
    """Managers holding a stock, their shares and their option positions at the last eight quarter ends."""
    sym = (C._syms(symbol, 1) or [""])[0]
    if not sym:
        raise _bad("Enter a ticker (U.S. listing).")
    C.us_only(sym, "Form 13F")
    d = C.cache(("holders_13f", sym), VIEW_TTL, lambda: _history(sym))
    rows = d["rows"]
    out = []
    for i, r in enumerate(rows):
        p = rows[i + 1] if i + 1 < len(rows) and rows[i + 1]["period"] == _prev_quarter(r["period"]) else None
        out.append({"date": r["period"], "holders": r["holders"], "holders_chg": r["holders"] - p["holders"] if p else None, "shares_mn": r["shares"] / 1e6,
                    "shares_chg": r["shares"] / p["shares"] - 1 if p and p["shares"] else None, "value_bn": r["shares"] * r["price"] / 1e9, "price": r["price"],
                    "calls_mn": r["calls"] / 1e6, "puts_mn": r["puts"] / 1e6, "put_call": r["puts"] / r["calls"] if r["calls"] else None})
    old = out[::-1]
    x = [r["date"] for r in old]
    data = [{"type": "bar", "name": "Shares held (mn)", "x": x, "y": [r["shares_mn"] for r in old], "marker": {"color": C.PALETTE[0]},
             "hovertemplate": "%{y:,.1f} mn shares<extra></extra>"},
            {"type": "scatter", "mode": "lines+markers", "name": "Managers holding it (right)", "x": x, "y": [r["holders"] for r in old], "yaxis": "y2",
             "line": {"color": C.PALETTE[1], "width": 2}, "hovertemplate": "%{y:,} managers<extra></extra>"}]
    layout = C._layout(True)
    layout["xaxis"].update(type="category")
    layout["yaxis"].update(title={"text": "mn shares"}, separatethousands=True, rangemode="tozero")
    layout["yaxis2"] = {"overlaying": "y", "side": "right", "showgrid": False, "zeroline": False, "automargin": True, "title": {"text": "managers", "standoff": 8}, "separatethousands": True}
    res = {"data": data, "layout": layout, "results": out, "as_of": out[0]["date"], "currency": "USD", "cusip": ", ".join(d["cusips"]),
           "sources": [SRC_SETS, SRC_MAP, *([SRC_SPLITS] if d["splits"] else [])],
           "convention": "Positions at quarter ends, reported up to 45 days later. Managers of 100 mn USD or more, long positions only; two managers can report the "
                         "same shares, so the sum can exceed the float. Price = the managers' median value per share. Options are in underlying shares, not counted as held"}
    if d["notes"]:
        res["notes"] = d["notes"]
    return res
