"""/x/segments, /x/segment_chart: a company's revenue and profit by business segment, place and product over five fiscal years.

Source: the XBRL facts of the company's own yearly reports (10-K, 20-F, 40-F) on SEC EDGAR. A fact that belongs to a segment
names it on an axis (StatementBusinessSegmentsAxis, StatementGeographicalAxis, ProductOrServiceAxis and their IFRS twins).
Two files are read per report: <report>_htm.xml (every fact) and MetaLinks.json (the company's own names for its segments).

A report tags one breakdown several times: with and without sales between segments, with subtotals (Products beside iPhone and
Mac), and in constant currency. What is shown is the set of names that adds up to the revenue of the income statement: subtotals
are found by arithmetic over all years of the report and left out, and among several ways to tag a breakdown the one nearest to
the reported revenue is used. The rest up to that revenue is always a row of its own.

A report covers three years, so five years take three reports. Each year comes from the newest report that covers it. Reports
overlap: a segment continues into the older report only when both give the same figures for the years they share. After a
reorganisation the older figures stand in rows of their own and no growth is computed across the break.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import re
import xml.etree.ElementTree as ET
import zlib

import composite as C
from composite.equity import sec_events

YEARS = 5
REPORTS = 5                          # yearly reports read at most (three give five years)
FORMS = ("10-K", "10-KT", "20-F", "40-F")
VIEW_TTL = 6 * 3600
FILE_TTL = 400 * 86400               # a filed report does not change
MAX_BYTES = 120 * 1024 * 1024        # an unpacked file longer than this is not read (the largest banks file 15-40 MB)
PARSER = 1                           # part of the cache name: raise it when read_report changes what it returns
VARIANTS = 4
NEAR = 0.03                          # breakdowns that miss the reported revenue by less than this are as good as each other
SEARCH_MAX = 16                      # names a subset search takes (2^16 sums)
SAME = 0.005                         # two reports give the same figure for a year within this
GAP_MAX = {"segment": 0.40, "geography": 0.50, "product": 0.50}      # largest share of revenue outside the named rows
OVER_MAX = 0.005                     # places or products adding up to more than the revenue overlap: not used

BY = {"segment": "Segment", "geography": "Geography", "product": "Product"}
AXES = {"StatementBusinessSegmentsAxis": "segment", "SegmentsAxis": "segment",
        "StatementGeographicalAxis": "geography", "GeographicalAreasAxis": "geography",
        "ProductOrServiceAxis": "product", "ProductsAndServicesAxis": "product"}
NET_REVENUE = "RevenuesNetOfInterestExpense"         # a bank's top line; its Revenues tag, when used, is before interest expense
TOP_LINE = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractWithCustomerIncludingAssessedTax",
            "SalesRevenueNet", "Revenue", "RevenueFromContractsWithCustomers")
_REVENUE = re.compile(r"Revenue|Sales")
_NOT_REVENUE = re.compile(r"Cost|Deferred|Percent|Marketing|Tax(?!$)|Unearned|Gain|Proceeds|Remaining|Expense|Allowance|ProForma|Reserve|Liabilit|"
                          r"Receivable|Maturit|Recognized|Securities|Discontinued|Provision|Property|Business(?:Combination|Acquisition)")
_AGGREGATE = re.compile(r"^(?:Total)?(?:Reportable|Operating)Segments?(?:Aggregation\w*)?Member$")
PROFIT = {"OperatingIncomeLoss": "Operating income", "ProfitLossFromOperatingActivities": "Operating profit",
          "SegmentReportingInformationOperatingIncomeLoss": "Operating income",
          "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest": "Pre-tax income",
          "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments": "Pre-tax income",
          "IncomeLossFromContinuingOperationsBeforeIncomeTaxes": "Pre-tax income", "ProfitLossBeforeTax": "Pre-tax profit",
          "IncomeLossFromContinuingOperations": "Income from continuing operations", "NetIncomeLoss": "Net income", "ProfitLoss": "Net income",
          "GrossProfit": "Gross profit"}
COUNT_TAGS = ("NumberOfReportableSegments", "NumberOfOperatingSegments")

_X, _D = "{http://www.xbrl.org/2003/instance}", "{http://xbrl.org/2006/xbrldi}"
SRC = C.src("SEC EDGAR", "yearly reports (10-K, 20-F, 40-F): XBRL facts by segment, place and product", "https://www.sec.gov/edgar/search/")


def _bad(msg):
    return C.CompositeError(msg, kind="input", status=400)


# ---------------------------------------------------------------- one report: XBRL facts to breakdowns
def _get(url):
    """A file of a filing, asked for compressed: a large bank's facts are 15 MB, 0.5 MB on the wire."""
    body = C.fetch(url, provider=sec_events.PROVIDER, ua=sec_events.SEC_UA, headers={"Accept-Encoding": "gzip"})
    if body[:2] != b"\x1f\x8b":
        return body
    d = zlib.decompressobj(31)
    try:
        out = d.decompress(body, MAX_BYTES)
    except zlib.error as e:
        raise C.CompositeError("SEC returned an unreadable file.", kind="upstream") from e
    if d.unconsumed_tail or not d.eof:
        raise C.CompositeError("SEC returned a file that is cut short or too long.", kind="upstream")
    return out


def _local(name):
    return str(name or "").strip().rsplit("}", 1)[-1].rsplit(":", 1)[-1]


def _day(s):
    try:
        return dt.date.fromisoformat(str(s or "")[:10])
    except ValueError:
        return None


def _facts(xml):
    """(facts, other) of an XBRL instance. facts[tag][currency][rest][axis or None][member][end] = (rounding unit, value) of amounts
    over a fiscal year: axis is one of BY, rest the other dimensions. other[tag]: the first undimensioned figure or text of a tag."""
    ctx, unit, raw = {}, {}, []
    root = None
    try:
        for ev, el in ET.iterparse(_Bytes(xml), events=("start", "end")):
            if root is None:
                root = el
            if ev == "start":
                continue
            if el.tag == _X + "context":
                p = el.find(_X + "period")
                start, end = _day(p.findtext(_X + "startDate")), _day(p.findtext(_X + "endDate") or p.findtext(_X + "instant"))
                dims = {_local(m.get("dimension")): _local(m.text) for m in el.iter(_D + "explicitMember")}
                if not any(True for _ in el.iter(_D + "typedMember")):
                    ctx[el.get("id")] = (start, end, dims)
            elif el.tag == _X + "unit":
                m = el.findtext(_X + "measure") or ""
                if m.lower().startswith("iso4217:"):
                    unit[el.get("id")] = m[8:].upper()
            elif el.get("contextRef"):
                raw.append((_local(el.tag), el.get("contextRef"), el.get("unitRef"), el.get("decimals"), el.text))
            else:
                continue
            el.clear()
    except (ET.ParseError, AttributeError) as e:
        raise C.CompositeError("SEC returned an unreadable XBRL file.", kind="upstream") from e
    facts, other = {}, {}
    for tag, c, u, dec, text in raw:
        if c not in ctx or not text:
            continue
        start, end, dims = ctx[c]
        if not dims and tag not in other:
            other[tag] = text.strip()
        if u not in unit or not start or not end or not 349 <= (end - start).days <= 379:      # 52 or 53 weeks, a year
            continue
        v = C.num(text)
        if v is None:
            continue
        axes = [a for a in dims if a in AXES]
        if len(axes) > 1 or len(dims) > 3:
            continue
        axis, member = (AXES[axes[0]], dims[axes[0]]) if axes else (None, None)
        rest = tuple(sorted(f"{a}={m}" for a, m in dims.items() if a not in AXES))
        if axis is None and rest:
            continue
        step = 1.0 if dec in (None, "INF") or not re.fullmatch(r"-?\d{1,2}", dec) else 10.0 ** max(0, -int(dec))
        at = facts.setdefault(tag, {}).setdefault(unit[u], {}).setdefault(rest, {}).setdefault(axis, {}).setdefault(member, {})
        if end not in at or step < at[end][0]:           # the same amount also stands rounded in the text
            at[end] = (step, v)
    return facts, other


class _Bytes:
    """The minimal file object ET.iterparse reads."""

    def __init__(self, b):
        self.b, self.at = b, 0

    def read(self, n=-1):
        n = len(self.b) if n is None or n < 0 else n
        out = self.b[self.at:self.at + n]
        self.at += len(out)
        return out


def _sums(values):
    """Every subset sum of values, at the index whose bits are the subset."""
    out = [0.0]
    for v in values:
        out += [s + v for s in out]
    return out


def _add_up(members, target, years, tol, least=2):
    """The largest set of at least `least` members that adds up to target in every year, or None. members, target: {id: {year: value}}, {year: value}."""
    ids = list(members)
    if not years or len(ids) > SEARCH_MAX or (len(years) < 2 and len(ids) > 6):       # one year alone matches by chance
        return None
    best = None
    for mask, s in enumerate(_sums([members[i].get(years[0], 0.0) for i in ids])):
        n = mask.bit_count()
        if n < least or abs(s - target[years[0]]) > tol or (best and n <= len(best)):
            continue
        pick = [ids[k] for k in range(len(ids)) if mask >> k & 1]
        if all(abs(sum(members[i].get(y, 0.0) for i in pick) - target[y]) <= tol for y in years[1:]):
            best = pick
    return best


def leaves(members, total, tol):
    """The members that are no subtotal of others and do not overlap, as far as the figures show: [id, ...]."""
    ids = []
    for i, vals in members.items():                         # one amount tagged under two names
        if len(vals) < 2 or not any(members[j] == vals for j in ids):
            ids.append(i)
    if len(ids) <= SEARCH_MAX:
        for p in sorted(ids, key=lambda i: -max(members[i].values())):
            years = sorted(members[p], reverse=True)
            if len(years) > 1 and _add_up({i: members[i] for i in ids if i != p and all(0 <= members[i].get(y, 0.0) / (members[p][y] or 1.0) <= 1 for y in years)},
                                          members[p], years, tol):
                ids.remove(p)
    years = [y for y in sorted(total, reverse=True) if sum(y in members[i] for i in ids) >= 2]
    if any(sum(members[i].get(y, 0.0) for i in ids) > total[y] + tol for y in years):
        ids = _add_up({i: members[i] for i in ids}, total, years, tol) or ids
    return ids


def _name(member):
    """AmericasSegmentMember -> Americas: for a report without MetaLinks.json."""
    s = re.sub(r"(?:Segments?)?(?:Member)?$", "", member) or member
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", s).strip()


def _clean(text):
    """A taxonomy label as a row's name: without [Member] or Segment, plain spaces, no block capitals."""
    s = " ".join(html.unescape(str(text or "")).split())
    s = re.sub(r"(?i)\s*\[(?:member|domain)\]|\s*\(segment\)", "", s).strip()
    s = re.sub(r"(?i)^(?:segment reporting, )?(?:reconciling item, )?|\s+segments?$", "", s) or s
    return (s.title() if s.isupper() and (" " in s or len(s) > 7) else s)[:70]


def _labels(meta):
    """{member: the company's short name for it} of a filing's MetaLinks.json."""
    out = {}
    for inst in ((meta or {}).get("instance") or {}).values():
        for key, t in (inst.get("tag") or {}).items():
            if "_" not in key or not (key.endswith("Member") or key.startswith(("country_", "stpr_"))):
                continue
            role = next(iter((t.get("lang") or {}).values()), {}).get("role") or {}
            short, full = _clean(role.get("terseLabel")), _clean(role.get("label"))
            if short.isupper() and len(short) <= 5 and len(full) > len(short):      # IS -> Institutional Securities
                short = full
            if short or full:
                out[key.split("_", 1)[1]] = short or full
    return out


def _fiscal_year(end, focus):
    """The fiscal year a period belongs to: the report's own number for its year, else the calendar year most of it falls in."""
    if focus is not None and abs(focus - end.year) <= 1:
        return focus
    return (end - dt.timedelta(days=14)).year


def read_report(xml, meta=None):
    """The breakdowns of one yearly report: {"fy", "end", "ends", "currency", "total", "segments", "by": {kind: [variant, ...]}}, years as text (JSON).
    A variant is one way the report tags the breakdown, the one nearest to the reported revenue first."""
    facts, other = _facts(xml)
    plain = {}                                              # {currency: {tag: {end: (step, value)}}}: company totals
    for tag, by_ccy in facts.items():
        for ccy, rests in by_ccy.items():
            got = rests.get((), {}).get(None, {}).get(None)
            if got:
                plain.setdefault(ccy, {})[tag] = got
    lines = {c: _top_line(p) for c, p in plain.items()}
    lines = {c: v for c, v in lines.items() if v}
    empty = {"fy": None, "end": None, "currency": None, "total": {}, "ends": {}, "segments": None, "by": {}}
    if not lines:
        return empty
    ccy = max(lines, key=lambda c: len(lines[c]))           # a convenience translation covers the latest year only
    line = lines[ccy]
    end = max(line)
    focus = C.num(other.get("DocumentFiscalYearFocus"))
    main = _fiscal_year(end, int(focus) if focus else None)
    fy = {e: main - round((end - e).days / 365.25) for e in line}
    total = {fy[e]: v for e, (_, v) in line.items() if v > 0}
    names = _labels(meta)
    count = next((C.num(other[t]) for t in COUNT_TAGS if t in other), None)
    out = {"fy": main, "end": end.isoformat(), "ends": {str(fy[e]): e.isoformat() for e in line}, "currency": ccy,
           "total": {str(y): v for y, v in total.items()}, "segments": int(count) if count else None, "by": {}}
    for kind in BY:
        found = []
        for tag, by_ccy in facts.items():
            if not tag.startswith(NET_REVENUE) and tag not in TOP_LINE and (not _REVENUE.search(tag) or _NOT_REVENUE.search(tag)):
                continue
            for rest, axes in by_ccy.get(ccy, {}).items():
                got = _variant(kind, tag, rest, axes.get(kind) or {}, fy, total)
                if got:
                    found.append(got)
        for v in found:
            v["profit"] = _profit(v, facts, plain[ccy], ccy, fy) if kind == "segment" else None
        # nearly equal ways to tag the revenue: the one whose names also carry the profit, then the one nearest to the total
        found.sort(key=lambda v: (max(NEAR, round(abs(v["gap"]), 3)), -_covered(v), round(abs(v["gap"]), 3), -len(v["members"]), len(v["rest"]), v["tag"]))
        for v in found[:VARIANTS]:
            v["names"] = {m: names.get(m) or _name(m) for m in v["members"]}
            out["by"].setdefault(kind, []).append(v)
    return out


def _covered(variant):
    """Share of the names with a profit figure, 0 to 1."""
    return len((variant["profit"] or {}).get("members") or ()) / len(variant["members"])


def _top_line(plain):
    """{end: (step, value)}: the revenue line of the income statement."""
    if NET_REVENUE in plain:
        return plain[NET_REVENUE]
    out = {}
    for tag in TOP_LINE:
        for end, (step, v) in (plain.get(tag) or {}).items():
            if end not in out or v > out[end][1]:           # "from contracts with customers" is a part of Revenues where both are tagged
                out[end] = (step, v)
    return out


def _variant(kind, tag, rest, tagged, fy, total):
    members = {m: {fy[e]: v for e, (_, v) in at.items() if fy.get(e) in total} for m, at in tagged.items()}
    members = {m: v for m, v in members.items() if any(v.values()) and not _AGGREGATE.search(m)}
    if len(members) < 2:
        return None
    tol = 2.5 * max([1.0] + [step for at in tagged.values() for step, _ in at.values()])
    keep = leaves(members, total, tol)
    years = [y for y in total if sum(y in members[m] for m in keep) >= 2]
    if len(keep) < 2 or not years:
        return None
    last = max(years)
    gap = 1 - sum(members[m].get(last, 0.0) for m in keep) / total[last]
    known = tag.startswith(NET_REVENUE) or tag in TOP_LINE or tag == "RevenueForReportableSegments"
    if abs(gap) > (GAP_MAX[kind] if known else 0.05) or (kind != "segment" and gap < -OVER_MAX) or last != max(total):
        return None
    return {"tag": tag, "rest": list(rest), "gap": gap,
            "members": {m: {str(y): v for y, v in members[m].items() if y in years} for m in keep}}


def _profit(variant, facts, plain, ccy, fy):
    """The segments' profit measure: the first of PROFIT given for at least four in five of the segments, else the one given for most."""
    want, last, best = set(variant["members"]), max(y for v in variant["members"].values() for y in v), None
    for tag, label in PROFIT.items():
        if best and tag == "GrossProfit":                   # another kind of figure: only where no segment result is given
            break
        for rest, axes in facts.get(tag, {}).get(ccy, {}).items():
            got = {m: {str(fy[e]): v for e, (_, v) in at.items() if e in fy} for m, at in (axes.get("segment") or {}).items() if m in want}
            rank = (sum(last in v for v in got.values()), list(rest) == variant["rest"], -len(rest))
            if rank[0] >= max(2, len(want) / 2) and (best is None or rank > best[0]):
                best = (rank, {"tag": tag, "label": label, "members": _fill(got, facts[tag][ccy], want, fy),
                               "total": {str(fy[e]): v for e, (_, v) in (plain.get(tag) or {}).items() if e in fy}})
        if best and best[0][0] >= 0.8 * len(want):
            break
    return best[1] if best else None


def _fill(got, rests, want, fy):
    """Segments a report tags apart from the others (Alphabet's Other Bets, without the "operating segments" mark), added to them."""
    out = dict(got)
    for m in want - set(out):
        for rest in ((), ("ConsolidationItemsAxis=OperatingSegmentsMember",)):
            at = (rests.get(rest, {}).get("segment") or {}).get(m)
            if at:
                out[m] = {str(fy[e]): v for e, (_, v) in at.items() if e in fy}
                break
    return out


# ---------------------------------------------------------------- the company's reports
def _reports(cik, sub):
    """The newest yearly reports: [(form, accession, filed, primary document or None)], newest first, amendments left out."""
    r = ((sub or {}).get("filings") or {}).get("recent") or {}
    n = len(r.get("form") or [])
    col = lambda k: list(r.get(k) or []) + [None] * n  # noqa: E731
    out = [(f, a, filed, doc) for f, a, filed, doc in zip(r.get("form") or [], col("accessionNumber"), col("filingDate"), col("primaryDocument")) if f in FORMS and a]
    if len(out) < REPORTS and ((sub or {}).get("filings") or {}).get("files"):
        # a bank files thousands of notes a year: its older reports have left the recent list. The history of one balance names them all
        for tax in ("us-gaap", "ifrs-full"):
            try:
                got = C.fetch(f"https://data.sec.gov/api/xbrl/companyconcept/CIK{cik}/{tax}/Assets.json", provider=sec_events.PROVIDER, parse="json", ua=sec_events.SEC_UA)
            except C.CompositeError as e:
                if getattr(e, "http_status", None) != 404:
                    raise
                continue
            have = {a for _, a, _, _ in out}
            for rows in ((got or {}).get("units") or {}).values():
                for x in rows:
                    if x.get("form") in FORMS and x.get("accn") and x["accn"] not in have:
                        have.add(x["accn"])
                        out.append((x["form"], x["accn"], x.get("filed"), None))
            break
    out.sort(key=lambda x: (str(x[2] or ""), x[1]), reverse=True)
    return out[:REPORTS]


def _read(cik, report):
    """read_report of one filing, kept on disk."""
    form, acc, filed, doc = report
    base = f"{sec_events.ARCHIVES}/data/{int(cik)}/{acc.replace('-', '')}"

    def run():
        xml = None
        if doc and doc.lower().endswith((".htm", ".html")):
            xml = _maybe(f"{base}/{doc.rsplit('.', 1)[0].rsplit('/', 1)[-1]}_htm.xml")
        if xml is None:
            listing = C.fetch(f"{base}/index.json", provider=sec_events.PROVIDER, parse="json", ua=sec_events.SEC_UA) or {}
            files = [str(i.get("name") or "") for i in ((listing.get("directory") or {}).get("item") or [])]
            name = next((f for f in files if f.endswith("_htm.xml")), None)
            if not name:                                   # filed before the facts were part of the document (2019-2021)
                return {"fy": None, "by": {}, "total": {}}
            xml = _get(f"{base}/{name}")
        raw = _maybe(f"{base}/MetaLinks.json")
        try:
            meta = json.loads(raw) if raw else None
        except ValueError:
            meta = None
        return read_report(xml, meta)
    got = C.cache(("sec_segments", acc, PARSER), FILE_TTL, run, disk=f"secseg{PARSER}_{acc}")
    return dict(got, form=form, acc=acc, filed=filed, url=sec_events.filing_url(cik, acc))


def _maybe(url):
    try:
        return _get(url)
    except C.CompositeError as e:
        if getattr(e, "http_status", None) in (403, 404):
            return None
        raise


def load(sym):
    """The reports that cover the company's latest YEARS fiscal years, newest first: [read_report answer + form, acc, filed, url]."""
    cik = sec_events.cik_for(sym)
    if not cik:
        raise C.CompositeError(f"{sym} is not in SEC EDGAR's company ticker list.", kind="not_covered")
    sub = C.cached_disk(f"sec_submissions_{cik}", 6 * 3600, lambda: sec_events._get(sec_events.SUBMISSIONS.format(cik=cik), parse="json"))
    todo = _reports(cik, sub)
    if not todo:
        raise C.CompositeError(f"{sym} has filed no yearly report (10-K, 20-F or 40-F) with the SEC.", kind="not_covered")
    out, years = [], set()
    first = 3
    with C.cf.ThreadPoolExecutor(max_workers=3) as ex:
        got = [ex.submit(_read, cik, r) for r in todo[:first]]
        for i, r in enumerate(todo):
            if len(years) >= YEARS:
                break
            try:
                rep = got[i].result() if i < first else _read(cik, r)
            except C.CompositeError as e:
                if i == 0:
                    raise
                C.partial_from(e, f"the {r[0]} filed on {r[2]}")
                break                                       # older reports could not be tied to the newer one across a gap
            if rep.get("total"):
                out.append(rep)
                years |= set(rep["total"])
            elif i == 0:
                raise C.CompositeError(f"The latest {r[0]} of {sym} tags no yearly revenue.", kind="not_covered")
    return out


# ---------------------------------------------------------------- five years out of several reports
def _close(a, b):
    return abs(a - b) <= max(SAME * max(abs(a), abs(b)), 0.0)


def _match(rows, variant, old_years):
    """{member of the older report: row it continues}: the same name, or the same label, with the same revenue in every year both give."""
    out = {}
    for m, vals in variant["members"].items():
        label = variant["names"][m].casefold()
        for r in rows:
            if r["id"] != m and r["label"].casefold() != label:
                continue
            both = [y for y in vals if y in r["revenue"] and y not in old_years]
            if both and all(_close(vals[y], r["revenue"][y]) for y in both) and id(r) not in {id(x) for x in out.values()}:
                out[m] = r
                break
    return out


def join(reports, kind):
    """{"rows", "total", "profit_total", "profit_label", "used", "breaks", "profit_breaks"} of a breakdown over the latest years, or None when the
    newest report does not give it. rows: [{"id", "label", "revenue": {year: v}, "profit": {year: v}, "until": newest year of an old basis or None}]."""
    if not reports or not reports[0]["by"].get(kind):
        return None
    top = max(int(y) for y in reports[0]["total"])
    wanted = [str(y) for y in range(top, top - YEARS, -1)]
    rows, total, ptotal, used, breaks, pbreaks = [], {}, {}, [], [], []
    ccy, plabel = reports[0]["currency"], None
    for rep in reports:
        if rep["currency"] != ccy:
            breaks.append(f"reports before fiscal {max(total, default='')} are in {rep['currency']} and left out")
            break
        variants = rep["by"].get(kind) or []
        new = [y for y in wanted if y in rep["total"] and y not in total]
        if not new:
            continue
        if not variants:
            breaks.append(f"the report for fiscal {rep['fy']} gives no such breakdown that ties to its revenue, so FY{new[0]} and earlier are missing")
            break
        links = [_match(rows, v, new) for v in variants]
        k = max(range(len(variants)), key=lambda i: (len(links[i]), -i)) if rows else 0
        v, link = variants[k], links[k]
        new = [y for y in new if sum(y in m for m in v["members"].values()) >= 2]
        if not new:
            continue
        p = v.get("profit") or {}
        if not rows:
            plabel = p.get("label")
        broken = bool(rows) and len(link) < len(v["members"])
        for m, vals in v["members"].items():
            row = link.get(m)
            if row is None:
                row = {"id": m, "label": v["names"][m], "revenue": {}, "profit": {}, "until": new[0] if rows and broken else None}
                rows.append(row)
                fresh = True
            else:
                fresh = False
            got = (p.get("members") or {}).get(m) or {}
            both = [y for y in got if y in row["profit"] and y not in new]
            same = p.get("label") == plabel and (fresh or (both and all(_close(got[y], row["profit"][y]) for y in both)))
            for y in new:
                if y in vals:
                    row["revenue"][y] = vals[y]
                if y in got and same:
                    row["profit"][y] = got[y]
            if plabel and got and not same and new[0] not in pbreaks:
                pbreaks.append(new[0])
        if broken:
            breaks.append(new[0])
        for y in new:
            total[y] = rep["total"][y]
            if p.get("label") == plabel and y in (p.get("total") or {}):
                ptotal[y] = p["total"][y]
        used.append(rep)
    rows = [r for r in rows if r["revenue"]]
    return {"rows": rows, "total": total, "profit_total": ptotal, "profit_label": plabel, "used": used, "breaks": breaks, "profit_breaks": pbreaks,
            "years": sorted(total, reverse=True), "currency": ccy}


def _data(sym, by):
    reports = load(sym)
    got = join(reports, by)
    if got is None:
        newest = reports[0]
        have = [BY[k] for k in BY if newest["by"].get(k)]
        why = f"The {newest['form']} of {sym} for fiscal {newest['fy']} "
        if by == "segment" and newest.get("segments") == 1:
            why += "reports one segment"
        else:
            why += f"gives no revenue by {BY[by].lower()} that ties to its total"
        raise C.CompositeError(why + (f". Available: {', '.join(have)}." if have else "."), kind="not_covered")
    got["ends"] = {y: next(r["ends"][y] for r in got["used"] if y in r["ends"]) for y in got["years"]}
    got["sources"] = [C.src("SEC EDGAR", f"{sym} {r['form']} for fiscal {r['fy']}, filed {r['filed']}: XBRL facts", r["url"]) for r in got["used"]]
    return got


def _params(symbol, by):
    sym = (C._syms(symbol, 1) or [""])[0]
    if not sym:
        raise _bad("Enter a ticker (U.S. SEC filer).")
    by = str(by or "segment").strip().lower()
    if by not in BY:
        raise _bad(f"Choose a breakdown: {', '.join(BY)}.")
    C.us_only(sym, "SEC EDGAR")
    return sym, by


def _segments(sym, by):
    return C.cache(("segments", sym, by), VIEW_TTL, lambda: _data(sym, by))


# ---------------------------------------------------------------- views
def _label(row):
    return row["label"] + (f" (as reported to FY{row['until']})" if row["until"] else "")


def _notes(d, by):
    out = []
    years = [b for b in d["breaks"] if b.isdigit()]
    if years:
        out.append(f"FY{years[0]} and earlier come from an older report that breaks the revenue down another way (segments reorganised or figures "
                   "restated). They stand in rows of their own and do not compare with the rows above.")
    out += [b[0].upper() + b[1:] + "." for b in d["breaks"] if not b.isdigit()]
    if d["profit_breaks"]:
        out.append(f"Segment profit before FY{int(d['profit_breaks'][0]) + 1} was restated or measured another way and is left blank.")
    if by == "segment" and not d["profit_label"]:
        out.append("The company tags no segment profit under a standard name.")
    return out


def _convention(d, by, chart=False):
    text = f"{d['currency']} mn, fiscal years, as filed. Each year is from the newest yearly report that covers it. "
    text += ("The rest up to the company's total (sales between segments, corporate items) is not drawn" if chart else
             "Other = the company's revenue minus the rows shown (sales between segments, corporate items)")
    if by == "segment" and d["profit_label"]:
        text += f". {d['profit_label']} as the company measures its segments; margin = {d['profit_label'].lower()} / the revenue shown"
    return text


def segments(symbol="AAPL", by="segment", **_):
    """Revenue, share of revenue, profit and margin of a company's segments, places or products, by fiscal year."""
    sym, by = _params(symbol, by)
    d = _segments(sym, by)
    years, ccy = d["years"], d["currency"]
    money = {"formatterFn": None, "decimalPlaces": 0, "suffix": None}
    pct = {"formatterFn": "normalizedPercent", "decimalPlaces": 1}
    pp = {"formatterFn": None, "decimalPlaces": 1, "suffix": " pp"}
    out = []

    def line(name, measure, vals, share=False, em=None):
        """vals: {year: value}. Growth only between two neighbouring years of the row."""
        v = [vals.get(y) for y in years]
        now, was = v[0], v[1] if len(v) > 1 and int(years[0]) - int(years[1]) == 1 else None
        if now is None or was is None:
            chg = None
        elif share:
            chg = 100 * (now - was)
        else:
            chg = now / was - 1 if now > 0 and was > 0 else None
        row = {"segment": name, "measure": measure, "unit": "fraction" if share else f"{ccy} mn", "yoy": chg,
               **{f"FY{y}": x if share or x is None else x / 1e6 for y, x in zip(years, v)},
               "_fmt": {**{f"FY{y}": pct if share else money for y in years}, "yoy": pp if share else pct}}
        if em:
            row["_em"] = em
        out.append(row)

    def rest(key, total):
        """What the rows leave of the company's figure; {} when nothing but rounding is left."""
        left = {y: total[y] - sum(r[key].get(y, 0.0) for r in d["rows"]) for y in years if y in total and any(y in r[key] for r in d["rows"])}
        return left if any(abs(v) > 5e-4 * abs(total[y]) for y, v in left.items()) else {}

    out.append({"_section": "Revenue"})
    for r in d["rows"]:
        line(_label(r), "revenue", r["revenue"])
    other = rest("revenue", d["total"])
    if other:
        line("Other and eliminations", "revenue", other)
    line("Total revenue", "revenue", d["total"], em="tot")
    out.append({"_section": "Share of revenue"})
    for r in d["rows"]:
        line(_label(r), "share", {y: v / d["total"][y] for y, v in r["revenue"].items()}, share=True)
    if any(r["profit"] for r in d["rows"]):
        out.append({"_section": d["profit_label"]})
        for r in d["rows"]:
            if r["profit"]:
                line(_label(r), "profit", r["profit"])
        corp = rest("profit", d["profit_total"])
        if corp:
            line("Corporate and other", "profit", corp)
        if d["profit_total"]:
            line(f"Total {d['profit_label'].lower()}", "profit", d["profit_total"], em="tot")
        margins = [(r, {y: v / r["revenue"][y] for y, v in r["profit"].items() if (r["revenue"].get(y) or 0) > 0}) for r in d["rows"]]
        if any(m for _, m in margins):
            out.append({"_section": f"{d['profit_label']} margin"})
            for r, m in margins:
                if m:
                    line(_label(r), "margin", m, share=True)
    res = {"results": out, "sources": d["sources"], "as_of": d["ends"][years[0]], "currency": ccy, "by": by,
           "profit_measure": d["profit_label"] if by == "segment" else None, "fiscal_years": {f"FY{y}": d["ends"][y] for y in years},
           "convention": _convention(d, by)}
    notes = _notes(d, by)
    if notes:
        res["notes"] = notes
    return res


MEASURES = {"revenue": "Revenue", "share": "Share of revenue", "profit": "Segment profit", "margin": "Segment margin"}


def segment_chart(symbol="AAPL", by="segment", measure="revenue", **_):
    """The same breakdown as bars by fiscal year: revenue, share of revenue, segment profit, or segment margin as lines."""
    sym, by = _params(symbol, by)
    measure = str(measure or "revenue").strip().lower()
    if measure not in MEASURES:
        raise _bad(f"Choose a measure: {', '.join(MEASURES)}.")
    if by != "segment" and measure in ("profit", "margin"):
        raise _bad(f"Companies report profit by segment only. Choose revenue or share of revenue for {BY[by].lower()}.")
    d = _segments(sym, by)
    years = d["years"][::-1]
    if measure in ("profit", "margin") and not any(r["profit"] for r in d["rows"]):
        raise C.CompositeError(f"{sym} tags no segment profit under a standard name.", kind="not_covered")
    share = measure in ("share", "margin")
    x = [f"FY{y}" for y in years]
    traces, results = [], []
    for i, r in enumerate(d["rows"]):
        if measure == "revenue":
            y = [r["revenue"].get(k) for k in years]
        elif measure == "share":
            y = [r["revenue"][k] / d["total"][k] if k in r["revenue"] else None for k in years]
        elif measure == "profit":
            y = [r["profit"].get(k) for k in years]
        else:
            y = [r["profit"][k] / r["revenue"][k] if k in r["profit"] and (r["revenue"].get(k) or 0) > 0 else None for k in years]
        if all(v is None for v in y):
            continue
        y = [v if share or v is None else v / 1e6 for v in y]
        color = C.PALETTE[i % len(C.PALETTE)]
        t = {"name": _label(r), "x": x, "y": y, "hovertemplate": ("%{y:.1%}" if share else "%{y:,.0f} " + d["currency"] + " mn") + "<extra>%{fullData.name}</extra>"}
        t.update({"type": "scatter", "mode": "lines+markers", "connectgaps": False, "line": {"color": color, "width": 2}} if measure == "margin"
                 else {"type": "bar", "marker": {"color": color}})
        traces.append(t)
        results += [{"date": d["ends"][k], "fiscal_year": f"FY{k}", "segment": _label(r), "value": v, "unit": "fraction" if share else f"{d['currency']} mn"}
                    for k, v in zip(years, y) if v is not None]
    layout = C._layout(True, barmode="relative")
    layout["xaxis"].update(type="category", categoryorder="array", categoryarray=x)
    layout["yaxis"].update(**({"tickformat": ".0%"} if share else {"title": {"text": f"{d['currency']} mn"}, "separatethousands": True}))
    title = d["profit_label"] if measure == "profit" else f"{d['profit_label']} margin" if measure == "margin" else MEASURES[measure]
    res = {"data": traces, "layout": layout, "results": results, "sources": d["sources"], "as_of": d["ends"][years[-1]], "currency": d["currency"],
           "by": by, "measure": measure, "convention": f"{title} by {BY[by].lower()}. " + _convention(d, by, chart=True)}
    notes = _notes(d, by)
    if notes:
        res["notes"] = notes
    return res


def static_sources(name=None, params=None):
    return [SRC]
