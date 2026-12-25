"""Revenue by segment, place and product (composite/equity/segments.py), offline. Every expected figure is worked by hand, in USD mn:

AAA, fiscal years ending on the last Saturday of September. Its 10-K for 2026 covers 2026-2024, the one for 2024 covers 2024-2022:
                    2026  2025  2024  2023  2022
  Americas           100    90    80    70    60      share 2026: 100 / 170; growth 100 / 90 - 1; profit 40, 27, 32, 21, 18
  Europe              60    50    40    35    30      profit 15, 10, 8, 7, 6
  Revenue            170   148   125   109    92      other: 170 - 160 = 10, 148 - 140 = 8, 5, 4, 2
  Operating income    50    33    36    25    21      corporate: 50 - 55 = -5, 33 - 37 = -4, -4, -3, -3
  The report also tags Americas and Europe with sales between segments (120 + 80 = 200, farther from 170 than 160 is: not used as revenue) and a quarter.
  A margin divides by those: Americas 2026 40 / 120, 2025 27 / 110. The 10-K for 2024 does not tag them: no margin for 2023 and 2022.
  Products: Phones 90 + Computers 30 = Goods 120 (a subtotal, left out), Services 50; 120 + 50 = 170.
BBB: the 10-K for 2026 shows East 70 / West 30 of 2024 and the 10-K for 2024 had East 60 / West 40: the older years stand apart.
CCC: one segment only. DDD: yearly report of 2024 gives no segments, so 2023 and 2022 are missing.
GGG: the 10-K for 2024 prints fiscal year 2023 and leaves Bank out: North 2023 60, 2022 50 of 100 and 90. Bank's 30 stands in Other, and its profit is not called corporate.
HHH: Brand 80 = North 50 + South 30, which carry the profit; Shop 20. North sells another 10 inside the company: margin 12 / 60.
JJJ: two segments under heading A and one under heading B: 45 + 22 + 33 = 100. KKK: a holding company whose older reports are under another number.
"""

import json

from _common import check, check_as_of, done, refused

import composite as C
from _fixtures import no_retry_delays, serve
from composite.equity import segments as S

SEG, PROD, GEO = "us-gaap:StatementBusinessSegmentsAxis", "srt:ProductOrServiceAxis", "srt:StatementGeographicalAxis"
CONS = ("srt:ConsolidationItemsAxis", "us-gaap:OperatingSegmentsMember")
REV, OP = "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax", "us-gaap:OperatingIncomeLoss"
ENDS = {2026: ("2025-09-28", "2026-09-26"), 2025: ("2024-09-29", "2025-09-27"), 2024: ("2023-10-01", "2024-09-28"),
        2023: ("2022-09-25", "2023-09-30"), 2022: ("2021-09-26", "2022-09-24")}


def near(a, b, tol=1e-9):
    return a is not None and b is not None and abs(a - b) <= tol


def instance(focus, facts, plain=()):
    """An XBRL instance. facts: (tag, [(axis, member), ...], {fiscal year or (start, end): USD mn}[, decimals]); plain: (tag, text)."""
    ctx, body, seen = [], [], {}
    for tag, dims, vals, *dec in facts:
        for when, v in vals.items():
            start, end = ENDS.get(when, when)
            key = (start, end, tuple(dims))
            if key not in seen:
                seen[key] = f"c{len(seen)}"
                seg = "".join(f'<xbrldi:explicitMember dimension="{a}">{m}</xbrldi:explicitMember>' for a, m in dims)
                ctx.append(f'<context id="{seen[key]}"><entity><identifier scheme="x">1</identifier>{f"<segment>{seg}</segment>" if seg else ""}</entity>'
                           f"<period><startDate>{start}</startDate><endDate>{end}</endDate></period></context>")
            body.append(f'<{tag} contextRef="{seen[key]}" unitRef="usd" decimals="{dec[0] if dec else -6}">{round(v * 1e6)}</{tag}>')
    ctx.append(f'<context id="doc"><entity><identifier scheme="x">1</identifier></entity><period><startDate>{ENDS[focus][0]}</startDate>'
               f"<endDate>{ENDS[focus][1]}</endDate></period></context>")
    body += [f'<{t} contextRef="doc">{v}</{t}>' for t, v in (("dei:DocumentFiscalYearFocus", focus), *plain)]
    return ('<?xml version="1.0"?><xbrl xmlns="http://www.xbrl.org/2003/instance" xmlns:xbrldi="http://xbrl.org/2006/xbrldi" xmlns:us-gaap="g" xmlns:srt="s" '
            f'xmlns:dei="d" xmlns:aaa="a" xmlns:country="c">{"".join(ctx)}<unit id="usd"><measure>iso4217:USD</measure></unit>{"".join(body)}</xbrl>')


def yr(first, *vals):
    return {first - i: v for i, v in enumerate(vals)}


AM, EU = "aaa:AmericasSegmentMember", "aaa:EuropeSegmentMember"
AAA26 = instance(2026, [
    (REV, [], yr(2026, 170, 148, 125)),
    (REV, [], {("2026-06-28", "2026-09-26"): 44}),                                     # a quarter
    (REV, [(SEG, AM), CONS], yr(2026, 100, 90, 80)), (REV, [(SEG, EU), CONS], yr(2026, 60, 50, 40)),
    (REV, [(SEG, AM), CONS], {2026: 100.4}, -5), (REV, [(SEG, AM), CONS], {2026: 100}, -3),   # the finest rounding is used
    ("us-gaap:Revenues", [(SEG, AM)], yr(2026, 120, 110, 100)), ("us-gaap:Revenues", [(SEG, EU)], yr(2026, 80, 70, 60)),   # with internal sales
    (OP, [], yr(2026, 50, 33, 36)), (OP, [(SEG, AM), CONS], yr(2026, 40, 27, 32)), (OP, [(SEG, EU), CONS], yr(2026, 15, 10, 8)),
    (REV, [(PROD, "aaa:PhonesMember")], yr(2026, 90, 80, 60)), (REV, [(PROD, "aaa:ComputersMember")], yr(2026, 30, 28, 30)),
    (REV, [(PROD, "us-gaap:ProductMember")], yr(2026, 120, 108, 90)), (REV, [(PROD, "us-gaap:ServiceMember")], yr(2026, 50, 40, 35)),
    (REV, [(GEO, "country:US")], yr(2026, 95, 85, 75)), (REV, [(SEG, AM), (GEO, "country:US")], yr(2026, 9, 9, 9)),       # two axes: not a segment
])
AAA24 = instance(2024, [
    (REV, [], yr(2024, 125, 109, 92)), (OP, [], yr(2024, 36, 25, 21)),
    (REV, [(SEG, AM), CONS], yr(2024, 80, 70, 60)), (REV, [(SEG, EU), CONS], yr(2024, 40, 35, 30)),
    (OP, [(SEG, AM), CONS], yr(2024, 32, 21, 18)), (OP, [(SEG, EU), CONS], yr(2024, 8, 7, 6)),
])
META = {"instance": {"a.htm": {"tag": {
    "aaa_AmericasSegmentMember": {"lang": {"en-us": {"role": {"terseLabel": "Americas Segment", "label": "Americas Segment [Member]"}}}},
    "us-gaap_ServiceMember": {"lang": {"en-us": {"role": {"terseLabel": "Services &amp; Support"}}}}}}}}
EA, WE = "aaa:EastMember", "aaa:WestMember"
BBB26 = instance(2026, [(REV, [], yr(2026, 120, 110, 100)), (REV, [(SEG, EA)], yr(2026, 80, 75, 70)), (REV, [(SEG, WE)], yr(2026, 40, 35, 30))])
BBB24 = instance(2024, [(REV, [], yr(2024, 100, 90, 80)), (REV, [(SEG, EA)], yr(2024, 60, 54, 48)), (REV, [(SEG, WE)], yr(2024, 40, 36, 32))])
CCC25 = instance(2025, [(REV, [], yr(2025, 100, 90, 80)), (REV, [(GEO, "country:US")], yr(2025, 70, 60, 50)), (REV, [(GEO, "country:CA")], yr(2025, 30, 30, 30))],
                 plain=[("us-gaap:NumberOfReportableSegments", 1)])
DDD24 = instance(2024, [(REV, [], yr(2024, 100, 90, 80))])


# (tag, segment figures of 2024-2022 by name) of GGG; its own number for the year ending in September 2024 is 2023
NO, BA = "aaa:NorthMember", "aaa:BankMember"
GGG26 = instance(2026, [(REV, [], yr(2026, 120, 110, 104)), (OP, [], yr(2026, 26, 24, 22)), (REV, [(SEG, NO)], yr(2026, 80, 75, 70)), (REV, [(SEG, BA)], yr(2026, 20, 18, 16)),
                        (REV, [(SEG, EA)], yr(2026, 20, 17, 18)), (OP, [(SEG, NO)], yr(2026, 16, 15, 14)), (OP, [(SEG, BA)], yr(2026, 6, 5, 4)), (OP, [(SEG, EA)], yr(2026, 5, 5, 5))])
GGG24 = instance(2024, [(REV, [], yr(2024, 104, 100, 90)), (OP, [], yr(2024, 22, 20, 18)), (REV, [(SEG, NO)], yr(2024, 70, 60, 50)), (REV, [(SEG, EA)], yr(2024, 18, 10, 10)),
                        (OP, [(SEG, NO)], yr(2024, 14, 12, 10)), (OP, [(SEG, EA)], yr(2024, 5, 3, 3))]).replace("DocumentFiscalYearFocus contextRef=\"doc\">2024", "DocumentFiscalYearFocus contextRef=\"doc\">2023")
BR, SO, SH, PART = "aaa:BrandMember", "aaa:SouthMember", "aaa:ShopMember", "us-gaap:SubsegmentsAxis"
INSIDE = ("srt:ConsolidationItemsAxis", "us-gaap:IntersegmentEliminationMember")
EBIT = "aaa:EarningsBeforeInterestAndTaxes"
HHH26 = instance(2026, [(REV, [], yr(2026, 100, 90)), (REV, [(SEG, BR)], yr(2026, 80, 72)), (REV, [(SEG, SH)], yr(2026, 20, 18)),
                        (REV, [(SEG, BR), (PART, NO)], yr(2026, 50, 45)), (REV, [(SEG, BR), (PART, SO)], yr(2026, 30, 27)),
                        ("us-gaap:Revenues", [(SEG, BR), (PART, NO), INSIDE], yr(2026, -10, -9)),
                        (EBIT, [(SEG, BR), (PART, NO)], yr(2026, 12, 9)), (EBIT, [(SEG, BR), (PART, SO)], yr(2026, 6, 5)), (EBIT, [(SEG, SH)], yr(2026, -30, 2)), (EBIT, [(SEG, BR)], yr(2026, 9, 8)),
                        ("us-gaap:DecreaseInTransactionPriceAllocatedToPerformanceObligationThroughRecognitionOfRevenue", [(PROD, "aaa:PhonesMember")], yr(2026, 60, 50)),
                        ("us-gaap:DecreaseInTransactionPriceAllocatedToPerformanceObligationThroughRecognitionOfRevenue", [(PROD, "aaa:ComputersMember")], yr(2026, 40, 40))])
UNIT = lambda m: ("us-gaap:BusinessUnitAxis", m)  # noqa: E731
JJJ26 = instance(2026, [(REV, [], yr(2026, 100, 90)), (REV, [(SEG, NO), UNIT("aaa:A")], yr(2026, 45, 41)), (REV, [(SEG, SO), UNIT("aaa:A")], yr(2026, 22, 19)),
                        (REV, [(SEG, SH), UNIT("aaa:B")], yr(2026, 33, 30))])
# LLL: single-segment filer whose regional breakdown is tagged on two axes (ProductOrServiceAxis + StatementGeographicalAxis, like NFLX)
STREAM = (PROD, "aaa:StreamingMember")
LLL25 = instance(2025, [(REV, [], yr(2025, 100, 80, 60)), (REV, [STREAM], yr(2025, 100, 80, 60)),
                        (REV, [STREAM, (GEO, "aaa:UCANMember")], yr(2025, 48, 39, 29)),
                        (REV, [STREAM, (GEO, "aaa:EMEAMember")], yr(2025, 29, 23, 17)),
                        (REV, [STREAM, (GEO, "aaa:LATAMMember")], yr(2025, 12, 10, 8)),
                        (REV, [STREAM, (GEO, "aaa:APACMember")], yr(2025, 11, 8, 6))],
                 plain=[("us-gaap:NumberOfReportableSegments", 1)])


def subs(*reports):
    """Submissions: (accession, form, filed, document), an amendment and a quarterly report among them."""
    rows = [("0000000009-26-000099", "10-K/A", "2026-12-01", "x.htm"), ("0000000009-26-000098", "10-Q", "2026-08-01", "q.htm"), *reports]
    return {"filings": {"recent": {"accessionNumber": [r[0] for r in rows], "form": [r[1] for r in rows], "filingDate": [r[2] for r in rows],
                                   "primaryDocument": [r[3] for r in rows]}, "files": []}}


asked = []


def note(payload):
    def answer(url):
        asked.append(url)
        return payload
    return answer


ROUTES = {
    r"company_tickers\.json": {str(i): {"cik_str": i + 1, "ticker": t, "title": t} for i, t in enumerate(("AAA", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG", "HHH", "JJJ", "KKK", "LLL"))},
    r"CIK0000000001\.json": subs(("0000000001-26-000001", "10-K", "2026-10-30", "aaa-20260926.htm"), ("0000000001-24-000001", "10-K", "2024-11-01", "aaa-20240928.htm")),
    r"CIK0000000002\.json": subs(("0000000002-26-000001", "10-K", "2026-10-30", "bbb-26.htm"), ("0000000002-24-000001", "10-K", "2024-11-01", "bbb-24.htm")),
    r"CIK0000000003\.json": subs(("0000000003-25-000001", "10-K", "2025-10-30", "ccc-25.htm")),
    r"CIK0000000004\.json": subs(("0000000004-26-000001", "10-K", "2026-10-30", "bbb-26.htm"), ("0000000004-24-000001", "10-K", "2024-11-01", "ddd-24.htm")),
    r"CIK0000000005\.json": subs(),
    r"CIK0000000006\.json": subs(("0000000006-26-000001", "10-K", "2026-10-30", "aaa-20260926.htm"), ("0000000006-24-000001", "10-K", "2024-11-01", "fff-24.htm")),
    r"CIK0000000007\.json": subs(("0000000007-26-000001", "10-K", "2026-10-30", "ggg-26.htm"), ("0000000007-24-000001", "10-K", "2024-11-01", "ggg-24.htm")),
    r"CIK0000000008\.json": subs(("0000000008-26-000001", "10-K", "2026-10-30", "hhh-26.htm")),
    r"CIK0000000009\.json": subs(("0000000009-26-000001", "10-K", "2026-10-30", "jjj-26.htm")),
    r"CIK0000000010\.json": subs(("0000000010-26-000001", "8-K12B", "2026-11-02", "k.htm")),
    r"CIK0000000011\.json": subs(("0000000011-26-000001", "10-K", "2026-01-23", "lll-25.htm")),
    r"ggg-26_htm\.xml": GGG26, r"ggg-24_htm\.xml": GGG24, r"hhh-26_htm\.xml": HHH26, r"jjj-26_htm\.xml": JJJ26, r"lll-25_htm\.xml": LLL25,
    r"aaa-20260926_htm\.xml": note(AAA26), r"aaa-20240928_htm\.xml": note(AAA24), r"bbb-26_htm\.xml": BBB26, r"bbb-24_htm\.xml": BBB24,
    r"ccc-25_htm\.xml": CCC25, r"ddd-24_htm\.xml": DDD24, r"fff-24_htm\.xml": "http5xx",
    r"/1/000000000126000001/MetaLinks\.json": json.dumps(META),
}


def table(out):
    """{(measure, name): row}"""
    return {(r["measure"], r["segment"]): r for r in out["results"] if "_section" not in r}


def fails(view, params, kind, text):
    try:
        C.dispatch(view, params)
    except C.CompositeError as e:
        check(C.kind_of(e) == kind and text in str(e), f"{view} {params}: {kind}, {text!r} ({C.kind_of(e)}: {e})")
        return
    check(False, f"{view} {params}: refused")


def test_arithmetic():
    y3 = lambda *v: dict(zip((2026, 2025, 2024), v))  # noqa: E731
    total = y3(170, 148, 125)
    m = {"goods": y3(120, 108, 90), "phones": y3(90, 80, 60), "computers": y3(30, 28, 30), "services": y3(50, 40, 35)}
    check(sorted(S.leaves(m, total, 0.5)) == ["computers", "phones", "services"], "a subtotal of two others is left out")
    check(S.leaves({"a": y3(100, 90, 80), "b": y3(100, 90, 80), "c": y3(70, 58, 45)}, total, 0.5) == ["a", "c"], "one amount under two names counts once")
    check(S.leaves({"a": y3(100, 90, 80), "c": y3(70, 58, 45), "d": y3(12, 7, 9)}, total, 0.5) == ["a", "c"], "a name that overlaps the others is left out when the rest ties")
    check(S.leaves({"a": y3(100, 90, 80), "loss": y3(-10, -8, -5), "c": y3(80, 66, 50)}, total, 0.5) == ["a", "loss", "c"], "a negative row is kept")
    check(S._clean("Rest of Asia Pacific Segment [Member]") == "Rest of Asia Pacific" and S._clean("DOMESTIC TELECOM") == "Domestic Telecom", "names without the taxonomy's marks")
    check(S._name("NorthAmericaSegmentMember") == "North America", "a name out of the member's own")
    import datetime as dt
    check(S._fiscal_year(dt.date(2026, 1, 31), 2025) == 2025 and S._fiscal_year(dt.date(2026, 1, 3), None) == 2025 and S._fiscal_year(dt.date(2026, 6, 30), None) == 2026,
          "the fiscal year is the company's own number, else the year most of it falls in")


def test_margin_base():
    """What a segment's margin divides by: its revenue with the sales to other segments, once."""
    import datetime as dt
    day, rev, op, both = dt.date(2025, 12, 31), "Revenues", ("ConsolidationItemsAxis=OperatingSegmentsMember",), ("ConsolidationItemsAxis=IntersegmentEliminationMember",)
    at = lambda **v: {"segment": {m: {day: (1, float(x))} for m, x in v.items()}}  # noqa: E731

    def base(total, tables, tag=rev, **own):
        got = S._gross({"tag": tag, "rest": [], "members": {m: {"2025": float(x)} for m, x in own.items()}}, {rev: {"USD": tables}, tag: {"USD": tables}}, "USD", {day: 2025}, {2025: total})
        return got[0] and {m: v["2025"] for m, v in got[0].items()}
    check(base(150, {(): at(a=100, b=50), both: at(a=20, b=5)}, a=100, b=50) == {"a": 120, "b": 55}, "sales outside plus sales between")
    check(base(150, {op: at(a=120, b=55), both: at(a=20, b=5)}, a=120, b=55) == {"a": 120, "b": 55}, "they add up to the total only without the sales between: already in")
    outside = ("ConsolidationItemsAxis=OperatingSegmentsMember", "MajorCustomersAxis=ExternalCustomersMember")
    check(base(170, {op: at(a=120, b=55, c=9), both: at(a=20, b=5), outside: at(a=100, b=50)}, a=120, b=55, c=9) == {"a": 120, "b": 55, "c": 9}, "the table of outside customers tells it where corporate items hide it")
    for name in ("OperatingSegmentsExcludingIntersegmentEliminationMember", "OtherOperatingSegmentsAndIntersegmentEliminationsMember"):
        check(base(150, {(): at(a=100, b=50), (f"ConsolidationItemsAxis=oxy:{name}",): at(a=100, b=50)}, a=100, b=50) is None, f"{name} holds no sales between segments")
    check(base(145, {(): at(a=100, b=50, inter=-5), op: at(a=101, b=52)}, a=100, b=50, inter=-5) is None, "a row of eliminations that the other table lacks")
    check(base(140, {(): at(a=100, b=50)}, a=100, b=50) == {"a": 100, "b": 50} and base(150, {(): at(a=100, b=50)}, a=100, b=50) is None, "more than the company's revenue: sales between segments are in it")
    check(base(150, {(): at(a=100, b=50), op: at(a=140, b=90)}, tag=S.NET_REVENUE, a=100, b=50) is None, "a bank's revenue before interest expense is no base")
    check(base(150, {(): at(a=100, b=50), op: at(a=140, b=90), both: at(a=20, b=5)}, a=100, b=50) == {"a": 120, "b": 55}, "a larger table that is not the sales between segments is left alone")
    check(base(150, {(): at(a=100, b=50), both: at(a=0.01)}, a=100, b=50) is None, "next to nothing sold between segments is nothing")
    old = dt.date(2024, 12, 31)
    wide = {"segment": {"a": {day: (1, 120.0), old: (1, 60.0)}, "b": {day: (1, 55.0), old: (1, 30.0)}}}
    v = {"tag": rev, "rest": [], "members": {"a": {"2025": 100.0, "2024": 90.0}, "b": {"2025": 50.0, "2024": 30.0}}}
    check(S._gross(v, {rev: {"USD": {op: wide}}}, "USD", {day: 2025, old: 2024}, {2025: 150, 2024: 120}) == (None, False), "a table that is larger in one year only is another measure")
    line = S._top_line({"Revenues": {day: (1, 22019.0), old: (1, 10.0)}, "RevenueFromContractWithCustomerExcludingAssessedTax": {day: (1, 22710.0), old: (1, 500.0)}})
    check(line == {day: (1, 22019.0), old: (1, 500.0)}, "Revenues is the income statement's line unless it is a small part")
    facts = {"OperatingIncomeLoss": {"USD": {(): at(a=96, b=47)}}}
    own = {"members": {"a": {"2025": 100.0}, "b": {"2025": 50.0}}, "rest": []}
    check(S._profit(own, facts, {}, "USD", {day: 2025}) is None, "143 of 150 is no profit")
    check(S._profit(own, facts, {"OperatingIncomeLoss": {day: (1, 140.0)}}, "USD", {day: 2025}) is not None, "unless the company as a whole made it")
    facts["OperatingIncomeLoss"]["USD"][()] = at(a=40, b=-10)
    check(S._profit(own, facts, {}, "USD", {day: 2025})["members"] == {"a": {"2025": 40.0}, "b": {"2025": -10.0}}, "30 of 150 is")


def test_names_across_reports():
    row = lambda i, label, **v: {"id": i, "label": label, "revenue": {y[1:]: float(x) for y, x in v.items()}}  # noqa: E731
    old = lambda **m: {"members": {k: {"2023": float(v)} for k, v in m.items()}, "names": {k: k.title() for k in m}}  # noqa: E731
    rows = [row("farm", "Farm", _2023=60), row("bank", "Bank", _2023=30)]
    check(S._missing(rows, old(farm=61, mill=1), {}, {"2023": 100.0}) == ["Bank"], "a row the older report does not have is named")
    check(S._missing(rows, old(farm=60, lender=28), {}, {"2023": 100.0}) == [], "the same row under another name is not missing")


def test_segments():
    out = C.dispatch("segments", {"symbol": "AAA"})
    t = table(out)
    years = ("FY2026", "FY2025", "FY2024", "FY2023", "FY2022")
    row = lambda m, s: [t[(m, s)].get(y) for y in years]  # noqa: E731
    check(row("revenue", "Americas") == [100, 90, 80, 70, 60] and row("revenue", "Europe") == [60, 50, 40, 35, 30], f"five years out of two reports ({row('revenue', 'Americas')})")
    check(row("revenue", "Total revenue") == [170, 148, 125, 109, 92] and row("revenue", "Other and eliminations") == [10, 8, 5, 4, 2], "the rows and Other add up to the reported revenue")
    check(near(t[("revenue", "Americas")]["yoy"], 100 / 90 - 1) and near(t[("share", "Americas")]["FY2026"], 100 / 170), "growth and share")
    check(near(t[("share", "Americas")]["yoy"], 100 * (100 / 170 - 90 / 148)), "a share changes in percentage points")
    check(row("profit", "Americas") == [40, 27, 32, 21, 18] and row("profit", "Corporate and other") == [-5, -4, -4, -3, -3], "segment profit and what is left to the company")
    check(t[("profit", "Corporate and other")]["yoy"] is None, "no growth rate of a loss")
    m = t[("margin", "Americas")]
    check(near(m["FY2026"], 40 / 120) and near(m["FY2025"], 27 / 110) and near(m["yoy"], 100 * (40 / 120 - 27 / 110)), "margin = profit / revenue with the sales between segments")
    check(m["FY2023"] is None and "with sales to other segments" in out["convention"], "no margin on another base")
    check(out["profit_measure"] == "Operating income" and out["currency"] == "USD" and out.get("notes") == ["No margin for FY2023, FY2022: the older report does not tag the sales between segments, which the newer margins include."],
          f"the missing margins are explained, nothing else ({out.get('notes')})")
    check([s["name"] for s in out["sources"]] == ["SEC EDGAR"] * 2 and "10-K for fiscal 2026" in json.dumps(out["sources"]), "both reports are named")
    check_as_of("segments", out, "2026-09-26", "newest fiscal year end of AAA")
    n = len(asked)
    C._cache.clear()
    C.dispatch("segments", {"symbol": "AAA"})
    check(n == 2 and len(asked) == n, "a read report comes from the disk")


def test_products():
    t = table(C.dispatch("segments", {"symbol": "AAA", "by": "product"}))
    names = [s for m, s in t if m == "revenue"]
    check(names == ["Phones", "Computers", "Services & Support", "Total revenue"], f"no subtotal, no Other when the products add up, the company's own names ({names})")
    out = C.dispatch("segments", {"symbol": "AAA", "by": "product"})
    check(out["profit_measure"] is None and not any(m in ("profit", "margin") for m, _ in t), "no profit by product")
    check(any("FY2023 and earlier are missing" in n for n in out["notes"]), f"the older report has no products: said ({out['notes']})")
    fails("segments", {"symbol": "AAA", "by": "geography"}, "not_covered", "Available: Segment, Product")


def test_break():
    out = C.dispatch("segments", {"symbol": "BBB"})
    t = table(out)
    old = t[("revenue", "East (as reported to FY2023)")]
    check(t[("revenue", "East")]["FY2024"] == 70 and t[("revenue", "East")]["FY2023"] is None and old["FY2023"] == 54 and old["FY2024"] is None and old["yoy"] is None,
          "restated figures are not joined to the older ones")
    check(any(n.startswith("FY2023 and earlier") for n in out["notes"]) and any("no usable segment profit" in n for n in out["notes"]), f"the break is said ({out['notes']})")
    check(t[("revenue", "Total revenue")]["FY2023"] == 90, "the company's revenue runs on")


def test_left_out():
    out = C.dispatch("segments", {"symbol": "GGG"})
    check_as_of("segments", out, "2026-09-26", "newest fiscal year end of GGG")
    t = table(out)
    years = ("FY2026", "FY2025", "FY2024", "FY2023", "FY2022")
    row = lambda m, s: [t[(m, s)].get(y) for y in years]  # noqa: E731
    check(row("revenue", "Total revenue") == [120, 110, 104, 100, 90] and out["fiscal_years"]["FY2023"] == "2023-09-30" and out["fiscal_years"]["FY2022"] == "2022-09-24",
          f"years by their last day, not by the wrong number an older report prints ({row('revenue', 'Total revenue')})")
    check(row("revenue", "North") == [80, 75, 70, 60, 50] and row("revenue", "Bank") == [20, 18, 16, None, None] and row("revenue", "Other and eliminations") == [0, 0, 0, 30, 30], f"the segment left out stands in Other ({row('revenue', 'Other and eliminations')})")
    check(row("profit", "Corporate and other") == [-1, -1, -1, None, None], f"and its profit is not called corporate ({row('profit', 'Corporate and other')})")
    text = " ".join(out["notes"])
    check("up to FY2023 does not give Bank" in text and "not worked out for years in which a row has no profit figure: FY2023, FY2022" in text and "another way (segments" not in text, f"both are said ({text})")


def test_parts_and_headings():
    out = C.dispatch("segments", {"symbol": "HHH"})
    t = table(out)
    check([s for m, s in t if m == "revenue"] == ["North", "South", "Shop", "Total revenue"],
          f"the parts that carry the profit are the segments ({[s for m, s in t if m == 'revenue']})")
    check(out["profit_measure"] == "EBIT" and t[("profit", "North")]["FY2026"] == 12 and near(t[("margin", "North")]["FY2026"], 12 / 60) and near(t[("margin", "South")]["FY2026"], 6 / 30),
          "sales inside the company count in the margin")
    check(t[("margin", "Shop")]["FY2026"] is None and near(t[("margin", "Shop")]["FY2025"], 2 / 18) and any("beyond 100%" in n for n in out["notes"]), "a loss of 150% of sales: no margin, said")
    fails("segments", {"symbol": "HHH", "by": "product"}, "not_covered", "no revenue by product")
    t = table(C.dispatch("segments", {"symbol": "JJJ"}))
    check([(s, r["FY2026"]) for (m, s), r in t.items() if m == "revenue"] == [("North", 45), ("South", 22), ("Shop", 33), ("Total revenue", 100)], "segments under two headings are one breakdown")
    fails("segments", {"symbol": "KKK"}, "not_covered", "under its predecessor's number")
    check(S._clean("SSEA, CIS & MEA") == "SSEA, CIS & MEA" and S._clean("CANADA") == "Canada" and S._clean("International:") == "International", "initials stay in capitals")
    plans = {"lang": {"en-us": {"role": {"terseLabel": "U.S. Pension Plans", "label": "United States"}}}}
    check(S._labels({"instance": {"a": {"tag": {"country_US": plans, "country_ZW": plans}}}}) == {"US": "United States", "ZW": "United States"}, "a place is not named after another note")


def test_refusal():
    """SEC refusing a request (403) is a failure, never an absent file; a new filing without its names is read again."""
    from unittest.mock import patch
    with patch.object(S, "_get", side_effect=C.CompositeError("refused", kind="upstream", status=502)) as g:
        g.side_effect.http_status = 403
        try:
            S._maybe("https://www.sec.gov/x")
            check(False, "a 403 raises")
        except C.CompositeError:
            check(True, "a 403 raises")
        g.side_effect.http_status = 404
        check(S._maybe("https://www.sec.gov/x") is None, "a 404 is an absent file")
    kept = []
    with patch.object(C, "cache", side_effect=lambda key, ttl, fn, **kw: kept.append(ttl) or {}), patch.object(C, "_today", return_value=S.dt.date(2026, 11, 2)):
        S._read("1", ("10-K", "0000000001-26-000001", "2026-10-30", "a.htm"))
        S._read("1", ("10-K", "0000000001-19-000001", "2019-10-30", "a.htm"))
        full = {"total": {"2026": 1.0}, "named": True}
        got = [kept[0](full), kept[0](dict(full, named=False)), kept[0]({"total": {}}), kept[1]({"total": {}})]
    check(got == [S.FILE_TTL, 3600, 3600, 30 * 86400], f"an incomplete filing is asked again, a new one soon ({got})")


def test_missing():
    fails("segments", {"symbol": "CCC"}, "not_covered", "reports one segment. Available: Geography")
    fails("segments", {"symbol": "EEE"}, "not_covered", "no yearly report")
    fails("segments", {"symbol": "ZZZ"}, "not_covered", "not in SEC EDGAR")
    fails("segments", {"symbol": "AAA", "by": "moon"}, "input", "Choose a breakdown")
    out = C.dispatch("segments", {"symbol": "CCC", "by": "geography"})
    check_as_of("segments", out, "2025-09-27", "newest fiscal year end of CCC")
    check(table(out)[("revenue", "US")]["FY2025"] == 70, "places of a company with one segment")
    out = C.dispatch("segments", {"symbol": "DDD"})
    check(list(out["fiscal_years"]) == ["FY2026", "FY2025", "FY2024"] and any("fiscal 2024 gives no such breakdown" in n for n in out["notes"]), "years without a breakdown are named, not blank")
    with no_retry_delays():
        out = C.dispatch("segments", {"symbol": "FFF"})
    check(out["status"] == "partial" and list(out["fiscal_years"]) == ["FY2026", "FY2025", "FY2024"], f"an older report that fails leaves a partial answer ({out['status']})")
    refused("segments", {"symbol": "SAP.DE"}, "not_covered")
    refused("segment_chart", {"symbol": "SAP.DE"}, "not_covered")


def test_chart():
    out = C.dispatch("segment_chart", {"symbol": "AAA"})
    check([(t["name"], t["type"], t["y"]) for t in out["data"]] == [("Americas", "bar", [60, 70, 80, 90, 100]), ("Europe", "bar", [30, 35, 40, 50, 60])]
          and out["data"][0]["x"] == ["FY2022", "FY2023", "FY2024", "FY2025", "FY2026"], "bars, oldest year first")
    check_as_of("segment_chart", out, "2026-09-26", "newest fiscal year end of AAA")
    out = C.dispatch("segment_chart", {"symbol": "AAA", "measure": "margin"})
    check(near(out["data"][0]["y"][-1], 40 / 120) and out["data"][0]["type"] == "scatter" and out["results"][0]["unit"] == "fraction", "margin as lines")
    check(near(sum(t["y"][-1] for t in C.dispatch("segment_chart", {"symbol": "AAA", "measure": "share"})["data"]), 160 / 170), "shares of the reported revenue")
    check_as_of("segment_chart", C.dispatch("segment_chart", {"symbol": "CCC", "by": "geography"}), "2025-09-27", "newest fiscal year end of CCC")
    fails("segment_chart", {"symbol": "AAA", "by": "product", "measure": "margin"}, "input", "by segment only")
    fails("segment_chart", {"symbol": "BBB", "measure": "profit"}, "not_covered", "no segment profit")
    fails("segment_chart", {"symbol": "AAA", "measure": "moon"}, "input", "Choose a measure")
    # All segment margins blanked (>100%): segment_chart must fail with not_covered rather than return empty traces.
    from unittest.mock import patch
    with patch.object(S, "_segments", return_value={
        "years": ["2026"], "ends": {"2026": "2026-12-31"}, "currency": "USD", "total": {"2026": 100.0},
        "profit_label": "Operating income", "profit_total": {}, "sources": [S.SRC], "gaps": [], "reorg": None,
        "rows": [{"id": "a", "label": "Alpha", "revenue": {"2026": 10.0}, "profit": {"2026": -25.0}, "base": {"2026": 10.0}}]
    }):
        fails("segment_chart", {"symbol": "AAA", "measure": "margin"}, "not_covered", "no usable segment margin")
    # Two-axis regional split (NFLX pattern): segment says Available: Geography, geography returns all 4 regions
    fails("segments", {"symbol": "LLL", "by": "segment"}, "not_covered", "reports one segment. Available: Geography")
    geo = C.dispatch("segments", {"symbol": "LLL", "by": "geography"})
    gt = table(geo)
    check([gt[("revenue", n)]["FY2025"] for n in ("UCAN", "EMEA", "LATAM", "APAC", "Total revenue")] == [48, 29, 12, 11, 100],
          "two-axis regional split (ProductOrServiceAxis + StatementGeographicalAxis) ties cleanly")
    # Table columns in xwidgets run oldest-to-newest, matching segment_chart x-axis chronological order
    import xwidgets
    seg_w = next(w for w in xwidgets.widgets().values() if w["widgetId"] == "x_segments")
    fy_cols = [c["field"] for c in seg_w["data"]["table"]["columnsDefs"] if c["field"].startswith("FY")]
    check(fy_cols == sorted(fy_cols), f"x_segments table columns run oldest-to-newest like chart ({fy_cols})")
    # Barclays (IFRS bank) pattern: OperatingIncome (29,140) beats fee-only RevenueFromContractsWithCustomers (11,110)
    bcs_xml = instance(2025, [
        ("us-gaap:InterestRevenueExpense", [], yr(2025, 14501, 12936)),
        ("us-gaap:OperatingIncome", [], yr(2025, 29140, 26788)),
        ("us-gaap:RevenueFromContractsWithCustomers", [], yr(2025, 11110, 10710)),
        ("us-gaap:OperatingIncome", [(SEG, "aaa:UkMember")], yr(2025, 8708, 8100)),
        ("us-gaap:OperatingIncome", [(SEG, "aaa:IbMember")], yr(2025, 13055, 11800)),
        ("us-gaap:OperatingIncome", [(SEG, "aaa:UsMember")], yr(2025, 7377, 6888)),
        ("us-gaap:RevenueFromContractsWithCustomers", [(PROD, "aaa:TransMember")], yr(2025, 5053, 4970)),
        ("us-gaap:RevenueFromContractsWithCustomers", [(PROD, "aaa:AdvMember")], yr(2025, 6057, 5740)),
    ]).encode("utf-8")
    bcs_rep = S.read_report(bcs_xml)
    check(bcs_rep["total"]["2025"] == 29140e6 and bcs_rep["by"]["segment"][0]["tag"] == "OperatingIncome" and "product" not in bcs_rep["by"],
          f"IFRS bank uses OperatingIncome total and rejects fee-only product split ({bcs_rep['total']}, {list(bcs_rep['by'])})")
    # CNQ pattern: reject single-segment product slice (44% gap) and prefer top-line Revenue over oil-only reserve slice
    cnq_xml = instance(2025, [
        ("us-gaap:Revenue", [], yr(2025, 38762, 35656)),
        ("us-gaap:Revenue", [(SEG, "aaa:NaMember"), CONS], yr(2025, 18952, 17500)),
        ("us-gaap:Revenue", [(SEG, "aaa:OsMember"), CONS], yr(2025, 17449, 16200)),
        ("us-gaap:Revenue", [(SEG, "aaa:MidMember"), CONS], yr(2025, 1285, 1100)),
        ("us-gaap:RevenueFromSaleOfOilAndGasProducts", [(SEG, "aaa:NaMember"), ("aaa:ReserveQuantitiesByTypeOfReserveAxis", "aaa:OilReservesMember")], yr(2025, 19102, 18000)),
        ("us-gaap:RevenueFromSaleOfOilAndGasProducts", [(SEG, "aaa:OsMember"), ("aaa:ReserveQuantitiesByTypeOfReserveAxis", "aaa:OilReservesMember")], yr(2025, 20112, 18200)),
        ("us-gaap:RevenueFromSaleOfOilAndGasProducts", [(SEG, "aaa:MidMember"), ("aaa:ReserveQuantitiesByTypeOfReserveAxis", "aaa:OilReservesMember")], yr(2025, 580, 400)),
        ("us-gaap:Revenue", [(SEG, "aaa:NaMember"), (PROD, "aaa:CrudeMember")], yr(2025, 21481, 20161)),
        ("us-gaap:Revenue", [(SEG, "aaa:NaMember"), (PROD, "aaa:OtherRevMember")], yr(2025, 92, 6)),
    ]).encode("utf-8")
    cnq_rep = S.read_report(cnq_xml)
    check(cnq_rep["by"]["segment"][0]["tag"] == "Revenue" and cnq_rep["by"]["segment"][0]["members"]["NaMember"]["2025"] == 18952e6 and "product" not in cnq_rep["by"],
          f"CNQ prefers top-line Revenue over oil-only slice and rejects single-segment product cross-tab ({cnq_rep['by'].get('segment', [{}])[0].get('tag')}, {list(cnq_rep['by'])})")


if __name__ == "__main__":
    test_arithmetic()
    test_margin_base()
    test_names_across_reports()
    with serve(ROUTES):
        test_segments()
        test_products()
        test_break()
        test_left_out()
        test_parts_and_headings()
        test_missing()
        test_chart()
    test_refusal()
    done("test_segments")
