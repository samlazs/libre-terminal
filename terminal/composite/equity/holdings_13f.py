"""/x/filer_13f, /x/holders_13f: what investment managers report on Form 13F, quarter against quarter.

Managers of 100 million USD or more list their long U.S. stock, option and convertible positions at each quarter end, within 45 days
after it. No short positions, no cash, no foreign listings. Views on two SEC sources:
  /x/filer_13f     one manager: the information tables (XML) of its last two reports, compared line by line
  /x/holders_13f   one stock: all managers together over eight quarters, from the SEC's Form 13F Data Sets (one ZIP of ~110 MB per
                   quarter). A ZIP is read once, as a stream by byte ranges; only counts and sums per security are kept (~2 MB).
  /x/top_holders   one stock: each manager's shares at the latest quarter end against the quarter before, from the same files. For these two quarters
                   every manager's line is kept as well (~15 MB each, sec13fh_*.zip).

A report is changed by amendments: a RESTATEMENT replaces it, NEW HOLDINGS adds lines to it. Puts and calls are lines of their own
(shares and value are those of the underlying stock) and never count as stock held. A security is known by its CUSIP; the ticker of
a CUSIP comes from the SEC's fails-to-deliver files. Shares are as reported at each quarter end; across a stock split the older
count is restated with the split Yahoo Finance reports. Which stocks to look up is seen from the shares all managers hold, when those files
are read: a split changes them all at once, purchases do not.
"""

from __future__ import annotations

import datetime as dt
import io
import math
import os
import re
import statistics
import xml.etree.ElementTree as ET
import zipfile
import zlib
from array import array
from collections import Counter
from contextlib import contextmanager
from fractions import Fraction
from urllib.parse import urljoin, urlsplit

import composite as C
import valuation
from composite.core import names as N
from composite.core.cache import REFRESH_SINCE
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
SPLITS_MAX = 40                     # split lists fetched per request; the next request goes on
MANY = 10                           # managers that make a CUSIP widely held
EXITS_SHOWN = 100                   # lines kept for closed positions when a list is cut
LISTED_QUARTERS = 2                 # quarters whose managers are kept one by one
BUCKETS = 512                       # parts of such a file: a stock reads one of them
HOLDERS_SHOWN = 50
COVER = "https://data.sec.gov/api/xbrl/companyconcept/CIK{cik}/dei/EntityCommonStockSharesOutstanding.json"
COVER_DAYS = 75                     # a count this near a quarter end stands for it
MOVES_SHOWN = 8                     # buyers and sellers in the chart
SHOWS = {"largest": "Largest", "bought": "Bought most", "sold": "Sold most", "new": "New", "out": "Sold out"}

SRC = C.src("SEC EDGAR", "Form 13F-HR information tables", "https://www.sec.gov/edgar/search/#/forms=13F-HR")
SRC_SETS = C.src("SEC EDGAR", "Form 13F Data Sets: all managers' reports of a quarter", INDEX)
SRC_MAP = C.src("SEC EDGAR", "fails-to-deliver files (ticker of a CUSIP)", shorts.SEC_INDEX)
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
OVERLAP = "Two managers can report the same shares, so the managers' shares can add up to more than exist"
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


@contextmanager
def _saved_first():
    """A forced refresh asks for new data. What never changes once filed or published is taken from its saved copy all the same."""
    token = REFRESH_SINCE.set(None)
    try:
        yield
    finally:
        REFRESH_SINCE.reset(token)


def _kept(key, disk, fn, ttl=FILE_TTL):
    with _saved_first():
        return C.cache(key, ttl, fn, disk=disk)


def _fails(pick, disk, ttl):
    """{CUSIP: [ticker, day, name]} of the fails-to-deliver files that pick(page) chooses: nearly every U.S. listing. The newest day has the last word."""
    def run():
        out = {}
        for url in pick(C.fetch(shorts.SEC_INDEX, provider=sec_events.PROVIDER, parse="text", ua=sec_events.SEC_UA)):
            raw = C.fetch(url, provider=sec_events.PROVIDER, ua=sec_events.SEC_UA)
            try:
                with zipfile.ZipFile(io.BytesIO(raw)) as z, z.open(max(z.infolist(), key=lambda i: i.file_size)) as f:      # some files have no .txt ending
                    for line in f:
                        r = line.decode("utf-8", "replace").split("|")
                        if len(r) > 5 and len(r[1]) == 9 and r[2].strip() and r[0] >= out.get(r[1].upper(), ("", ""))[1]:
                            out[r[1].upper()] = [r[2].strip().upper(), r[0], r[4].strip().upper()]
            except (ValueError, zipfile.BadZipFile, zlib.error, EOFError) as e:
                raise _unreadable("fails-to-deliver file") from e
        if not out:
            raise _unreadable("fails-to-deliver file")
        return out
    return _kept((disk,), disk, run, ttl)


def _listed():
    return _fails(shorts._files, "sec_cusip_names", 7 * 86400)


def _listed_at(period):
    """The same at a quarter end, from the file of the second half of its month: the CUSIPs used then."""
    half = period[:4] + period[5:7] + "b"
    return _fails(lambda page: [u for u in shorts._files(page, None) if u.endswith(f"{half}.zip")], f"sec_cusip_{half}", FILE_TTL)


def _events(sym, until):
    """[(day, new shares per old one)] from Yahoo. A list saved after `until` has every split up to that day."""
    if _events_saved(sym, until):
        with _saved_first():
            return valuation._splits(sym, ttl=FILE_TTL)
    return valuation._splits(sym, ttl=86400)


def _events_saved(sym, until):
    try:
        return dt.date.fromtimestamp((C.CACHE_DIR / f"{C.disk_name('splits_', sym)}.json").stat().st_mtime).isoformat() > until
    except OSError:
        return False


def _is_split(ratio):
    """Whether a ratio is one of shares (2, 3/2, 21/20, 1/15). Yahoo also lists the price adjustment of a spin-off as a split (1.437), which changes no share count."""
    r = Fraction(ratio).limit_denominator(1000)
    return min(r.numerator, r.denominator) <= 4 or max(r.numerator, r.denominator) <= 40


def _for(f):
    return f"{f:g} for 1" if f >= 1 else f"1 for {1 / f:g}"


def _factor(events, after, until, all_held=None):
    """(shares at `until` per share at `after`, whether an event is in doubt). all_held: shares of all managers then / before; it settles a listed
    ratio that is no split by itself, such as a reverse split on the day of a spin-off."""
    f, doubt = 1.0, False
    for day, ratio in events:
        if after < day <= until and ratio > 0:
            if _is_split(ratio):
                f *= ratio
            else:
                doubt = True
    if all_held and 1 < f < 1.6 and math.log(all_held) < 0.25 * math.log(f):
        f = 1.0                                             # a spin-off with a round ratio (1.12): nobody's share count followed it
    if doubt and all_held:
        left = all_held / f
        n = round(max(left, 1 / left))
        if n >= 2 and 0.88 < max(left, 1 / left) / n < 1.12:
            f *= n if left > 1 else 1 / n
        doubt = False
    return f, doubt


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
    """One filing: {"rows", "amendment", "others", "thousands"}, kept on disk. A notice (13F-NT) has no rows and names who reports instead."""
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
        return dict(cover, rows=[[*r[:6], r[6] * scale] for r in rows], thousands=scale > 1 and not old)
    return _kept(("sec_13f", f["acc"]), f"sec13f_{f['acc']}", run)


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
    return {"amendment": f.get("amendmentType", "").upper(), "others": others}


def _filings(sub):
    """13F filings of a manager, newest first: [{"form", "acc", "filed", "period"}]."""
    r = ((sub or {}).get("filings") or {}).get("recent") or {}
    out = [{"form": f, "acc": a, "filed": d, "period": p} for f, a, d, p in zip(r.get("form") or [], r.get("accessionNumber") or [], r.get("filingDate") or [], r.get("reportDate") or [])
           if str(f).startswith("13F-") and a and d and p]
    return sorted(out, key=lambda f: (f["filed"], f["acc"]), reverse=True)


def _amend(base, extra, n, v):
    """(lines of the report with an amendment that says it adds holdings, whether it repeats the report instead). {key: line} both; n and v: the places of the
    share count and the value in a line. It repeats the report when half of its lines are there with the same count (within 1%), when all lines of the report
    come back, when it lists most of a longer report again, or when it is worth the same. Added on top, those positions would count twice."""
    known = [k for k in extra if k in base]
    same = sum(abs(extra[k][n] - base[k][n]) <= 0.01 * abs(base[k][n]) for k in known)
    worth, was = (sum(x[v] for k, x in q.items()) for q in (extra, base))
    repeats = (same >= 0.5 * len(extra) or same == len(base) or (len(base) >= 10 and len(known) >= 0.6 * len(base))
               or (min(len(base), len(extra)) >= 5 and abs(worth - was) <= 0.002 * abs(was)))
    if repeats:                                             # as long as the report: it stands for it. Shorter: it corrects the lines it has
        return (dict(extra) if len(extra) >= 0.7 * len(base) else {**base, **extra}), True
    out = dict(base)
    for k, x in extra.items():
        if k in out:
            x = list(x)
            x[n] += out[k][n]
            x[v] += out[k][v]
        out[k] = x
    return out, False


def holdings(cik, filings, period):
    """{(cusip, put/call, kind): line} at a quarter end, amendments applied; the filings used, oldest first; the days of additions that repeat the report."""
    base, used, again, thousands = {}, [], [], False
    for f in sorted((x for x in filings if x["period"] == period and x["form"].startswith("13F-HR")), key=lambda x: (x["filed"], x["acc"])):
        rep = _report(cik, f)
        rows = {(r[0], r[3], r[4]): r for r in rep["rows"]}
        if f["form"].endswith("/A") and rep["amendment"].startswith("NEW") and base:
            prices = [r[6] / r[5] for r in rep["rows"] if r[4] == "SH" and r[5] > 0]
            if thousands and not rep["thousands"] and prices and statistics.median(prices) < 1:      # too short to tell by itself: as the report it adds to
                rows = {k: [*r[:6], r[6] * 1000] for k, r in rows.items()}
            base, repeats = _amend(base, rows, 5, 6)
            if repeats:
                again.append(f["filed"])
            used.append(f)
        else:
            base, used, again, thousands = rows, [f], [], rep["thousands"]
    return base, used, again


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
    return (r > 1.2 and 0.85 < times * move < 1.15) or (r > 1.9 and abs(r - round(r)) < 1e-3 and 0.6 < times * move < 1.6)


def _pairs(now, was, moved):
    """[(key, line now, line before)] of the stock lines whose share count changed."""
    out = []
    for k, a in now.items():
        b = was.get(moved.get(k, k))
        if b and k[2] == "SH" and min(a[5], b[5], a[6], b[6]) > 0 and abs(a[5] / b[5] - 1) > 1e-6:
            out.append((k, a, b))
    return out


def split_factors(now, was, moved, tickers, prev, period):
    """({key: shares per old share}, [issuers whose move looks like a split that could not be checked]) of the positions of both quarters."""
    pairs = _pairs(now, was, moved)
    price = {k: (a[6] / a[5]) / (b[6] / b[5]) for k, a, b in pairs}

    def wanted(sets):
        """[(ticker, key, shares of all managers now / before)], largest first: where all managers' shares moved together; where that is not known, the price moved."""
        out = []
        for k, a, b in sorted(pairs, key=lambda x: -x[1][6]):
            x, y = (_find(sets[p], c) if p in sets else None for p, c in ((period, k[0]), (prev, b[0])))
            held = x[1] / y[1] if x and y and y[1] > 0 and min(x[0], y[0]) >= 10 else None
            if tickers.get(k[0]) and (not 0.85 <= held <= 1.15 if held else not 0.95 <= price[k] <= 1.4):
                out.append((tickers[k[0]], k, held))
        return out
    sets = _all_held((period, prev))
    want = wanted(sets)
    if len(sets) < 2 and sum(not _events_saved(t, period) for t, _, _ in want) > SPLITS_MAX:
        want = wanted(_all_held((period, prev), load=True))
    new = [t for t in dict.fromkeys(t for t, _, _ in want) if not _events_saved(t, period)][:SPLITS_MAX]
    failed = {}

    def look(w):
        sym, k, held = w
        left = C.time_left(None)
        if (sym in new and (left is None or left > 8)) or _events_saved(sym, period):
            try:
                return k, _factor(_events(sym, period), prev, period, held)
            except C.CompositeError as e:
                failed[k] = e
        return k, None
    with C.cf.ThreadPoolExecutor(max_workers=4) as ex:
        found = dict(ex.map(look, want))
    if failed:
        C.partial_from(next(iter(failed.values())), "stock splits (Yahoo Finance)")
    late = [now[k][1] for k, v in found.items() if v is None and k not in failed]
    if late:
        C.note_partial([f"stock splits of {len(late)} positions, not checked yet ({', '.join(late[:3])}{'...' if len(late) > 3 else ''}): refresh to go on"])
    unsure = [a[1] for k, a, b in pairs if (found[k] is None or found[k][1] if k in found else not tickers.get(k[0]) and not 0.7 < price[k] < 1.4) and _like_split(a[5] / b[5], price[k])]
    return {k: v[0] for k, v in found.items() if v}, unsure


def compare(now, was, tickers, moved, factors):
    """Lines of both quarters side by side: [{...}], largest first, positions no longer held last."""
    held, before = (sum(r[6] for k, r in q.items() if not k[1]) for q in (now, was))
    rows = []
    for k in [*now, *(k for k in was if k not in now and k not in moved.values())]:
        a, b = now.get(k), was.get(moved.get(k, k))
        line = a or b
        n0, n1 = a[5] if a else 0.0, b[5] if b else None
        f = factors.get(k, 1.0)
        if n1 is not None:
            n1 *= f
        status = ("Exited" if not a else "New" if n1 is None else "Unchanged" if abs(n0 - n1) <= 0.5 + 1e-6 * n1 else "Added" if n0 > n1 else "Trimmed") if was else None
        w0, w1 = (a[6] / held if a and held and not k[1] else None), (b[6] / before if b and before and not k[1] else None)
        rows.append({"status": status, "issuer": line[1], "ticker": tickers.get(k[0]), "class": line[2],
                     "type": k[1] or ("Note" if k[2] == "PRN" else "Stock"), "shares": n0 if a else 0, "shares_prev": n1,
                     "shares_chg": n0 / n1 - 1 if a and n1 else None, "value_mn": a[6] / 1e6 if a else None, "value_prev_mn": b[6] / 1e6 if b else None,
                     "weight": w0, "weight_chg": 100 * ((w0 or 0) - (w1 or 0)) if was and not k[1] else None,
                     "price": a[6] / a[5] if a and a[5] > 0 and k[2] == "SH" else None, "cusip": k[0], "_split": f})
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
        if getattr(e, "http_status", None) == 404 or C.kind_of(e) == "not_covered":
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
    now, used, again = holdings(cik, filings, periods[0])
    was, used_was, again_was = holdings(cik, filings, periods[1]) if len(periods) > 1 else ({}, [], [])
    notes = []
    try:
        tickers = {c: v[0] for c, v in _listed().items()}
    except C.CompositeError as e:
        tickers = {}
        C.partial_from(e, "tickers (SEC fails-to-deliver files)")
    moved = _same_name(now, was)
    factors, unsure = split_factors(now, was, moved, tickers, periods[1], periods[0]) if was else ({}, [])
    rows = compare(now, was, tickers, moved, factors)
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
        notes.append("Earlier share counts are restated for the split of " + ", ".join(f"{r['ticker']} ({_for(r['_split'])})" for r in split[:6]) + ".")
    if unsure:
        notes.append("Shares and price moved like a stock split, not verified: " + ", ".join(unsure[:6]) + ".")
    for r in rows:
        r.pop("_split")
        if was and not now:                                  # an empty list is no sale of everything
            r.update(status="Not reported", shares_chg=None, weight_chg=None)
    if was and not now:
        notes.append(f"{name} lists no position on {periods[0]}, as when it asks the SEC to keep its list confidential for now: nothing here is read as sold.")
    if any(_report(cik, f)["thousands"] for f in (*used, *used_was)):
        notes.append("Values were filed in thousands of dollars, seen from the prices they imply, and are shown in full.")
    added = [f for f in (*used, *used_was) if f["form"].endswith("/A")]
    if added:
        notes.append("Amended: " + ", ".join(f"{f['period']} on {f['filed']}" for f in added[:4]) + ".")
    if again or again_was:
        notes.append(f"Marked as added holdings, but repeats the report, so its lines replace those of the report: the amendment filed on {' and '.join((*again, *again_was))}.")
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
    notes = [f"{d['name']}: {held} lines, stock and notes worth {d['total'] / 1e9:,.2f} USD bn at {d['period']}"
             + (f" ({d['total_prev'] / 1e9:,.2f} at {d['prev']}). New {n['New']}, added {n['Added']}, trimmed {n['Trimmed']}, exited {n['Exited']}." if d["prev"] else ".")]
    notes += d["notes"]
    if len(rows) > ROWS_MAX:
        gone = [r for r in rows if r["status"] == "Exited"]
        shown = gone[:max(EXITS_SHOWN, ROWS_MAX - (len(rows) - len(gone)))]
        rows = [r for r in rows if r["status"] != "Exited"][:ROWS_MAX - len(shown)] + shown
        notes.append(f"Largest lines only: {len(rows) - len(shown)} positions held and {len(shown)} of the {len(gone)} exited.")
    return {"results": rows, "as_of": d["period"], "filed": d["filed"], "previous": d["prev"], "manager": d["name"], "currency": "USD",
            "sources": [*d["sources"], SRC_MAP, *([SRC_SPLITS] if d["splits"] else [])], "notes": notes,
            "convention": f"Positions at the quarter end {d['period']}, filed {d['filed']}: not the trade dates, and they may have changed since. Long U.S. "
                          "stock, options and convertible notes only. Weight = value / all stock and notes reported. Puts and calls show the underlying shares, without a weight. "
                          "A security whose name and CUSIP both changed shows as exited and new"}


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
    """(quarter end, {accession: manager number}, [(CIK, name)] by manager number): the reports that count for the file's own quarter. Per manager the
    latest full report (original or restatement) and the additions filed after it."""
    amend, names = {}, {}
    with _tsv(z, "COVERPAGE.TSV") as f:
        cols = f.readline().decode("utf-8", "replace").rstrip("\r\n").split("\t")
        a, t, who = cols.index("ACCESSION_NUMBER"), cols.index("AMENDMENTTYPE"), cols.index("FILINGMANAGER_NAME") if "FILINGMANAGER_NAME" in cols else None
        for line in f:
            r = line.decode("utf-8", "replace").rstrip("\r\n").split("\t")
            if len(r) > t:
                amend[r[a]] = r[t].strip().upper()
                names[r[a]] = r[who].strip() if who is not None and len(r) > who else ""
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
    return dt.datetime.strptime(period, "%d-%b-%Y").date().isoformat(), {acc.encode(): i for i, accs in enumerate(keep.values()) for acc in accs}, [(c, names.get(accs[-1], "")) for c, accs in keep.items()]


def _true_price(p, px):
    """Whether a line's own price is the security's, or off by the thousands its value is written in."""
    return 0.5 <= p / px <= 2 or 0.5 <= 1000 * p / px <= 2 or 0.5 <= p / px / 1000 <= 2


def _settle(shares, prices):
    """(shares, price) of a security from all managers' lines. The price is the median of value / shares: some managers still report thousands.
    A line whose own price is far off has a wrong share count and is left out, unless it is off by 1000 (the value is)."""
    px = statistics.median_high(prices)                      # never between a value in dollars and one in thousands
    if px <= 0:
        return sum(shares), 0.0
    return sum(n for n, p in zip(shares, prices) if _true_price(p, px)), px


def _write_lists(path, ciks, held, settled):
    """Every manager's shares of every security, one ZIP: managers.txt ("CIK<tab>lines of stock<tab>name" by manager number) and BUCKETS parts, chosen by the CUSIP, with one
    line "CUSIP;manager,shares;manager,shares..." per security. Lines left out of the sums are left out here too."""
    parts, count = [[] for _ in range(BUCKETS)], Counter()
    for cusip, got in held.items():
        parts[zlib.crc32(cusip) % BUCKETS].append(cusip)
        count.update(set(got[4]))
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("managers.txt", "\n".join(f"{c}\t{count[i]}\t{n}" for i, (c, n) in enumerate(ciks)))
            for i, part in enumerate(parts):
                lines = []
                for cusip in part:
                    _, _, shares, prices, whose = held[cusip]
                    px, by = settled[cusip], {}
                    for who, n, p in zip(whose, shares, prices):
                        if px <= 0 or _true_price(p, px):
                            by[who] = by.get(who, 0.0) + n
                    lines.append(f"{cusip.decode('ascii', 'replace')};" + ";".join(f"{w},{n:.0f}" for w, n in by.items()))
                z.writestr(f"{i}.txt", "\n".join(lines))
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def read_set(raw, lists=None):
    """A quarterly ZIP -> {"period", "rows"}: rows is one text, "\\nCUSIP,holders,shares,price,call shares,put shares" per security (compact on disk and in memory).
    lists: the file to write every manager's shares to, by security."""
    held, calls, puts, parts = {}, {}, {}, {}

    def add(who, cusip, side, n, value):
        if side:
            by = calls if side in (b"Call", b"CALL") else puts
            by[cusip] = by.get(cusip, 0.0) + n
            return
        got = held.get(cusip)
        if got is None:
            got = held[cusip] = [-1, 0, array("d"), array("d"), array("I")]      # last manager seen (its lines stand together), managers, shares, prices, whose line
        if got[0] != who:
            got[0] = who
            got[1] += 1
        got[2].append(n)
        got[3].append(value / n)
        if lists:
            got[4].append(who)
    try:
        with zipfile.ZipFile(raw) as z:
            period, keep, ciks = _pick(z)
            several = {w for w, n in Counter(keep.values()).items() if n > 1}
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
                    if who in several:                              # a report with additions: put together below
                        line = parts.setdefault(who, {}).setdefault(acc, {}).setdefault((cusip, side.title()), [0.0, 0.0])
                        line[0] += n
                        line[1] += value
                    else:
                        add(who, cusip, side, n, value)
            for who, reports in parts.items():
                base = {}
                for acc in (a for a, w in keep.items() if w == who and a in reports):
                    base = _amend(base, reports[acc], 0, 1)[0] if base else reports[acc]
                for (cusip, side), (n, value) in base.items():
                    add(who, cusip, side, n, value)
    except (StopIteration, ValueError, IndexError, zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError) as e:
        raise _unreadable("Form 13F data set") from e
    if not held:
        raise _unreadable("Form 13F data set")
    out, settled = [], {}
    for cusip, (_, holders, shares, prices, _) in held.items():
        n, px = _settle(shares, prices)
        settled[cusip] = px
        out.append(f"{cusip.decode('ascii', 'replace')},{holders},{n:.0f},{px:.6g},{calls.get(cusip, 0):.0f},{puts.get(cusip, 0):.0f}")
    if lists:
        _write_lists(lists, ciks, held, settled)
    return {"period": period, "rows": "\n" + "\n".join(out) + "\n"}


def _sets():
    return C.cached_disk("sec_13f_sets", 12 * 3600, lambda: [list(x) for x in set_urls(C.fetch(INDEX, provider=sec_events.PROVIDER, parse="text", ua=sec_events.SEC_UA))])


def _read_kept(name, url):
    new = name in [n for n, _ in _sets()[:LISTED_QUARTERS]]
    return _kept(("sec_13f_set", name), f"sec13fq_{name}", lambda: _read(name, url, new))


def _lists_path(name):
    return C.CACHE_DIR / f"sec13fh_{name}.zip"


def _read(name, url, lists=False):
    got = read_set(io.BufferedReader(bdc_soi._RangeFile(url, "Form 13F data set"), BLOCK), _lists_path(name) if lists else None)
    if lists:
        keep = {_lists_path(n).name for n, _ in _sets()[:LISTED_QUARTERS + 1]}      # this view's own files of quarters it no longer shows
        for old in C.CACHE_DIR.glob("sec13fh_*.zip"):
            if old.name not in keep:
                try:
                    old.unlink()
                except OSError:                                                      # open in another request: the next quarter's file tries again
                    pass
    return got


def _holding(name, url, cusips):
    """({CIK: [name, {CUSIP: shares}]} of the managers holding any of these, {CIK} of all managers that report any stock) at a listed quarter."""
    path = _lists_path(name)
    with sec_events._file_lock(path.name):
        if not path.exists():                                # the counts were saved before the lists were, or the cache was trimmed
            if _short_of_time():
                C.note_partial(["the managers' own lines (one large SEC file per quarter, read once: refresh to go on)"])
                return None
            _read(name, url, True)
        try:
            with zipfile.ZipFile(path) as z:
                managers = [line.split("\t", 2) for line in z.read("managers.txt").decode("utf-8").split("\n")]
                out = {}
                for cusip in cusips:
                    text = "\n" + z.read(f"{zlib.crc32(cusip.encode()) % BUCKETS}.txt").decode("utf-8") + "\n"
                    at = text.find(f"\n{cusip};")
                    for x in text[at + 11:text.index("\n", at + 1)].split(";") if at >= 0 else ():
                        who, n = x.split(",")
                        cik, _, filer = managers[int(who)]
                        filer = filer.strip(" \\")
                        out.setdefault(cik, [filer or f"CIK {int(cik)}", {}])[1][cusip] = float(n)
        except (OSError, ValueError, IndexError, KeyError, zipfile.BadZipFile, zlib.error) as e:
            path.unlink(missing_ok=True)                     # read again next time
            raise _unreadable("saved list of 13F holders") from e
    return out, {c for c, lines, _ in managers if int(lines)}     # one that files a report without a line has not sold everything


def _is_kept(name):
    return (C.CACHE_DIR / f"sec13fq_{name}.json").exists()


def _short_of_time():
    left = C.time_left(None)
    return left is not None and left < QUARTER_S


def _quarters(count=QUARTERS):
    """The data sets of the last quarters, newest first, as far as this request's time allows: [{"period", "rows"}]."""
    sets = _sets()[:count]
    out, failed = [], None
    for i, (name, url) in enumerate(sets):
        if i and not _is_kept(name) and _short_of_time():
            C.note_partial([f"{len(sets) - i} older quarters (one large SEC file each, read once: refresh to go on)"])
            break
        try:
            out.append(_read_kept(name, url))
        except C.CompositeError as e:
            failed = failed or e
            C.partial_from(e, f"Form 13F data set {name}")
    if not out:
        raise failed
    return out


def _all_held(periods, load=False):
    """{quarter end: rows} of the data sets of these quarters that are read already; load: read the others now, if there is time."""
    out = {}
    try:
        for name, url in _sets():
            first = dt.datetime.strptime(name[:9], "%d%b%Y").date()           # a file has the reports filed over three months, from the last month of the quarter
            end = _prev_quarter((first + dt.timedelta(days=40)).isoformat())
            if end in periods and (_is_kept(name) or (load and not _short_of_time())):
                q = _read_kept(name, url)
                out[q["period"]] = q["rows"]
    except C.CompositeError as e:
        C.partial_from(e, "all managers' share counts, which show the stock splits")          # the positions are then looked up one by one
    return out


def _find(rows, cusip):
    at = rows.find(f"\n{cusip},")
    return [float(x) for x in rows[at + 11:rows.index("\n", at + 1)].split(",")] if at >= 0 else None


def _cusips(sym, quarters):
    """The CUSIPs of a stock, the one in use first, then the earlier ones. A ticker passes from one company to another too: an earlier CUSIP is the same
    stock if both have the same price at a quarter end; else only if they were never widely held side by side, and the issuer's number or name is alike or the shares held passed from one to the other."""
    want = _plain(sym)
    now = sorted(((v[1], c, v[2]) for c, v in _listed().items() if _plain(v[0]) == want), reverse=True)
    if not now:
        raise C.CompositeError(f"The SEC files give no CUSIP for {sym}, so its 13F holders cannot be looked up.", kind="not_covered")
    _, main, name = now[0]

    def passed(pairs):
        """Whether the shares held under the other CUSIP, at the last quarter end it was the usual one, are about those held under this one at the next."""
        for (a, _), (a_old, b_old) in zip(pairs, pairs[1:]):         # newest first
            if a and b_old and b_old[0] >= MANY and b_old[0] > 5 * (a_old or [0])[0]:
                return 0.8 <= a[1] / b_old[1] <= 1.25 if b_old[1] else False
        return False

    def same(cusip, other):
        if cusip in out:
            return False
        pairs = [(_find(q["rows"], main), _find(q["rows"], cusip)) for q in quarters]
        if any(a and b and b[2] > 0 and abs(a[2] / b[2] - 1) < 0.005 for a, b in pairs):
            return True                                     # one ticker and one price at the same quarter end
        if any(a and b and min(a[0], b[0]) >= MANY and min(a[0], b[0]) > 0.2 * max(a[0], b[0]) for a, b in pairs):
            return False
        return cusip[:6] == main[:6] or re.split(r"\W+", other)[0] == re.split(r"\W+", name)[0] or _plain(other)[:8] == _plain(name)[:8] or passed(pairs)
    out = [main]
    out += [c for _, c, other in now[1:] if same(c, other)]
    tried = set()
    for _ in range(4):
        count = [max((x[0] for x in (_find(q["rows"], c) for c in out) if x), default=0) for q in quarters]
        gap = next((q["period"] for i, q in enumerate(quarters) if q["period"] not in tried and count[i] < 0.25 * max(count[:i], default=1)), None)
        if not gap:
            break
        tried.add(gap)
        try:
            more = [c for c, v in _listed_at(gap).items() if _plain(v[0]) == want and same(c, v[2])]
        except C.CompositeError as e:
            C.partial_from(e, f"the CUSIP of {sym} at {gap}")
            break
        out += more
    return out


def _history(sym):
    quarters = _quarters()
    cusips = _cusips(sym, quarters)
    rows, blank = [], []
    for q in quarters:
        got = [x for x in (_find(q["rows"], c) for c in cusips) if x]
        if not got:
            blank.append(q["period"])
            continue
        top = max(got, key=lambda x: x[0])                   # around a CUSIP change some managers use the old one, a few with the count before a split
        rows.append({"period": q["period"], "holders": int(sum(x[0] for x in got)), "price": top[2],
                     "shares": sum(x[1] if not top[2] or 0.7 < x[2] / top[2] < 1.4 else x[1] * x[2] / top[2] for x in got),
                     "calls": sum(x[3] for x in got), "puts": sum(x[4] for x in got)})
    if not rows:
        raise C.CompositeError(f"No manager reports {sym} on Form 13F.", kind="not_covered")
    notes = []
    try:
        events = valuation._splits(sym, ttl=86400)
        f, until, held = 1.0, "9999-12-31", None
        for r in rows:                                       # newest first: each step back adds the splits in between
            f *= _factor(events, r["period"], until, held and held / r["shares"] if r["shares"] else None)[0]
            until, held = r["period"], r["shares"]
            r.update(shares=r["shares"] * f, calls=r["calls"] * f, puts=r["puts"] * f, price=r["price"] / f, split=f)
    except C.CompositeError as e:
        C.partial_from(e, "stock splits (Yahoo Finance): share counts are as reported")
    split = [r for r in rows if r.get("split", 1.0) != 1.0]
    if split:
        notes.append(f"Share counts to {split[0]['period']} are restated for later stock splits.")
    if blank:
        notes.append(f"No holder at {', '.join(blank)}: the stock was not listed yet, or no earlier CUSIP could be tied to it.")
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
    now, notes = None, list(d["notes"])
    try:
        now = sides(sym)
    except C.CompositeError as e:
        if C.kind_of(e) != "not_covered":
            C.partial_from(e, "the managers' own lines of the last two quarters")
    gone = _gone_note(now) if now and now["period"] == out[0]["date"] else ""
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
                         "same shares, so the sum can exceed the float. The number of managers rises with the share price and with the number of managers that report at all: a small position (under 10,000 "
                         "shares and 200,000 USD) may be left out; read the shares for the direction. Reports filed more than two months after the quarter are missing, and lines whose own price is far from the median are left "
                         "out of the shares. Price = the managers' median value per share. Options are in underlying shares, not counted as held"}
    if gone:                                                 # said in the picture too: the bar alone would read as selling
        missing = sum(r["shares_prev"] for r in now["gone"]) / 1e6
        data.insert(1, {"type": "bar", "name": "Of managers with no report now, a quarter before (mn)", "x": x, "y": [None] * (len(x) - 1) + [missing],
                        "marker": {"color": C.INK["muted"]}, "hovertemplate": "%{y:,.1f} mn shares a quarter before, no report now<extra></extra>"})
        layout["barmode"] = "stack"
        notes.insert(0, f"The grey part of the latest bar is not a sale.{gone}")
    if notes:
        res["notes"] = notes
    return res


def _outstanding(sym):
    """Shares outstanding now, as Yahoo gives them, or None."""
    n = C.num((C._first("equity/ownership/share_statistics", sym, provider="yfinance") or {}).get("outstanding_shares"))
    return n if n and n > 0 else None


def _cover_count(sym, period, events, now):
    """(shares outstanding, day) from the cover of the 10-Q or 10-K nearest a quarter end, in shares of today, or None. Companies with several classes give no single
    count there; one far from Yahoo's is of something else."""
    def read():
        try:
            got = sec_events._get(COVER.format(cik=cik), parse="json")
        except C.CompositeError as e:
            if C.kind_of(e) in ("timeout", "rate_limited", "upstream") and "404" not in str(e):
                raise
            return {"rows": []}
        return {"rows": [[x.get("end"), x.get("val"), x.get("filed")] for x in ((got or {}).get("units") or {}).get("shares") or []][-40:]}
    try:
        cik = sec_events.cik_for(sym)
        rows = C.cached_disk(f"sec_cover_shares_{cik}", 86400, read)["rows"] if cik else []
    except C.CompositeError as e:
        C.partial_from(e, "shares outstanding at the quarter end")
        return None
    at = dt.date.fromisoformat(period)
    near = [(abs((dt.date.fromisoformat(d) - at).days), d, n) for d, n, _ in rows if d and C.num(n)]
    gap, day, n = min(near, default=(999, None, None))
    if gap > COVER_DAYS:
        return None
    n *= _factor(events, day, "9999-12-31")[0]
    return (n, day) if not now or 0.4 < n / now < 2.5 else None


def _sides(sym):
    """Every manager's shares of a stock at the last two quarter ends, side by side, in shares of today: {"period", "prev", "rows", ...}."""
    quarters = _quarters(LISTED_QUARTERS)
    cusips = _cusips(sym, quarters)
    if len(quarters) < 2:
        raise C.CompositeError("The SEC's files of the last two quarters are still being read: refresh in a minute.", kind="timeout")
    sets = _sets()[:LISTED_QUARTERS]
    sides, filers, totals, prices = [], [], [], []
    for (name, url), q in zip(sets, quarters):
        px = {c: x[2] for c in cusips if (x := _find(q["rows"], c))}
        top = max(px, key=lambda c: _find(q["rows"], c)[0], default=None)
        got = _holding(name, url, cusips) if top else ({}, set())
        if got is None:
            raise C.CompositeError("The SEC's files of the last two quarters are still being read: refresh in a minute.", kind="timeout")
        main = px.get(top)                                   # a few managers still use the old CUSIP, with the count before a split
        side = {cik: [who, sum(n if not main or not px.get(c) or 0.7 < px[c] / main < 1.4 else n * px[c] / main for c, n in by.items())] for cik, (who, by) in got[0].items()}
        sides.append(side)
        filers.append(got[1])
        totals.append(sum(n for _, n in side.values()))
        prices.append(main)
    now, was = sides
    if not now and not was:
        raise C.CompositeError(f"No manager reports {sym} on Form 13F.", kind="not_covered")
    period, prev = (q["period"] for q in quarters)
    f0 = f1 = 1.0
    events = []
    try:
        events = valuation._splits(sym, ttl=86400)
        f0 = _factor(events, period, "9999-12-31")[0]
        f1 = f0 * _factor(events, prev, period, totals[0] / totals[1] if totals[1] else None)[0]
    except C.CompositeError as e:
        C.partial_from(e, "stock splits (Yahoo Finance): share counts are as reported")
    price = prices[0] / f0 if prices[0] else None
    current = _outstanding(sym)
    out, out_day = _cover_count(sym, period, events, current) or (current, None)
    rows = []
    for cik in {**now, **was}:
        a, b = now.get(cik), was.get(cik)
        n0, n1 = a[1] * f0 if a else 0.0, b[1] * f1 if b else 0.0
        if a and b:
            status = "Unchanged" if abs(n0 - n1) <= 0.5 + 1e-6 * n1 else "Added" if n0 > n1 else "Trimmed"
        elif a:
            status = "New" if cik in filers[1] else "New filer"
        else:
            status = "Sold out" if cik in filers[0] else "No report"
        known = status not in ("New filer", "No report")     # another entity of the same group can report the position now, or did before
        rows.append({"holder": (a or b)[0], "status": status, "shares": n0, "pct_out": n0 / out if out else None, "value_usd": round(n0 * price) if price else None,
                     "shares_prev": n1 if b or known else None, "change": n0 - n1 if known else None, "change_pct": n0 / n1 - 1 if a and b and n1 else None, "cik": cik})
    rows.sort(key=lambda r: -r["shares"])
    both = [r for r in rows if r["change"] is not None]
    was_held = sum(r["shares_prev"] for r in both)
    return {"rows": rows, "period": period, "prev": prev, "cusips": cusips, "outstanding": out, "outstanding_day": out_day, "outstanding_now": current, "split": f1 != 1.0, "shares": totals[0] * f0, "shares_prev": totals[1] * f1,
            "change": sum(r["shares"] for r in both) / was_held - 1 if was_held else None,          # of the managers with a report at both quarter ends
            "gone": sorted((r for r in rows if r["status"] == "No report"), key=lambda r: -r["shares_prev"])}


def sides(sym):
    return C.cache(("holders_sides", sym), VIEW_TTL, lambda: _sides(sym))


def _moved(rows, up):
    """Rows of managers that bought (up) or sold, largest move first; a manager without a report on one side is not among them."""
    return sorted((r for r in rows if r["change"] and (r["change"] > 0) == up and r["status"] != "Unchanged"), key=lambda r: -abs(r["change"]))


def _count_changed(d):
    """Says so when the company has many more, or fewer, shares now than at the count used for the quarter end."""
    was, now = d["outstanding"], d["outstanding_now"]
    if not d["outstanding_day"] or not now or 0.95 < now / was < 1.05:
        return ""
    return f"The company has {now / 1e6:,.1f} mn shares now, {was / 1e6:,.1f} mn on {d['outstanding_day']}: each percent is {'lower' if now > was else 'higher'} today"


def _moves_note(d):
    n = Counter(r["status"] for r in d["rows"])
    text = f"From {d['prev']} to {d['period']}: {n['Added']:,} managers added, {n['Trimmed']:,} trimmed, {n['New']:,} are new and {n['Sold out']:,} sold out."
    if n["New filer"] or n["No report"]:
        text += (f" {n['New filer']:,} holder{'' if n['New filer'] == 1 else 's'} reported no stock at all the quarter before and {n['No report']:,} report{'s' if n['No report'] == 1 else ''} none now: no purchase or sale is read from that, "
                 "it can be a report still to come or another company of the same group.")
    return text + _gone_note(d)


def _gone_note(d, short=False):
    """Names a large holder without a report now, when it alone moves the total by a quarter of a percent or more."""
    big = [r for r in d["gone"] if d["shares_prev"] and r["shares_prev"] / d["shares_prev"] >= 0.0025]
    if not big:
        return ""
    if short:
        return f"{N.firm(big[0]['holder'])} ({big[0]['shares_prev'] / 1e6:,.1f} mn before) reports no position now: not counted as a sale"
    return f" {N.firm(big[0]['holder'])} ({big[0]['shares_prev'] / 1e6:,.1f} mn shares the quarter before) now reports no position in any stock: not counted as a sale."


def _sym(symbol):
    sym = (C._syms(symbol, 1) or [""])[0]
    if not sym:
        raise _bad("Enter a ticker (U.S. listing).")
    C.us_only(sym, "Form 13F")
    return sym


def top_holders(symbol="AAPL", show="largest", **_):
    """Managers holding a stock at the latest quarter end against the quarter before: the largest, or those that bought, sold, came in or left."""
    show = str(show or "largest").strip().lower()
    if show not in SHOWS:
        raise _bad(f"Choose what to show: {', '.join(SHOWS)}.")
    sym = _sym(symbol)
    d = sides(sym)
    rows = d["rows"]
    if show == "largest":
        rows = [r for r in rows if r["shares"] > 0]
    elif show in ("bought", "sold"):
        rows = _moved(rows, show == "bought")
    else:
        rows = [r for r in rows if r["status"] == ("New" if show == "new" else "Sold out")]
        rows.sort(key=lambda r: -abs(r["change"] or 0))
    notes = [_moves_note(d)]
    if len(rows) > HOLDERS_SHOWN:
        notes.append(f"The {HOLDERS_SHOWN} largest of {len(rows):,}.")
    if d["split"]:
        notes.append("Share counts are restated for stock splits since.")
    if d["outstanding"] is None:
        notes.append("The percent of shares is blank: Yahoo Finance gives no count of shares outstanding.")
    changed = _count_changed(d)
    if changed:
        notes.append(changed + ".")
    out = {"results": [N.shown(dict(r), holder=N.firm(r["holder"])) for r in rows[:HOLDERS_SHOWN]], "as_of": d["period"], "previous": d["prev"], "currency": "USD",
           "sources": [SRC_SETS, SRC_MAP, SRC_SPLITS, C.src("SEC EDGAR", "shares outstanding on the cover of the 10-Q or 10-K", "https://data.sec.gov/api/xbrl/") if d["outstanding_day"] else
                       C.src("Yahoo Finance", "shares outstanding", f"https://finance.yahoo.com/quote/{sym}/key-statistics/")], "notes": notes,
           "convention": f"Shares at the quarter end {d['period']} as each manager reports them on Form 13F, up to 45 days later: not today's position. {OVERLAP}. "
                         f"% of shares = shares / shares outstanding {'on ' + d['outstanding_day'] if d['outstanding_day'] else 'now'}. Value = shares x the managers' median price at the quarter end"}
    return out


def _q_label(iso):
    d = dt.date.fromisoformat(iso[:10])
    return f"Q{(d.month - 1) // 3 + 1}", d.year


def holder_moves(symbol="AAPL", **_):
    """The managers that bought and sold most of a stock in the latest quarter, as bars."""
    sym = _sym(symbol)
    d = sides(sym)
    up, down = _moved(d["rows"], True)[:MOVES_SHOWN], _moved(d["rows"], False)[:MOVES_SHOWN]
    rows = [*up, *down]
    if not rows:
        raise C.CompositeError(f"No manager changed its position in {sym} between {d['prev']} and {d['period']}.", kind="not_covered")

    def short(name):
        name = N.firm(name)
        name = re.sub(r"(?i),?\s+a distinct business unit of\b.*", "", name)
        name = re.sub(r"(?i)[,.]?\s+(limited partnership|l\.?l\.?c|inc|l\.?p|l\.?l\.?p|ltd|corp|co|plc)\.?(?=$|\s|/)", "", name).strip(" ,./&")
        if len(name) <= 24:
            return name
        cut = name[:24].rsplit(" ", 1)[0] if " " in name[:24] else ""
        return (cut if len(cut) >= 6 else name[:23]).rstrip(" ,./&-") + "…"
    unit, by = ("mn", 1e6) if max(abs(r["change"]) for r in rows) >= 1e6 else ("thousand", 1e3)
    seen = Counter(short(r["holder"]) for r in rows)
    label = [short(r["holder"]) + (f" ({int(r['cik'])})" if seen[short(r["holder"])] > 1 else "") for r in rows]
    q0, y0 = _q_label(d["prev"])
    q1, y1 = _q_label(d["period"])
    span = f"{q0}–{q1} {y1}" if y0 == y1 else f"{q0} {y0}–{q1} {y1}"
    layout = C._layout(False, margin={"l": 8, "r": 16, "t": 10, "b": 40})
    layout["yaxis"].update(autorange="reversed", type="category", showgrid=False, automargin=True)
    layout["xaxis"].update(title={"text": f"Share change ({unit}), {span}"}, showgrid=True, gridcolor=C.INK["grid"], zeroline=True, zerolinecolor=C.INK["axis"], separatethousands=True)
    layout["hovermode"] = "closest"
    res = {"data": [{"type": "bar", "orientation": "h", "y": label, "x": [r["change"] / by for r in rows], "marker": {"color": [C.UP if r["change"] > 0 else C.DOWN for r in rows]},
                     "customdata": [[N.firm(r["holder"]), r["status"], r["shares"]] for r in rows],
                     "hovertemplate": "%{customdata[0]}<br>%{customdata[1]}: %{x:+,.2f} " + unit + " shares<br>now %{customdata[2]:,.0f}<extra></extra>"}],
           "layout": layout, "results": [N.shown(dict(r), holder=N.firm(r["holder"])) for r in rows], "as_of": d["period"], "currency": "USD", "sources": [SRC_SETS, SRC_MAP, SRC_SPLITS],
           "notes": [_moves_note(d)],
           "convention": f"Change in reported shares between two quarter ends (Form 13F, up to 45 days late), restated for splits: not the dates of the trades. {OVERLAP}"}
    return res
