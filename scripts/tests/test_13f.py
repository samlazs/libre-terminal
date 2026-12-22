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
"""

import io
import json
import re
import zipfile

from _common import check, check_as_of, done, refused

import composite as C
from _fixtures import FakeResponse, _installed, make_answer, no_retry_delays
from composite.core import http as HTTP
from composite.equity import holdings_13f as H
from composite.equity import shorts

M = 1_000_000
ALFA, BETA, GAMMA, DELT, ZETA, EPSI = "00000A101", "00000B108", "00000G107", "00000D105", "00000ZAB1", "00000E103"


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
    3: ("THREE HOLDINGS", [("13F-NT", "0000000003-26-000001", "2026-11-13", "2026-09-30", cover(others=[("ONE CAPITAL LP", "0000000001")]), "")]),
}
FTD_PAGE = "".join(f'<a href="/files/data/fails-deliver-data/cnsfails2026{p}.zip">x</a>' for p in ("10a", "10b", "11a", "11b"))
SPLITS = {"ALFA": [("2026-08-10", 2.0)], "AAA": [("2026-07-15", 2.0)]}


def zipped(**members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, text in members.items():
            z.writestr(n, text)
    return buf.getvalue()


FTD = zipped(**{"cnsfails.txt": "SETTLEMENT DATE|CUSIP|SYMBOL|QUANTITY (FAILS)|DESCRIPTION|PRICE\n" + "".join(
    f"20261116|{c}|{t}|10|X|1.00\n" for c, t in ((ALFA, "ALFA"), (BETA, "BETA"), (DELT, "DELT"), (EPSI, "EPSI"), ("00000X109", "AAA"), ("00000Y107", "NONE"))) + "Trailer record count 6\n"})


def data_set(period, subs, info, head="ACCESSION_NUMBER\tINFOTABLE_SK\tNAMEOFISSUER\tTITLEOFCLASS\tCUSIP\tFIGI\tVALUE\tSSHPRNAMT\tSSHPRNAMTTYPE\tPUTCALL\tINVESTMENTDISCRETION\tOTHERMANAGER"):
    """subs: (accession, filed, form, cik, period or None[, amendment type]); info: (accession, cusip, value, shares[, type, put/call])."""
    return zipped(**{
        "SUBMISSION.tsv": "ACCESSION_NUMBER\tFILING_DATE\tSUBMISSIONTYPE\tCIK\tPERIODOFREPORT\n" + "".join(f"{a}\t{d}\t{f}\t{c}\t{p or period}\n" for a, d, f, c, p, *_ in subs),
        "COVERPAGE.tsv": "ACCESSION_NUMBER\tREPORTCALENDARORQUARTER\tISAMENDMENT\tAMENDMENTNO\tAMENDMENTTYPE\n" + "".join(f"{s[0]}\t{period}\t\t\t{s[5] if len(s) > 5 else ''}\n" for s in subs),
        "INFOTABLE.tsv": head + "\n" + "".join(f"{a}\t1\tX\tCOM\t{c}\t\t{v}\t{n}\t{(k or ['SH'])[0]}\t{k[1] if len(k) > 1 else ''}\tSOLE\t\n" for a, c, v, n, *k in info)})


AAA = "00000X109"
SEP = data_set("30-SEP-2026", [("a1", "12-NOV-2026", "13F-HR", "1", None), ("a2", "13-NOV-2026", "13F-HR", "2", None), ("a3", "13-NOV-2026", "13F-HR", "3", None),
                               ("a4", "13-NOV-2026", "13F-HR", "4", None), ("a5", "14-NOV-2026", "13F-HR", "5", None), ("a6", "20-NOV-2026", "13F-HR/A", "5", None, "RESTATEMENT"),
                               ("a7", "14-NOV-2026", "13F-HR", "7", "30-JUN-2026"), ("a8", "14-NOV-2026", "13F-NT", "8", None), ("a9", "21-NOV-2026", "13F-HR/A", "1", None, "NEW HOLDINGS")],
               [("a1", AAA, 1000, 100), ("a1", AAA, 500, 50), ("a1", AAA, 400, 40, "SH", "Call"), ("a1", AAA, 100, 10, "SH", "PUT"), ("a1", AAA, 900, 900, "PRN"),
                ("a2", AAA.lower(), 2000, 200), ("a3", AAA, 3, 300), ("a4", AAA, 2000, 4_000_000),
                ("a5", AAA, 9990, 999),                                    # replaced by a6, which no longer holds it
                ("a6", "00000Y999", 100, 10), ("a7", AAA, 9990, 999), ("a8", AAA, 9990, 999), ("a9", "00000Y999", 100, 10)])
JUN = data_set("30-JUN-2026", [("b1", "12-AUG-2026", "13F-HR", "1", None)], [("b1", AAA, 4800, 400)])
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
            return FakeResponse(FTD)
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
    HTTP.reset_outbound()
    for pat in ("sec13f*", "sec_13f*", "sec_cusip*", "sec_submissions*"):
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
    fails("filer_13f", {"cik": "Buffett"}, "input", "digits only")
    fails("filer_13f", {"change": "moon"}, "input", "Choose the positions")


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
    check(near(now["price"], 10) and near(now["value_bn"], 6500e-9, 1e-15) and near(now["calls_mn"], 40e-6) and near(now["puts_mn"], 10e-6) and near(now["put_call"], 0.25), "10 USD a share; options apart")
    check(was["date"] == "2026-06-30" and near(was["shares_mn"], 800e-6) and near(was["price"], 6) and was["holders_chg"] is None, "June restated for the split of July")
    check(near(now["shares_chg"], 650 / 800 - 1) and any("2026-06-30 are restated" in n for n in out["notes"]), "against the restated count")
    check(out["data"][0]["x"] == ["2026-06-30", "2026-09-30"] and out["data"][1]["y"] == [1, 4], "oldest first")
    n = len(asked)
    C._cache.clear()
    C.dispatch("holders_13f", {"symbol": "AAA"})
    check(not [u for u in asked[n:] if "form13f.zip" in u], "a quarter is read once")
    check(not [u for u in asked if "evil" in u or "2019q1" in u], "only the SEC's quarterly files")
    fails("holders_13f", {"symbol": "ZZZZ"}, "not_covered", "no CUSIP for ZZZZ")
    fails("holders_13f", {"symbol": "NONE"}, "not_covered", "No manager reports NONE")
    refused("holders_13f", {"symbol": "SAP.DE"}, "not_covered")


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
        with sec(sets={**SETS, "01sep2026-30nov2026": bad}), no_retry_delays():
            fails("holders_13f", {"symbol": "AAA"}, "upstream", "unreadable Form 13F data set")
    check(HTTP.provider_of("https://www.sec.gov/files/structureddata/data/form-13f-data-sets/01sep2026-30nov2026_form13f.zip") == "sec_13f"
          and HTTP.provider_of("https://www.sec.gov/files/other_form13f.zip") != "sec_13f", "the policy covers only those files")


if __name__ == "__main__":
    H.valuation._splits = lambda sym, ttl=0: SPLITS.get(sym, [])
    today, C._today = C._today, lambda: H.dt.date(2026, 12, 22)
    reset()
    with sec():
        test_manager()
        test_other_managers()
        test_stock()
    test_no_tickers()
    test_budget_and_damage()
    done("test_13f")
