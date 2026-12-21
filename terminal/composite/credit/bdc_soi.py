"""/x/bdc_soi: private credit marks from the schedules of investments business development companies (BDCs) file.

Two SEC sources, joined on CIK and period:
  BDC Data Sets        monthly ZIPs with soi.tsv, every tagged row of the schedule of investments in the 10-Qs and 10-Ks
                       filed that month. Only soi.tsv is read, by HTTP byte ranges (~5 MB of a ~75 MB file), as a stream:
                       nothing but the per-company summary is kept, and no ZIP is written to disk.
  XBRL frames          InvestmentOwnedAtFairValue / InvestmentOwnedAtCost: the totals each company reports for the same date.

A filing tags one investment on several axes and also tags its subtotals, a joint venture's own holdings, money-market funds,
affiliate roll-forwards and the previous year-end. Rows count only when they are at the filing's own period, name an investment
and carry both cost and fair value; unfunded commitments and derivatives never count. What remains must add up to the reported
cost and fair value within RECONCILE: rows of the kinds listed in _kinds are dropped only when that makes the sums agree. Fair
value, cost and the mark always come from the reported totals; the mix columns are blank for a schedule that does not add up.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import itertools
import re
import statistics
import zipfile
import zlib
from collections import Counter
from urllib.parse import urljoin, urlsplit

import composite as C
from composite.equity import sec_events

INDEX = "https://www.sec.gov/data-research/sec-markets-data/bdc-data-sets"
FRAME = "https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/CY{y}Q{q}I.json"
MONTHS = 4                          # monthly files read: a 10-K season leaves up to four months between two filings
BLOCK = 4 * 1024 * 1024             # bytes per range request
MEMBER_MAX = 600 * 1024 * 1024      # an soi.tsv longer than this is not read (113 MB in November 2026)
DISK_TTL = 3 * 86400                # the files are monthly
RECONCILE = 0.02
CLASSED = 0.90                      # share of fair value a mix column must cover
SPREAD_COVER = 0.50                 # floating-rate share of the debt a mean spread needs
FRAME_QUARTERS = 3

SRC_SOI = C.src("SEC", "BDC Data Sets: schedules of investments (soi.tsv) of 10-Q and 10-K filings", INDEX)
SRC_FRAMES = C.src("SEC", "XBRL frames: investments at fair value and at cost, as reported",
                   "https://www.sec.gov/search-filings/edgar-application-programming-interfaces")
CONVENTION = ("USD bn; mark = fair value / cost. Mix, top 10 and spread are shares or means by fair value over the schedule lines "
              "at the period end, without subtotals, derivatives and unfunded commitments")

ID, TYPE = "Investment, Identifier Axis", "Investment Type Axis"
FAIR, COST, PRINCIPAL = "Investment Owned, Fair Value", "Investment Owned, Cost", "Investment Owned, Balance, Principal Amount"
SPREAD, MATURITY, NAV_PCT = "Investment, Basis Spread, Variable Rate", "Investment Maturity Date", "Investment Owned, Net Assets, Percentage"
NEEDED = ("adsh", "cik", "name", "ddate", "qtrs", "form", "filed", "period", ID, TYPE, FAIR, COST, PRINCIPAL, SPREAD, MATURITY, NAV_PCT)

_FILE = re.compile(r"/files/datastandardsinnovation/data/(?:[\w-]+/)*(\d{4})_(0[1-9]|1[0-2])_bdc\.zip", re.ASCII)
_NEVER = re.compile(r"(?i)\bunfunded\b|\bundrawn\b|\bunused\b.*\bcommitment|\bforward\b.*\b(?:contract|currency)|"
                    r"\b(?:interest rate|total return|currency|credit default) swap")
_TOTAL = re.compile(r"(?i)\b(?:sub-?\s?)?total\b(?! return)")
_CASH = re.compile(r"(?i)cash equivalents?|money market|treasury (?:bill|fund|sweep|portfolio|obligation)|U\.?S\.? treasury|"
                   r"government (?:fund|portfolio|money)|cash management|liquidity fund|short[- ]term invest|liquid reserves")
_VENTURE = re.compile(r"(?i)\b(?:JV|joint venture|loan fund|SLF|SDLP|senior loan)\b")
_CHILD = re.compile(r"\s*[-|,–:]\s")
_FIRST = re.compile(r"(?i)\b(?:first|1st)[- ]lien|firstlien|\b1L\b|\bFLSD|unitranche|\bone stop\b")
_JUNIOR = re.compile(r"(?i)\b(?:second|2nd|third)[- ]lien|secondlien|\b2L\b|\bSLSD|subordinated|mezzanine|unsecured|\bjunior\b")
_EQUITY = re.compile(r"(?i)\b(?:equity|common|preferred|warrants?|units?|shares?|stock|membership|partnership|"
                     r"(?:LLC|LP|L\.P\.|member|limited partner) interests?|joint ventures?)\b")
_DEBT = re.compile(r"(?i)\b(?:debt|loans?|revolver|notes?|bonds?)\b")


def static_sources(name, params=None):
    return [SRC_SOI, SRC_FRAMES]


# ---------------------------------------------------------------- download
class _RangeFile(io.RawIOBase):
    """A read-only file over HTTP byte ranges, for zipfile. A server that ignores Range sends the file whole: used as it is."""

    def __init__(self, url):
        super().__init__()
        self.url, self.pos, self.whole = url, 0, None
        self.size = None
        first = self._get(0, 0)
        if self.whole is None and len(first) != 1:
            raise _unreadable()

    def _get(self, start, end):
        if self.whole is not None:
            return self.whole[start:end + 1]
        got: dict = {}
        body = C.fetch(self.url, ua=sec_events.SEC_UA, headers={"Range": f"bytes={start}-{end}"}, headers_out=got)
        m = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", str(got.get("content-range") or "").strip())
        if not m:
            self.whole, self.size = body, len(body)
            return body[start:end + 1]
        a, b, size = map(int, m.groups())
        if (a, b) != (start, end) or len(body) != end - start + 1 or self.size not in (None, size):
            raise _unreadable()                        # another part, or the file was replaced between two requests
        self.size = size
        return body

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=io.SEEK_SET):
        self.pos = max(0, offset + (0 if whence == io.SEEK_SET else self.pos if whence == io.SEEK_CUR else self.size))
        return self.pos

    def readinto(self, buf):
        n = min(len(buf), self.size - self.pos)
        if n <= 0:
            return 0
        data = self._get(self.pos, self.pos + n - 1)
        buf[:n] = data
        self.pos += n
        return n


def _unreadable():
    return C.CompositeError("SEC returned an unreadable BDC data set.", kind="upstream")


def file_urls(page):
    """The newest MONTHS monthly files the SEC lists, newest first (older quarterly files are named differently)."""
    urls = {}
    for href in re.findall(r"""(?i)href\s*=\s*['"]([^'"]+)['"]""", page or ""):
        url = urlsplit(urljoin(INDEX, href))
        m = _FILE.fullmatch(url.path)
        if m and url.scheme == "https" and url.netloc == "www.sec.gov":
            urls[m.groups()] = f"https://www.sec.gov{url.path}"
    if not urls:
        raise C.CompositeError("SEC lists no monthly BDC data set.", kind="upstream")
    return [urls[k] for k in sorted(urls, reverse=True)[:MONTHS]]


def read_zip(raw, best):
    """soi.tsv of one monthly file, streamed into `best` (cik -> the company's latest filing)."""
    try:
        with zipfile.ZipFile(raw) as z:
            info = next(i for i in z.infolist() if i.filename.rsplit("/", 1)[-1].lower() == "soi.tsv")
            if info.file_size > MEMBER_MAX:
                raise ValueError("soi.tsv is too long")
            with z.open(info) as f:
                read_soi(io.TextIOWrapper(f, encoding="utf-8", errors="replace", newline=""), best)
    except (StopIteration, ValueError, csv.Error, zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError) as e:
        raise _unreadable() from e


def read_soi(lines, best):
    """Rows of soi.tsv -> best[cik] = {key, name, form, lines, types}, for the filing with the latest (period, filing date)."""
    rows = csv.reader(lines, delimiter="\t")
    head = next(rows, [])
    if set(NEEDED) - set(head):
        raise ValueError("unexpected SEC columns")
    at = {c: head.index(c) for c in NEEDED}
    axes = [i for i, c in enumerate(head) if c.endswith(" Axis")]
    others = [i for i in axes if i != at[ID]]
    not_type = [i for i in axes if i != at[TYPE]]
    pick = [at[c] for c in NEEDED]
    for r in rows:
        if len(r) != len(head):
            continue
        adsh, cik, name, ddate, qtrs, form, filed, period, ident, kind, fair, cost, principal, spread, maturity, pct = (r[i] for i in pick)
        if not cik.isdigit() or not form.startswith(("10-Q", "10-K")) or not _date(period):
            continue
        key = (period, filed, adsh)
        got = best.get(cik)
        if got is None or key > got["key"]:
            got = best[cik] = {"key": key, "name": name, "form": form, "lines": [], "types": []}
        elif key != got["key"]:
            continue
        if ddate != period or qtrs != "0":
            continue
        fv, cv = C.num(fair), C.num(cost)
        if ident and fv is not None and cv is not None and not _NEVER.search(ident) and not any(r[i] for i in others):
            got["lines"].append((ident, fv, cv, C.num(principal), C.num(spread), _date(maturity), C.num(pct)))
        elif kind and fv is not None and not any(r[i] for i in not_type):
            got["types"].append((kind, fv))


def _date(s):
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        return None


# ---------------------------------------------------------------- one company
def _kinds(lines):
    """{kind: [line belongs to it, ...]}: rows filers tag like an investment that are not one of the company's own."""
    ids = [x[0] for x in lines]
    n = len(ids)
    parent = [False] * n
    order = sorted(range(n), key=ids.__getitem__)
    for a, b in zip(order, order[1:]):                 # "Software" before "Software - Acme Inc. - Term Loan": a heading's subtotal
        if ids[b].startswith(ids[a]) and _CHILD.match(ids[b][len(ids[a]):]):
            parent[a] = True
    tail = [i.rsplit("|", 1)[1] if i.count("|") else "" for i in ids]
    piped = sum(1 for i in ids if "|" in i) > 0.9 * n
    # percent of net assets: a joint venture's holdings are stated against the venture's net assets, not the company's
    implied = sorted((abs(x[1] / x[6]), abs(x[1])) for x in lines if x[6] and abs(x[6]) >= 0.002 and x[1])
    nav, half, run = None, sum(w for _, w in implied) / 2, 0.0
    for value, weight in implied if len(implied) > 10 else ():
        run += weight
        if run >= half:
            nav = value
            break
    kinds = {
        "subtotals": [bool(_TOTAL.search(i)) for i in ids],
        "headings": parent,
        "cash": [bool(_CASH.search(i)) for i in ids],
        # "Acme Corp. | Emerald JV LP" is the venture's loan; "Emerald JV LP | LP interest" is the company's stake in it
        "venture": [bool(_VENTURE.search(t)) and not (i.count("|") == 1 and _VENTURE.search(i.split("|")[0])) for i, t in zip(ids, tail)],
        "unstructured": [piped and "|" not in i for i in ids],
        "other_nav": [bool(nav and x[6]) and abs(abs(x[6]) - abs(x[1]) / nav) > max(0.0006, 0.1 * abs(x[1]) / nav) for x in lines],
    }
    return {k: v for k, v in kinds.items() if any(v)}


def reconcile(lines, fair, cost):
    """(lines of the company's own portfolio, worst relative gap to the reported totals): the fewest kinds of _kinds dropped that
    bring both sums to the reported ones, never more than needed."""
    best = (lines, _gap(lines, fair, cost), 0)
    kinds = _kinds(lines) if best[1] > 0.001 else {}
    for n in range(1, len(kinds) + 1):
        for combo in itertools.combinations(kinds, n):
            keep = [x for i, x in enumerate(lines) if not any(kinds[k][i] for k in combo)]
            gap = _gap(keep, fair, cost)
            if gap < best[1] - 0.001:
                best = (keep, gap, n)
    return best[:2]


def _gap(lines, fair, cost):
    return max(abs(sum(x[1] for x in lines) / fair - 1), abs(sum(x[2] for x in lines) / cost - 1))


def _class(text, owed=True):
    """first | junior | equity, or None: text naming both a loan and shares ("Preferred Freezer LLC - Term Loan") is equity only
    when nothing is owed on it."""
    if _FIRST.search(text):
        return "first"
    if _JUNIOR.search(text):
        return "junior"
    return "equity" if _EQUITY.search(text) and not (owed and _DEBT.search(text)) else None


def _mix(classed, total):
    """{class: percent of total} of (class or None, fair value) pairs, or None when they do not cover the total once."""
    out = Counter()
    for c, fair in classed:
        if c:
            out[c] += fair
    if not CLASSED <= sum(out.values()) / total <= 1.005 or min(out.values()) < 0:
        return None
    return {c: 100 * out[c] / total for c in ("first", "junior", "equity")}


def company_row(cik, filing, reported):
    """One table row, or None without a reported fair value and cost for the filing's period."""
    period, filed, adsh = filing["key"]
    fair, cost = reported.get("InvestmentOwnedAtFairValue"), reported.get("InvestmentOwnedAtCost")
    if not fair or not cost or fair <= 0 or cost <= 0:
        return None
    row = {"bdc": filing["name"], "period": period, "fair_value_bn": fair / 1e9, "cost_bn": cost / 1e9, "mark_pct": 100 * fair / cost,
           "unrealized_bn": (fair - cost) / 1e9, "first_lien_pct": None, "junior_pct": None, "equity_pct": None, "top10_pct": None,
           "spread_pct": None, "maturity_years": None, "due_3y_pct": None, "holdings": None, "schedule_pct": None,
           "form": filing["form"], "filed": filed, "cik": cik,
           "filing_url": f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{adsh.replace('-', '')}/{adsh}-index.htm"}
    lines, gap = reconcile(filing["lines"], fair, cost) if filing["lines"] else ([], 1.0)
    total = sum(x[1] for x in lines)
    row["schedule_pct"] = 100 * total / fair if lines else None
    if gap > RECONCILE or total <= 0:
        return row
    row["holdings"] = len(lines)
    row["top10_pct"] = 100 * sum(sorted((x[1] for x in lines), reverse=True)[:10]) / total
    # the lines' own words, else the filer's table by type, where one amount may be tagged under two names of a class
    mix = _mix([(_class(x[0], x[3]), x[1]) for x in lines], total) or _mix({(_class(k), f) for k, f in filing["types"]}, fair)
    if mix:
        row.update(first_lien_pct=mix["first"], junior_pct=mix["junior"], equity_pct=mix["equity"])
    # debt = lines with a principal amount; every line for the few filers that tag none
    debt = [x for x in lines if x[3]] or lines
    owed = sum(x[1] for x in debt)
    floating = [x for x in debt if x[4] is not None and -0.05 <= x[4] <= 0.25 and x[4] and x[1] > 0]
    weight = sum(x[1] for x in floating)
    if owed > 0 and weight >= SPREAD_COVER * owed:
        row["spread_pct"] = 100 * sum(x[4] * x[1] for x in floating) / weight
    end = dt.date.fromisoformat(period)
    dated = [((x[5] - end).days / 365.25, x[1]) for x in debt if x[5] and x[1] > 0]
    weight = sum(w for _, w in dated)
    if owed > 0 and weight >= CLASSED * owed:
        row["maturity_years"] = sum(max(0.0, y) * w for y, w in dated) / weight
        row["due_3y_pct"] = 100 * sum(w for y, w in dated if y <= 3) / weight
    return row


# ---------------------------------------------------------------- all companies
def quarter_of(period):
    """(year, quarter) of the XBRL frame that holds a balance at `period`: the nearest calendar quarter end."""
    d = dt.date.fromisoformat(period)
    ends = [(dt.date(y, 3 * q, 31 if q in (1, 4) else 30), (y, q)) for y in (d.year - 1, d.year, d.year + 1) for q in (1, 2, 3, 4)]
    return min(ends, key=lambda e: abs((e[0] - d).days))[1]


def _reported(filings):
    """{(cik, period): {tag: USD}} for the filings' own period ends."""
    quarters = Counter(quarter_of(f["key"][0]) for f in filings.values())
    out: dict = {}
    for y, q in [k for k, _ in quarters.most_common(FRAME_QUARTERS)]:
        for tag in ("InvestmentOwnedAtFairValue", "InvestmentOwnedAtCost"):
            try:
                got = C.fetch(FRAME.format(tag=tag, y=y, q=q), provider=sec_events.PROVIDER, parse="json", ua=sec_events.SEC_UA)
            except C.CompositeError as e:
                if getattr(e, "http_status", None) == 404:       # no filer reported that tag for the quarter yet
                    continue
                raise
            for x in (got.get("data") if isinstance(got, dict) else None) or []:
                v = C.num(x.get("val"))
                if v is not None:
                    out.setdefault((str(x.get("cik")), str(x.get("end"))), {})[tag] = v
    return out


def _drop_renamed(filings):
    """One entry per company: a successor registrant files under a new CIK, and both would count in the total for a while."""
    newest: dict = {}
    for cik, f in filings.items():
        name = re.sub(r"[^a-z0-9 ]", "", f["name"].lower())
        name = re.sub(r"(?: (?:inc|corp|corporation|llc|lp|ltd))+$", "", name.strip())
        if name not in newest or f["key"] > filings[newest[name]]["key"]:
            newest[name] = cik
    return {cik: filings[cik] for cik in newest.values()}


def _load():
    page = C.fetch(INDEX, provider=sec_events.PROVIDER, parse="text", ua=sec_events.SEC_UA)
    filings: dict = {}
    for url in file_urls(page):
        read_zip(io.BufferedReader(_RangeFile(url), BLOCK), filings)
    filings = _drop_renamed(filings)
    reported = _reported(filings)
    rows = [company_row(cik, f, reported.get((cik, f["key"][0]), {})) for cik, f in filings.items()]
    kept = [r for r in rows if r]
    if not kept:
        raise C.CompositeError("SEC's BDC data sets and reported totals share no filing.", kind="upstream")
    return {"rows": sorted(kept, key=lambda r: -r["fair_value_bn"]), "left_out": len(rows) - len(kept)}


def sector_row(rows):
    """Every company added up: sums of fair value and cost; mix, spread and maturity as means by fair value of the companies that
    show them."""
    fair, cost = sum(r["fair_value_bn"] for r in rows), sum(r["cost_bn"] for r in rows)
    out = dict.fromkeys(rows[0])
    out.update(bdc=f"All {len(rows)} BDCs", period=max(r["period"] for r in rows), fair_value_bn=fair, cost_bn=cost, mark_pct=100 * fair / cost,
               unrealized_bn=fair - cost)
    for k in ("first_lien_pct", "junior_pct", "equity_pct", "spread_pct", "maturity_years", "due_3y_pct"):
        got = [(r[k], r["fair_value_bn"]) for r in rows if r[k] is not None]
        out[k] = sum(v * w for v, w in got) / sum(w for _, w in got) if got else None
    return out


def bdc_soi(**_):
    """BDC portfolios at the latest filed quarter: fair value against cost, lien mix, concentration, spread and maturity."""
    got = C.cached_disk("credit_bdc_soi_v1", DISK_TTL, _load)
    rows = got["rows"]
    as_of = max(r["period"] for r in rows)
    typical = statistics.mode(r["period"] for r in rows)
    late = sum(r["period"] < typical for r in rows)
    shown = [r for r in rows if r["holdings"]]
    share = 100 * sum(r["fair_value_bn"] for r in shown) / sum(r["fair_value_bn"] for r in rows)
    notes = [
        f"Fair value, cost and the mark are the totals each BDC reports for its latest quarter ({typical} for most; {late} older). Filings "
        "arrive six weeks or more after the quarter ends and the SEC publishes them monthly, so these marks lag the market.",
        f"Mix, top 10, spread and maturity come from the tagged schedule and are shown for {len(shown)} BDCs ({share:.0f}% of fair value) "
        f"whose lines add up to the reported cost and fair value within {RECONCILE:.0%}; otherwise, or where a filer does not tag "
        "the field, they are blank.",
        "Top 10 counts schedule lines: two loans to one borrower are two lines. A BDC's stake in a joint venture is one line, not its "
        "loans. PIK interest and non-accrual status are not shown: filers tag them too differently to compare.",
    ]
    if got["left_out"]:
        notes.append(f"Left out for want of a reported cost and fair value total: {got['left_out']}.")
    return {"results": [sector_row(rows), *rows], "sources": [SRC_SOI, SRC_FRAMES], "as_of": as_of, "notes": notes, "currency": "USD",
            "convention": CONVENTION}
