"""Revenue by segment, place and product (composite/equity/segments.py), offline. Every expected figure is worked by hand, in USD mn:

AAA, fiscal years ending on the last Saturday of September. Its 10-K for 2026 covers 2026-2024, the one for 2024 covers 2024-2022:
                    2026  2025  2024  2023  2022
  Americas           100    90    80    70    60      share 2026: 100 / 170; growth 100 / 90 - 1; profit 40, 27, 32, 21, 18: margin 2026 40%, 2025 30%
  Europe              60    50    40    35    30      profit 15, 10, 8, 7, 6
  Revenue            170   148   125   109    92      other: 170 - 160 = 10, 148 - 140 = 8, 5, 4, 2
  Operating income    50    33    36    25    21      corporate: 50 - 55 = -5, 33 - 37 = -4, -4, -3, -3
  The report also tags Americas and Europe with sales between segments (120 + 80 = 200, farther from 170 than 160 is: not used) and a quarter.
  Products: Phones 90 + Computers 30 = Goods 120 (a subtotal, left out), Services 50; 120 + 50 = 170.
BBB: the 10-K for 2026 shows East 70 / West 30 of 2024 and the 10-K for 2024 had East 60 / West 40: the older years stand apart.
CCC: one segment only. DDD: yearly report of 2024 gives no segments, so 2023 and 2022 are missing.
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
    r"company_tickers\.json": {str(i): {"cik_str": i + 1, "ticker": t, "title": t} for i, t in enumerate(("AAA", "BBB", "CCC", "DDD", "EEE", "FFF"))},
    r"CIK0000000001\.json": subs(("0000000001-26-000001", "10-K", "2026-10-30", "aaa-20260926.htm"), ("0000000001-24-000001", "10-K", "2024-11-01", "aaa-20240928.htm")),
    r"CIK0000000002\.json": subs(("0000000002-26-000001", "10-K", "2026-10-30", "bbb-26.htm"), ("0000000002-24-000001", "10-K", "2024-11-01", "bbb-24.htm")),
    r"CIK0000000003\.json": subs(("0000000003-25-000001", "10-K", "2025-10-30", "ccc-25.htm")),
    r"CIK0000000004\.json": subs(("0000000004-26-000001", "10-K", "2026-10-30", "bbb-26.htm"), ("0000000004-24-000001", "10-K", "2024-11-01", "ddd-24.htm")),
    r"CIK0000000005\.json": subs(),
    r"CIK0000000006\.json": subs(("0000000006-26-000001", "10-K", "2026-10-30", "aaa-20260926.htm"), ("0000000006-24-000001", "10-K", "2024-11-01", "fff-24.htm")),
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
    check(near(t[("margin", "Americas")]["FY2026"], 0.40) and near(t[("margin", "Americas")]["FY2025"], 0.30) and near(t[("margin", "Americas")]["yoy"], 10), "margin = profit / revenue")
    check(out["profit_measure"] == "Operating income" and out["currency"] == "USD" and not out.get("notes"), "one basis: no note")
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
    check(any(n.startswith("FY2023 and earlier") for n in out["notes"]) and any("no segment profit" in n for n in out["notes"]), f"the break is said ({out['notes']})")
    check(t[("revenue", "Total revenue")]["FY2023"] == 90, "the company's revenue runs on")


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
    check(near(out["data"][0]["y"][-1], 0.40) and out["data"][0]["type"] == "scatter" and out["results"][0]["unit"] == "fraction", "margin as lines")
    check(near(sum(t["y"][-1] for t in C.dispatch("segment_chart", {"symbol": "AAA", "measure": "share"})["data"]), 160 / 170), "shares of the reported revenue")
    check_as_of("segment_chart", C.dispatch("segment_chart", {"symbol": "CCC", "by": "geography"}), "2025-09-27", "newest fiscal year end of CCC")
    fails("segment_chart", {"symbol": "AAA", "by": "product", "measure": "margin"}, "input", "by segment only")
    fails("segment_chart", {"symbol": "BBB", "measure": "profit"}, "not_covered", "no segment profit")
    fails("segment_chart", {"symbol": "AAA", "measure": "moon"}, "input", "Choose a measure")


if __name__ == "__main__":
    test_arithmetic()
    with serve(ROUTES):
        test_segments()
        test_products()
        test_break()
        test_missing()
        test_chart()
    done("test_segments")
