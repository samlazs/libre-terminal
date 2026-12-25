"""Form 13F (composite/equity/holdings_13f.py), offline. Every expected figure is worked by hand, values in USD:

Manager 1, 30 September 2026 against 30 June 2026 (stock and notes: 1,000 mn now, 800 mn before):
  ALPHA   ALFA  2.0 mn sh at 200 = 400 mn (two lines, 1.5 + 0.5); before 1.0 mn at 320 = 320 mn. 2-for-1 split on 10 August: 2.0 before, Unchanged; 40% - 40% = 0 pp
  BETA    BETA  3.0 mn at 100 = 300 mn; before 2.0 mn at 100 = 200 mn: Added, +50%; 30% - 25% = +5 pp
  GAMMA   none  1.0 mn at 50 = 50 mn; before 2.0 mn at 60 = 120 mn: Trimmed, -50%; 5% - 15% = -10 pp
  DELTA   DELT  1.0 mn at 200 = 200 mn: New, +20 pp. Reported in an amendment that adds holdings
  ZETA    note  principal 50 mn, value 50 mn: New, 5%
  EPSI    EPSI  before 1.6 mn at 100 = 160 mn: Exited, -20 pp
  ALPHA   put   on 0.1 mn shares, 20 mn: a row of its own, no weight, not in the 1,000
  The first June report (one line of 999 mn) was replaced by a restatement.
Manager 2 files in thousands of dollars: 100,000 = 100 mn. Manager 3 files notices only: its holdings are in manager 1's report.
Data sets, AAA: 30 September: M1 100 sh + 50 sh (two lines) at 10, M2 200 at 10 with the CUSIP in small letters, M3 300 at 10 in thousands; M4 has a wrong
share count (4 mn at 0.0005): left out of the shares, counted as a holder. Shares 650, 4 managers, 6,500 USD; calls 40, puts 10.
30 June: M1 400 at 12, before a 2-for-1 split on 15 July: 800 shares at 6, 1 manager.
The holders of AAA, September against June in shares of today (one manager in June, 400 sh -> 800), 1,000 shares outstanding, 10 USD a share:
  M1 150 of 800: Trimmed, -650, -81.25%; M2 200, M3 300: no report at all in June, New filer, no change; M4 (4 mn at 0.0005) is not a line at the market price.
  With SEP2 / JUN2: M2 New (it reported other stock in June), M9 Sold out (60 -> 120 sh; reports other stock now), M6 filed a report without a line now: No report.
Manager 4: a spin-off (SPN, listed by Yahoo as a split of 1.437) with 1,000 -> 1,050 shares is a purchase of 5%; a 3-for-2 split (THR) with 1,000 -> 1,500 shares
at 70.6667 is no purchase. Its amendment "adds" the same two lines and a third: 21,000 + 106,000 + 1,000 = 128,000 USD, not 255,000.
Manager 5 reports in thousands, its one-line amendment too: 300 + 200 = 500 mn and so on.
"""

import io
import json
import re
import time
import zipfile

from _common import check, check_as_of, done, refused

import composite as C
from _fixtures import FakeResponse, _installed, make_answer, no_retry_delays
from composite.core import http as HTTP
from composite.core.cache import REFRESH_SINCE
from composite.equity import holdings_13f as H
from composite.equity import shorts

M = 1_000_000
ALFA, BETA, GAMMA, DELT, ZETA, EPSI = "00000A101", "00000B108", "00000G107", "00000D105", "00000ZAB1", "00000E103"
SPN, THR = "00000P107", "00000T109"


def near(a, b, tol=1e-9):
    return a is not None and b is not None and abs(a - b) <= tol


def table(*lines):
    """(cusip, issuer, shares, value[, "Put" / "Call" / "PRN"]) -> an information table."""
    rows = ""
    for cusip, issuer, n, v, *kind in lines:
        k = kind[0] if kind else ""
        rows += (f"<ns1:infoTable><ns1:nameOfIssuer>{issuer}</ns1:nameOfIssuer><ns1:titleOfClass>COM</ns1:titleOfClass><ns1:cusip>{cusip}</ns1:cusip><ns1:value>{v:.0f}</ns1:value>"
                 f"<ns1:shrsOrPrnAmt><ns1:sshPrnamt>{n:.0f}</ns1:sshPrnamt><ns1:sshPrnamtType>{'PRN' if k == 'PRN' else 'SH'}</ns1:sshPrnamtType></ns1:shrsOrPrnAmt>"
                 + (f"<ns1:putCall>{k}</ns1:putCall>" if k in ("Put", "Call") else "") + "</ns1:infoTable>")
    return f'<?xml version="1.0"?><ns1:informationTable xmlns:ns1="http://www.sec.gov/edgar/document/thirteenf/informationtable">{rows}</ns1:informationTable>'


def cover(amendment="", others=()):
    who = "".join(f"<otherManager><cik>{c}</cik><name>{n}</name></otherManager>" for n, c in others)
    return (f'<edgarSubmission xmlns="http://www.sec.gov/edgar/thirteenffiler"><coverPage>{f"<amendmentType>{amendment}</amendmentType>" if amendment else ""}'
            f"{who}</coverPage></edgarSubmission>")


# cik -> name, [(form, accession, filed, period, cover, table)]
MANAGERS = {
    1: ("ONE CAPITAL LP", [
        ("13F-HR/A", "0000000001-26-000004", "2026-11-20", "2026-09-30", cover("NEW HOLDINGS"), table((DELT, "DELTA CO", 1 * M, 200 * M))),
        ("13F-HR", "0000000001-26-000003", "2026-11-13", "2026-09-30", cover(), table(
            (ALFA, "ALPHA INC", 1.5 * M, 300 * M), (ALFA.lower(), "ALPHA INC", 0.5 * M, 100 * M), (BETA, "BETA INC", 3 * M, 300 * M),
            (GAMMA, "GAMMA PLC", 1 * M, 50 * M), (ZETA, "ZETA CORP", 50 * M, 50 * M, "PRN"), (ALFA, "ALPHA INC", 0.1 * M, 20 * M, "Put"))),
        ("13F-HR/A", "0000000001-26-000002", "2026-08-20", "2026-06-30", cover("RESTATEMENT"), table(
            (ALFA, "ALPHA INC", 1 * M, 320 * M), (BETA, "BETA INC", 2 * M, 200 * M), (GAMMA, "GAMMA PLC", 2 * M, 120 * M), (EPSI, "EPSILON SA", 1.6 * M, 160 * M))),
        ("13F-HR", "0000000001-26-000001", "2026-08-14", "2026-06-30", cover(), table((BETA, "BETA INC", 9 * M, 999 * M))),
        ("4", "0000000001-26-000009", "2026-11-21", "2026-11-20", "", "")]),
    2: ("TWO PARTNERS", [
        ("13F-HR", "0000000002-26-000001", "2026-05-14", "2026-03-31", cover(), table((ALFA, "ALPHA INC", 1000, 300), (BETA, "BETA INC", 600_000, 60_000), (GAMMA, "GAMMA PLC", 794_000, 39_700)))]),
    4: ("FOUR FUND", [
        ("13F-HR/A", "0000000004-26-000003", "2026-11-19", "2026-09-30", cover("NEW HOLDINGS"), table((SPN, "SPIN CO", 1050, 21_000), (THR, "THREE CO", 1500, 106_000), ("00000N100", "NEWCO", 10, 1000))),
        ("13F-HR", "0000000004-26-000002", "2026-11-13", "2026-09-30", cover(), table((SPN, "SPIN CO", 1050, 21_000), (THR, "THREE CO", 1500, 106_000))),
        ("13F-HR", "0000000004-26-000001", "2026-08-13", "2026-06-30", cover(), table((SPN, "SPIN CO", 1000, 31_000), (THR, "THREE CO", 1000, 100_000)))]),
    5: ("FIVE LP", [
        ("13F-HR/A", "0000000005-26-000002", "2026-11-19", "2026-09-30", cover("NEW HOLDINGS"), table((DELT, "DELTA CO", 1 * M, 200_000))),
        ("13F-HR", "0000000005-26-000001", "2026-11-13", "2026-09-30", cover(), table((ALFA, "ALPHA INC", 1 * M, 150_000), (BETA, "BETA INC", 1 * M, 100_000), (GAMMA, "GAMMA PLC", 1 * M, 50_000)))]),
    6: ("SIX BANK", [
        ("13F-HR", "0000000006-26-000002", "2026-11-13", "2026-09-30", cover(), table()),
        ("13F-HR", "0000000006-26-000001", "2026-08-13", "2026-06-30", cover(), table((ALFA, "ALPHA INC", 1000, 320_000), (BETA, "BETA INC", 1000, 100_000)))]),
    3: ("THREE HOLDINGS", [("13F-NT", "0000000003-26-000001", "2026-11-13", "2026-09-30", cover(others=[("ONE CAPITAL LP", "0000000001")]), "")]),
}
FTD_PAGE = "".join(f'<a href="/files/data/fails-deliver-data/cnsfails2026{p}.zip">x</a>' for p in ("06b", "10a", "10b", "11a", "11b"))
SPLITS = {"ALFA": [("2026-08-10", 2.0)], "AAA": [("2026-07-15", 2.0)], "SPN": [("2026-08-04", 1.437)], "THR": [("2026-08-05", 1.5)], "HHH": [("2026-07-29", 0.9535)]}


def zipped(**members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, text in members.items():
            z.writestr(n, text)
    return buf.getvalue()


def fails_file(day, *rows):
    return zipped(**{"cnsfails.txt" if day != "20260616" else "cnsfails202606b": "SETTLEMENT DATE|CUSIP|SYMBOL|QUANTITY (FAILS)|DESCRIPTION|PRICE\n" + "".join(f"{day}|{c}|{t}|10|{n}|1.00\n" for c, t, n in rows) + "Trailer record count 6\n"})


FTD = fails_file("20261116", (ALFA, "ALFA", "X"), (BETA, "BETA", "X"), (DELT, "DELT", "X"), (EPSI, "EPSI", "X"), (SPN, "SPN", "SPIN CO"), (THR, "THR", "THREE CO"), ("00000X109", "AAA", "X"),
                 ("00000Y107", "NONE", "X"), ("00000C200", "CCC", "CHANGED INC COM NEW"), ("00000S200", "SSS", "SUPER INC COM"), ("00000R100", "RRR", "REPEAT CO"), ("00000H100", "HHH", "HALF CO"))
OCTOBER = fails_file("20261016", ("00000S100", "SSS", "SUPER PHARMA INC"))                         # the ticker's former owner, still listed under another ticker
JUNE = fails_file(         # a ZIP whose member has no .txt ending
    "20260616", ("00000C101", "CCC", "CHANGED INTL"), ("00000S100", "SSS", "SUPER PHARMA INC"))


def data_set(period, subs, info, head="ACCESSION_NUMBER\tINFOTABLE_SK\tNAMEOFISSUER\tTITLEOFCLASS\tCUSIP\tFIGI\tVALUE\tSSHPRNAMT\tSSHPRNAMTTYPE\tPUTCALL\tINVESTMENTDISCRETION\tOTHERMANAGER"):
    """subs: (accession, filed, form, cik, period or None[, amendment type]); info: (accession, cusip, value, shares[, type, put/call])."""
    return zipped(**{
        "SUBMISSION.tsv": "ACCESSION_NUMBER\tFILING_DATE\tSUBMISSIONTYPE\tCIK\tPERIODOFREPORT\n" + "".join(f"{a}\t{d}\t{f}\t{c}\t{p or period}\n" for a, d, f, c, p, *_ in subs),
        "COVERPAGE.tsv": "ACCESSION_NUMBER\tREPORTCALENDARORQUARTER\tISAMENDMENT\tAMENDMENTNO\tAMENDMENTTYPE\tFILINGMANAGER_NAME\n" + "".join(f"{s[0]}\t{period}\t\t\t{s[5] if len(s) > 5 else ''}\tMANAGER {s[3]}\n" for s in subs),
        "INFOTABLE.tsv": head + "\n" + "".join(f"{a}\t1\tX\tCOM\t{c}\t\t{v}\t{n}\t{(k or ['SH'])[0]}\t{k[1] if len(k) > 1 else ''}\tSOLE\t\n" for a, c, v, n, *k in info)})


AAA = "00000X109"
SEP = data_set("30-SEP-2026", [("a1", "12-NOV-2026", "13F-HR", "1", None), ("a2", "13-NOV-2026", "13F-HR", "2", None), ("a3", "13-NOV-2026", "13F-HR", "3", None),
                               ("a4", "13-NOV-2026", "13F-HR", "4", None), ("a5", "14-NOV-2026", "13F-HR", "5", None), ("a6", "20-NOV-2026", "13F-HR/A", "5", None, "RESTATEMENT"),
                               ("a7", "14-NOV-2026", "13F-HR", "7", "30-JUN-2026"), ("a8", "14-NOV-2026", "13F-NT", "8", None), ("a9", "21-NOV-2026", "13F-HR/A", "1", None, "NEW HOLDINGS"),
                               ("c1", "12-NOV-2026", "13F-HR", "10", None), ("c2", "19-NOV-2026", "13F-HR/A", "10", None, "NEW HOLDINGS")],
               [("a1", AAA, 1000, 100), ("a1", AAA, 500, 50), ("a1", AAA, 400, 40, "SH", "Call"), ("a1", AAA, 100, 10, "SH", "PUT"), ("a1", AAA, 900, 900, "PRN"),
                ("a2", AAA.lower(), 2000, 200), ("a3", AAA, 3, 300), ("a4", AAA, 2000, 4_000_000),
                ("a5", AAA, 9990, 999),                                    # replaced by a6, which no longer holds it
                ("a6", "00000Y999", 100, 10), ("a7", AAA, 9990, 999), ("a8", AAA, 9990, 999), ("a9", "00000Y999", 100, 10),
                ("a2", "00000C200", 500, 50), ("a3", "00000C200", 500, 50), ("a2", "00000S200", 300, 30), ("a2", "00000S100", 200, 10), ("a2", SPN, 1800, 100), ("a2", "00000H100", 10_000, 50),
                ("c1", "00000R100", 700, 70), ("c1", "00000Q100", 50, 5), ("c2", "00000R100", 700, 70), ("c2", "00000Q100", 50, 5), ("c2", "00000Y999", 10, 1)])
JUN = data_set("30-JUN-2026", [("b1", "12-AUG-2026", "13F-HR", "1", None)], [("b1", AAA, 4800, 400), ("b1", "00000C101", 900, 100), ("b1", "00000S200", 200, 20), ("b1", "00000S100", 200, 10),
                                                                                                ("b1", SPN, 3100, 100), ("b1", "00000H100", 21_000, 100)])
SEP2 = data_set("30-SEP-2026", [(f"a{i}", "12-NOV-2026", "13F-HR", str(i), None) for i in (1, 2, 5, 6, 9)],
                [("a1", AAA, 1500, 150), ("a2", AAA, 2000, 200), ("a5", AAA, 1000, 100), ("a9", "00000Y999", 100, 10)])
JUN2 = data_set("30-JUN-2026", [(f"b{i}", "12-AUG-2026", "13F-HR", str(i), None) for i in (1, 2, 6, 9)],
                [("b1", AAA, 600, 50), ("b2", "00000Y999", 100, 10), ("b6", AAA, 480, 40), ("b9", AAA, 720, 60)])
SETS = {"01sep2026-30nov2026": SEP, "01jun2026-31aug2026": JUN}
SET_PAGE = "".join(f'<a href="/files/structureddata/data/form-13f-data-sets/{n}_form13f.zip">x</a>' for n in reversed(list(SETS))) + (
    '<a href="https://evil.example/files/data/form-13f-data-sets/01dec2026-28feb2027_form13f.zip">x</a><a href="/files/data/form-13f-data-sets/2019q1_form13f.zip">x</a>')
asked = []


def sec(fail=None, sets=None):
    def answer(req, timeout, context=None):
        url = req.full_url
        asked.append(url)
        if fail and re.search(fail, url):
            return make_answer("http5xx")(req, timeout, context)
        if url == shorts.SEC_INDEX:
            return FakeResponse(FTD_PAGE.encode())
        if "/cnsfails" in url:
            return FakeResponse(JUNE if "202606b" in url else OCTOBER if "202610b" in url else FTD)
        if url == H.INDEX:
            return FakeResponse(SET_PAGE.encode())
        m = re.search(r"/([^/]+)_form13f\.zip$", url)
        if m:
            raw = (sets or SETS)[m[1]]
            a, b = map(int, re.fullmatch(r"bytes=(\d+)-(\d+)", req.get_header("Range")).groups())
            return FakeResponse(raw[a:b + 1], status=206, headers={"Content-Range": f"bytes {a}-{b}/{len(raw)}"})
        m = re.search(r"/submissions/CIK(\d{10})\.json$", url)
        if m and int(m[1]) in MANAGERS:
            name, filings = MANAGERS[int(m[1])]
            keys = ("form", "accessionNumber", "filingDate", "reportDate")
            return FakeResponse(json.dumps({"name": name, "filings": {"recent": {k: [f[i] for f in filings] for i, k in enumerate(keys)}}}).encode())
        m = re.search(r"/edgar/data/(\d+)/(\d{18})/(.+)$", url)
        if m:
            f = next(f for f in MANAGERS[int(m[1])][1] if f[1].replace("-", "") == m[2])
            return FakeResponse({"index.json": json.dumps({"directory": {"item": [{"name": "primary_doc.xml"}, {"name": "form13f_table.xml"}]}}),
                                 "primary_doc.xml": f[4], "form13f_table.xml": f[5]}[m[3]].encode())
        return make_answer("http404")(req, timeout, context)
    return _installed(answer)


def reset():
    asked.clear()
    C._cache.clear()
    C._backoff.clear()
    C._neg.clear()
    HTTP.reset_outbound()
    for pat in ("sec13fh*", "sec13f*", "sec_13f*", "sec_cusip*", "sec_submissions*"):
        for f in C.CACHE_DIR.glob(pat):
            f.unlink()


def fails(view, params, kind, text):
    try:
        C.dispatch(view, params)
    except C.CompositeError as e:
        check(C.kind_of(e) == kind and text in str(e), f"{view} {params}: {kind}, {text!r} (got {C.kind_of(e)}: {e})")
        return
    check(False, f"{view} {params}: answered instead of {kind}")


def test_manager():
    out = C.dispatch("filer_13f", {"filer": "0000000001"})
    check_as_of("filer_13f", out, "2026-09-30", "the quarter end, not the filing day")
    check(out["filed"] == "2026-11-20" and out["previous"] == "2026-06-30" and out["status"] == "ok", f"filed with the amendment ({out['filed']}, {out['status']})")
    rows = {(r["issuer"], r["type"]): r for r in out["results"]}
    check([r["issuer"] for r in out["results"]] == ["ALPHA INC", "BETA INC", "DELTA CO", "GAMMA PLC", "ZETA CORP", "ALPHA INC", "EPSILON SA"], "largest first, positions closed last")
    a = rows["ALPHA INC", "Stock"]
    check((a["shares"], a["shares_prev"], a["status"], a["ticker"]) == (2 * M, 2 * M, "Unchanged", "ALFA") and near(a["shares_chg"], 0), f"a split is not a purchase ({a})")
    check(near(a["weight"], 0.4) and near(a["weight_chg"], 0) and near(a["value_mn"], 400) and near(a["value_prev_mn"], 320) and near(a["price"], 200), "ALPHA: 40% in both quarters")
    b, g, d, e, z, p = (rows[k] for k in (("BETA INC", "Stock"), ("GAMMA PLC", "Stock"), ("DELTA CO", "Stock"), ("EPSILON SA", "Stock"), ("ZETA CORP", "Note"), ("ALPHA INC", "Put")))
    check(b["status"] == "Added" and near(b["shares_chg"], 0.5) and near(b["weight_chg"], 5), "BETA +50%, +5 pp: against the restated report, not the first")
    check(g["status"] == "Trimmed" and near(g["shares_chg"], -0.5) and near(g["weight_chg"], -10) and g["ticker"] is None, "GAMMA -50%, -10 pp, no ticker known")
    check(d["status"] == "New" and d["shares_chg"] is None and d["shares_prev"] is None and near(d["weight_chg"], 20), "DELTA is new, from the amendment that adds it")
    check(e["status"] == "Exited" and e["shares"] == 0 and e["value_mn"] is None and e["weight"] is None and near(e["shares_prev"], 1.6 * M) and near(e["weight_chg"], -20), "EPSILON closed")
    check(z["status"] == "New" and near(z["weight"], 0.05) and z["price"] is None, "a note has a weight and no price per share")
    check(p["shares"] == 0.1 * M and p["weight"] is None and p["weight_chg"] is None and p["status"] == "New", "puts: a row of their own, outside the weights")
    text = " ".join(out["notes"])
    check("1.00 USD bn at 2026-09-30 (0.80 at 2026-06-30). New 3, added 1, trimmed 1, exited 1." in text, f"summary ({out['notes'][0]})")
    check("split of ALFA (2 for 1)" in text and "Amended: 2026-09-30 on 2026-11-20, 2026-06-30 on 2026-08-20" in text and "thousands" not in text, f"split and amendments named ({text})")
    check(len([s for s in out["sources"] if "ONE CAPITAL" in s["detail"]]) == 3, "each report used is a source, the replaced one is not")
    check([r["issuer"] for r in C.dispatch("filer_13f", {"filer": "0000000001", "change": "exited"})["results"]] == ["EPSILON SA"], "exits only")
    check(len(C.dispatch("filer_13f", {"filer": "0000000001", "change": "moves"})["results"]) == 6, "all but the unchanged one")


def test_other_managers():
    out = C.dispatch("filer_13f", {"filer": "0001067983", "cik": "2"})
    check_as_of("filer_13f", out, "2026-03-31", "a manager that stopped reporting")
    text = " ".join(out["notes"])
    check([r["value_mn"] for r in out["results"]] == [60, 39.7, 0.3] and "in thousands" in text, f"thousands are seen from the prices: 0.3, 0.1 and 0.05 a share ({out['results']})")
    check("no holdings report for a quarter after 2026-03-31" in text and "only holdings report" in text and out["results"][0]["status"] is None, f"nothing to compare with ({text})")
    check(not H._in_thousands([["c", "", "", "", "SH", 100, 50], ["d", "", "", "", "SH", 100, 60]]), "two cheap stocks prove nothing")
    fails("filer_13f", {"cik": "3"}, "not_covered", "in the report of ONE CAPITAL LP (CIK 1)")
    fails("filer_13f", {"cik": "77"}, "not_covered", "no filer with CIK 77")
    C._cache.clear()
    out = C.dispatch("filer_13f", {"cik": "6"})
    check({r["status"] for r in out["results"]} == {"Not reported"} and all(r["shares_chg"] is None and r["weight_chg"] is None for r in out["results"]) and any("exited 0" in n for n in out["notes"])
          and any("lists no position on 2026-09-30" in n for n in out["notes"]), f"an empty list is no sale of everything ({out['notes']})")
    C._neg.clear()
    fails("filer_13f", {"cik": "77"}, "not_covered", "no filer with CIK 77")                       # asked again while SEC's 404 is remembered
    fails("filer_13f", {"cik": "Buffett"}, "input", "digits only")
    fails("filer_13f", {"change": "moon"}, "input", "Choose the positions")


def test_amendments_and_splits():
    out = C.dispatch("filer_13f", {"cik": "4"})
    check_as_of("filer_13f", out, "2026-09-30", "manager 4")
    rows = {r["ticker"] or r["issuer"]: r for r in out["results"]}
    check(near(sum(r["value_mn"] for r in out["results"]), 0.128) and rows["SPN"]["shares"] == 1050 and rows["NEWCO"]["status"] == "New", f"an amendment that repeats the report does not double it ({out['results']})")
    check(any("filed on 2026-11-19" in n and "repeats the report, so" in n for n in out["notes"]), f"and is named ({out['notes']})")
    check(rows["SPN"]["shares_prev"] == 1000 and rows["SPN"]["status"] == "Added" and near(rows["SPN"]["shares_chg"], 0.05), "a spin-off changes no share count")
    check(rows["THR"]["shares_prev"] == 1500 and rows["THR"]["status"] == "Unchanged", "3 for 2 with the price up 6% is seen")
    check(any("split of THR (1.5 for 1)" in n and "SPN" not in n for n in out["notes"]), "only the real split is named")
    out = C.dispatch("filer_13f", {"cik": "5"})
    check(near(sum(r["value_mn"] for r in out["results"]), 500) and out["results"][0]["issuer"] == "DELTA CO", f"one line in thousands is read as the report it adds to ({out['results']})")
    line = lambda **q: {k: [n, n * 10.0] for k, n in q.items()}  # noqa: E731
    base = line(a=100, b=200, c=300, d=400)
    check(H._amend(base, line(a=50, e=10), 0, 1) == (line(a=150, b=200, c=300, d=400, e=10), False), "more of one position and a new one are added")
    check(H._amend(base, line(a=100, b=201), 0, 1) == (line(a=100, b=201, c=300, d=400), True), "a short repeat corrects its own lines")
    check(H._amend(base, line(a=100, b=200, c=300), 0, 1) == (line(a=100, b=200, c=300), True), "a full one stands for the report: a line it drops is gone")
    check(H._amend(line(a=100), line(a=100, b=5, c=6), 0, 1) == (line(a=100, b=5, c=6), True), "a report of one line that comes back in three")
    first, again = line(a=10, b=20, c=30, d=40, e=50), line(v=50, w=40, x=30, y=20, z=10)
    check(H._amend(first, again, 0, 1) == (again, True), "other keys, the same worth: the report once more")
    check(not H._like_split(0.96, 1.02) and H._like_split(1.5, 0.68), "a nearly unchanged position moved like no split")
    check(H._factor([("2026-08-04", 1.12)], "2026-06-30", "2026-09-30", 1.01) == (1.0, False) and H._factor([("2026-08-04", 1.5)], "2026-06-30", "2026-09-30", 1.4)[0] == 1.5, "a round ratio that no share count followed")
    for r, real in ((2, True), (1.5, True), (1 / 15, True), (25, True), (1.05, True), (1.437, False), (1.067, False), (2.39, False), (41 / 43, False)):
        check(H._is_split(r) is real, f"{r:g} for 1: {'a split' if real else 'a spin-off'}")
    check(H._factor([("2026-06-29", 41 / 43)], "2026-03-31", "2026-06-30", 243 / 490) == (0.5, False) and H._factor([("2026-08-04", 1.437)], "2026-06-30", "2026-09-30", 1.05) == (1.0, False),
          "243 mn shares after 490: a reverse split hides in the spin-off's ratio; 1.05 is none")

    # all managers' shares tell which stocks to look up: here the price did not move
    now, was = ({("00000H100", "", "SH"): ["00000H100", "HALF CO", "COM", "", "SH", n, v]} for n, v in ((50, 10_000), (100, 21_000)))
    seen, H._all_held = H._all_held, lambda periods, load=False: {"2026-09-30": "\n00000H100,20,5000,200,0,0\n", "2026-06-30": "\n00000H100,21,10100,210,0,0\n"}
    try:
        check(H.split_factors(now, was, {}, {"00000H100": "HHH"}, "2026-06-30", "2026-09-30") == ({("00000H100", "", "SH"): 0.5}, []), "halved for everyone: 1 for 2")
    finally:
        H._all_held = seen
    C._cache.clear()
    most, H.SPLITS_MAX = H.SPLITS_MAX, 0
    rows_max, H.ROWS_MAX, H.EXITS_SHOWN = H.ROWS_MAX, 3, 1
    try:
        out = C.dispatch("filer_13f", {"cik": "4"})
        check(out["status"] == "partial" and "2 positions, not checked yet (THREE CO, SPIN CO)" in str(out), f"what is not looked up is named ({out.get('missing')}, {out['notes']})")
        out = C.dispatch("filer_13f", {"filer": "1"})
        check([r["status"] for r in out["results"]].count("Exited") == 1 and len(out["results"]) == 3 and any("2 positions held and 1 of the 1 exited" in n for n in out["notes"]), "a cut list keeps the exits")
    finally:
        H.SPLITS_MAX, H.ROWS_MAX, H.EXITS_SHOWN = most, rows_max, 100
        C._cache.clear()


def test_no_tickers():
    reset()
    with sec(fail="cnsfails"), no_retry_delays():
        out = C.dispatch("filer_13f", {"filer": "0000000001"})
    a = out["results"][0]
    check(out["status"] == "partial" and a["ticker"] is None and a["status"] == "Added", "without tickers the split cannot be looked up")
    check(any("moved like a stock split, not verified: ALPHA INC" in n for n in out["notes"]), f"and the note says so ({out['notes']})")


def test_stock():
    out = C.dispatch("holders_13f", {"symbol": "AAA"})
    check_as_of("holders_13f", out, "2026-09-30", "newest quarter")
    now, was = out["results"]
    check((now["holders"], now["holders_chg"]) == (4, 3) and near(now["shares_mn"], 650e-6), f"150 + 200 + 300 shares, 4 managers ({now})")
    check(near(now["price"], 10) and near(now["value_bn"], 6500e-9, 1e-15) and near(now["calls_mn"], 40e-6) and near(now["puts_mn"], 10e-6) and near(now["put_call"], 0.25), f"10 USD a share; options apart ({now})")
    check(was["date"] == "2026-06-30" and near(was["shares_mn"], 800e-6) and near(was["price"], 6) and was["holders_chg"] is None, "June restated for the split of July")
    check(near(now["shares_chg"], 650 / 800 - 1) and any("2026-06-30 are restated" in n for n in out["notes"]), "against the restated count")
    check(out["data"][0]["x"] == ["2026-06-30", "2026-09-30"] and out["data"][1]["y"] == [1, 4], "oldest first")
    n = len(asked)
    C._cache.clear()
    C.dispatch("holders_13f", {"symbol": "AAA"})
    check(not [u for u in asked[n:] if "form13f.zip" in u], "a quarter is read once")
    check(not [u for u in asked if "evil" in u or "2019q1" in u], "only the SEC's quarterly files")
    n = len(asked)
    token = REFRESH_SINCE.set(time.monotonic_ns())
    try:
        out = C.dispatch("holders_13f", {"symbol": "AAA"})
    finally:
        REFRESH_SINCE.reset(token)
    check(len(out["results"]) == 2 and not [u for u in asked[n:] if u.endswith("form13f.zip") or "cnsfails" in u], f"a forced refresh does not read the large files again ({asked[n:]})")
    many, H.MANY = H.MANY, 1
    two = lambda t: [(r["date"], round(r["shares_mn"] * M), r["holders"]) for r in C.dispatch("holders_13f", {"symbol": t})["results"]]  # noqa: E731
    check(two("CCC") == [("2026-09-30", 100, 2), ("2026-06-30", 100, 1)], f"a new CUSIP goes on from the old one ({two('CCC')})")
    check(two("SSS") == [("2026-09-30", 30, 1), ("2026-06-30", 20, 1)], f"a ticker that changed hands: only its present owner ({two('SSS')})")
    H.MANY = many
    check(two("SPN") == [("2026-09-30", 100, 1), ("2026-06-30", 100, 1)] and two("HHH") == [("2026-09-30", 50, 1), ("2026-06-30", 50, 1)], f"spin-off 1.437: nothing; halved with a spin-off: 1 for 2 ({two('HHH')})")
    check(two("RRR") == [("2026-09-30", 70, 1)], f"an amendment that repeats the report counts once ({two('RRR')})")
    listed, listed_at = H._listed, H._listed_at
    rows = lambda *x: "\n" + "\n".join(f"{c},{m},{n},{px},0,0" for c, m, n, px in x) + "\n"  # noqa: E731
    try:
        def known(name, old, now, before, code="30231G102"):
            H._listed = lambda: {"30299X105": ["XOM", "20261116", name]}
            H._listed_at = lambda period: {code: ["XOM", "20260616", old]}
            return H._cusips("XOM", [{"period": "2026-09-30", "rows": now}, {"period": "2026-06-30", "rows": before}])
        new, old = "30299X105", "30231G102"
        check(known("EXXONMOBIL CORP", "EXXON MOBIL CORP", rows((new, 4000, 2600, 100)), rows((new, 398, 52, 100), (old, 3870, 2658, 100))) == [new, old], "398 managers beside 3,870: the change was under way")
        check(known("EXXONMOBIL CORP", "EXXON MOBIL CORP", rows((new, 4000, 2600, 100)), rows((new, 38, 52, 100), (old, 3870, 2658, 100))) == [new, old], "a name written apart")
        check(known("NEW NAME INC", "OLD THING CO", rows((new, 1600, 600, 90)), rows((old, 1655, 630, 90))) == [new, old], "another name, the same shares passed on")
        check(known("NEW NAME INC", "OLD THING CO", rows((new, 1600, 600, 90)), rows((old, 1655, 90, 90))) == [new], "another name and other shares: another company")
        H._listed_at = lambda period: {old: ["XOM", "20260316", "NEW CO"]} if period == "2026-03-31" else {new: ["XOM", "20260616", "NEW CO"]}
        check(H._cusips("XOM", [{"period": p, "rows": r} for p, r in (("2026-09-30", rows((new, 198, 74, 17))), ("2026-06-30", rows((new, 20, 72, 4), (old, 189, 200, 4))), ("2026-03-31", rows((old, 252, 301, 4))))]) == [new, old],
              "a quarter whose file lacks the old CUSIP: the one before has it")
        check(known("DFA GROUP", "DIMENSIONAL TR", rows((new, 74, 19, 44.45), (old, 1052, 738, 44.45)), rows((old, 1215, 865, 44.36))) == [new, old], "side by side at one price: the same stock")
        check(known("SUPER INC", "SUPER PHARMA", rows((new, 350, 125, 36), (old, 297, 57, 43)), rows((old, 334, 60, 46))) == [new], "held side by side: two companies")
    finally:
        H._listed, H._listed_at = listed, listed_at
    fails("holders_13f", {"symbol": "ZZZZ"}, "not_covered", "no CUSIP for ZZZZ")
    fails("holders_13f", {"symbol": "NONE"}, "not_covered", "No manager reports NONE")
    refused("holders_13f", {"symbol": "SAP.DE"}, "not_covered")


def test_holders():
    """Each manager's own shares at the last two quarter ends."""
    reset()
    with sec():
        out, first = C.dispatch("top_holders", {"symbol": "AAA"}), C.dispatch("holder_moves", {"symbol": "AAA"})
    check_as_of("top_holders", out, "2026-09-30", "newest quarter")
    check_as_of("holder_moves", first, "2026-09-30", "newest quarter")
    rows = {r["holder"]: r for r in out["results"]}
    one = rows["MANAGER 1"]
    check([r["holder"] for r in out["results"]][:3] == ["MANAGER 3", "MANAGER 2", "MANAGER 1"], f"largest first ({list(rows)})")
    check(one["_text"] == {"holder": "Manager 1"}, f"read in words, kept as filed ({one})")
    check((one["shares"], one["shares_prev"], one["change"], one["status"]) == (150, 800, -650, "Trimmed") and near(one["change_pct"], -0.8125), f"June in shares of after the split ({one})")
    check(near(one["pct_out"], 0.15) and one["value_usd"] == 1500 and one["cik"].lstrip("0") == "1", f"150 of 1,000 shares, 1,500 USD ({one})")
    check(all(rows[m]["status"] == "New filer" and rows[m]["change"] is None and rows[m]["shares_prev"] is None for m in ("MANAGER 2", "MANAGER 3")), "no report in June: no purchase is read from it")
    reset()
    with sec(sets={"01sep2026-30nov2026": SEP2, "01jun2026-31aug2026": JUN2}):
        rows = {r["holder"]: r for show in ("largest", "sold", "out") for r in C.dispatch("top_holders", {"symbol": "AAA", "show": show})["results"]}
        moves, top = C.dispatch("holder_moves", {"symbol": "AAA"}), C.dispatch("top_holders", {"symbol": "AAA"})
        was = C.dispatch("holders_13f", {"symbol": "AAA"})
        shown = {k: [r["holder"] for r in C.dispatch("top_holders", {"symbol": "AAA", "show": k})["results"]] for k in ("bought", "sold", "new", "out")}
    check_as_of("top_holders", top, "2026-09-30", "a manager that reports nothing now")
    check_as_of("holder_moves", moves, "2026-09-30", "a manager that reports nothing now")
    check(rows["MANAGER 1"]["change"] == 50 and rows["MANAGER 1"]["status"] == "Added", f"150 against 50 before a 2-for-1 split ({rows['MANAGER 1']})")
    check(shown == {"bought": ["MANAGER 2", "MANAGER 1"], "sold": ["MANAGER 9"], "new": ["MANAGER 2"], "out": ["MANAGER 9"]}, f"each list ({shown})")
    check(rows["MANAGER 9"]["shares"] == 0 and rows["MANAGER 9"]["change"] == -120, "it reports other stock now: sold out")
    check("MANAGER 6" not in {r["holder"] for r in moves["results"]} and any("Manager 6 (0.0 mn shares the quarter before) now reports no position" in n for n in moves["notes"]), f"an empty report is no sale ({moves['notes']})")
    check([r["change"] for r in moves["results"]] == [200, 50, -120] and list(moves["data"][0]["x"]) == [0.2, 0.05, -0.12], f"bars, in thousand shares ({moves['data'][0]['x']})")
    check({s["name"] for s in top["sources"] if "SEC" in s["name"]} == {"SEC EDGAR"} and {s["name"] for s in moves["sources"] if "SEC" in s["name"]} == {"SEC EDGAR"}, f"unified SEC EDGAR source ({top['sources']})")
    # multi-seller order (largest sellers first) and clean short y-axis / quarter x-axis labels
    old_sides = H.sides
    H.sides = lambda sym: {
        "rows": [
            {"holder": "UBS AM, a distinct business unit of UBS ASSET MANAGEMENT AMERICAS LLC", "cik": "10", "shares": 5_000_000, "shares_prev": 1_000_000, "change": 4_000_000, "change_pct": 4.0, "status": "Added"},
            {"holder": "ARROWSTREET CAPITAL, LIMITED PARTNERSHIP", "cik": "11", "shares": 2_000_000, "shares_prev": 14_000_000, "change": -12_000_000, "change_pct": -0.857, "status": "Trimmed"},
            {"holder": "SUSQUEHANNA INTERNATIONAL GROUP, LLP", "cik": "12", "shares": 8_000_000, "shares_prev": 13_000_000, "change": -5_000_000, "change_pct": -0.385, "status": "Trimmed"},
        ],
        "period": "2026-09-30", "prev": "2026-06-30", "split": False, "outstanding": 1e9, "outstanding_now": 1e9, "outstanding_day": "2026-09-30", "shares": 15e6, "shares_prev": 28e6, "change": -0.46, "gone": [],
    }
    try:
        m2 = C.dispatch("holder_moves", {"symbol": "AAA"})
    finally:
        H.sides = old_sides
    check(list(m2["data"][0]["x"]) == [4.0, -12.0, -5.0], f"buyers descending, then sellers descending ({m2['data'][0]['x']})")
    check(list(m2["data"][0]["y"]) == ["UBS AM", "Arrowstreet Capital", "Susquehanna…"] and all(len(y) <= 25 for y in m2["data"][0]["y"]), f"concise clean y labels without mid-word clip ({m2['data'][0]['y']})")
    check(m2["layout"]["xaxis"]["title"]["text"] == "Share change (mn), Q2–Q3 2026", f"compact quarter x-axis title ({m2['layout']['xaxis']['title']})")
    pale = next(t for t in was["data"] if "non-reporting managers" in t["name"])
    check(was["notes"][0].startswith("The grey part of the latest bar is not a sale. Manager 6") and pale["y"][:-1] == [None] * (len(pale["y"]) - 1) and pale["y"][-1] > 0 and was["layout"]["barmode"] == "stack",
          f"the count by quarter shows them apart ({was['notes']})")
    d = H.sides("AAA")
    check(near(d["change"], (150 + 200) / (100 + 120) - 1), f"the total moves by those with a report on both sides only ({d['change']})")
    fails("top_holders", {"symbol": "AAA", "show": "x"}, "input", "Choose what to show")
    refused("top_holders", {"symbol": "SAP.DE"}, "not_covered")
    refused("holder_moves", {"symbol": "SAP.DE"}, "not_covered")


def test_budget_and_damage():
    reset()
    left, C.time_left = C.time_left, lambda cap=None: 10.0
    try:
        with sec():
            out = C.dispatch("holders_13f", {"symbol": "AAA"})
    finally:
        C.time_left = left
    check_as_of("holders_13f", out, "2026-09-30", "first quarter only")
    check(out["status"] == "partial" and len(out["results"]) == 1, "no older file is begun without the time for it")
    for what, bad in (("not a ZIP", b"<html>busy</html>" * 9), ("other columns", data_set("30-SEP-2026", [("a1", "12-NOV-2026", "13F-HR", "1", None)], [("a1", AAA, 1, 1)], head="A\tB"))):
        reset()
        with sec(sets=dict.fromkeys(SETS, bad)), no_retry_delays():
            fails("holders_13f", {"symbol": "AAA"}, "upstream", "unreadable Form 13F data set")
        for broken, date in (("01sep2026-30nov2026", "2026-06-30"), ("01jun2026-31aug2026", "2026-09-30")):
            reset()
            with sec(sets={**SETS, broken: bad}), no_retry_delays():
                out = C.dispatch("holders_13f", {"symbol": "AAA"})
            check(out["status"] == "partial" and out["as_of"] == date and len(out["results"]) == 1, f"{what}: the other quarter stays ({out['status']}, {out['as_of']})")
    check(HTTP.provider_of("https://www.sec.gov/files/structureddata/data/form-13f-data-sets/01sep2026-30nov2026_form13f.zip") == "sec_13f"
          and HTTP.provider_of("https://www.sec.gov/files/other_form13f.zip") != "sec_13f", "the policy covers only those files")


def test_cover_count():
    """The share count nearest the quarter end, not today's: CVI had 100.5 mn at the end of October 2026 and 122.8 mn in December."""
    get, disk, cik = H.sec_events._get, C.cached_disk, H.sec_events.cik_for
    facts = lambda *rows: {"units": {"shares": [{"end": d, "val": n, "filed": d} for d, n in rows]}}  # noqa: E731
    C.cached_disk, H.sec_events.cik_for = lambda name, ttl, fn, **k: fn(), lambda sym: "0000000001"
    try:
        H.sec_events._get = lambda url, parse=None: facts(("2026-07-24", 90.0), ("2026-10-30", 100.0), ("2026-12-31", 120.0))
        check(COVER("CVI", "2026-09-30", [], 122.0) == (100.0, "2026-10-30"), "the cover nearest the quarter end")
        check(COVER("CVI", "2026-09-30", [("2026-11-15", 2.0)], 200.0) == (200.0, "2026-10-30"), "in shares of after a later split")
        check(COVER("CVI", "2026-09-30", [], 1000.0) is None, "a count of something else is not used")
        H.sec_events._get = lambda url, parse=None: facts(("2011-04-29", 100.0))
        check(COVER("BRK-B", "2026-09-30", [], 100.0) is None, "nor one of 2011")

        def missing(url, parse=None):
            raise C.CompositeError("not found", kind="not_covered")
        H.sec_events._get = missing
        check(COVER("META", "2026-09-30", [], 100.0) is None, "several classes: no single count on the cover")
    finally:
        H.sec_events._get, C.cached_disk, H.sec_events.cik_for = get, disk, cik
    d = {"outstanding": 100e6, "outstanding_now": 122e6, "outstanding_day": "2026-10-30"}
    check("122.0 mn shares now, 100.0 mn on 2026-10-30" in H._count_changed(d) and H._count_changed(dict(d, outstanding_now=101e6)) == "", "a count that changed since is named")


if __name__ == "__main__":
    COVER, H._cover_count = H._cover_count, lambda *a: None
    H._outstanding = lambda sym: 1000.0
    H.valuation._splits = lambda sym, ttl=0: SPLITS.get(sym, [])
    today, C._today = C._today, lambda: H.dt.date(2026, 12, 22)
    reset()
    with sec():
        test_manager()
        test_other_managers()
        test_amendments_and_splits()
        test_stock()
    test_no_tickers()
    test_holders()
    test_cover_count()
    test_budget_and_damage()
    done("test_13f")
