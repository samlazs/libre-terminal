"""SEC EDGAR ownership feeds (composite/equity/sec_events.py), offline. Every expected figure is worked by hand:

/x/insider_buys, filing day 2026-12-04 (daily form index), original Form 4 filings:
  A  CFO buys 5,000 at 42.10                         -> value 5,000 x 42.10 = 210,500; price 42.10
  B  director and 10% owner: 10,000 at 10.00 + 5,000 at 11.00
                                                     -> shares 15,000; value 100,000 + 55,000 = 155,000; price 155,000 / 15,000 = 10.3333...
  C  a sale (code S) only                            -> no purchase
  D  50 at 20.00                                     -> value 1,000: under the 100,000 screen, shown with min_value 0
  E  1,000 bought, no price                          -> value blank: left out, counted in a note
  a 4/A amendment and a 10-K line are not read; A's line appears twice in the index (two filers) and is read once.
Filing day 2026-12-03: F  3,000 at 100.00 -> 300,000.
/x/schedule_13d (AAPL): SCHEDULE 13G 7.48% / 1,099,168,953 shares (item 4); SCHEDULE 13D/A with two joint filers, 27.93% and
  10.00% (the larger stake is the group's); SC 13G/A (before December 2024): the filer from the header, 5.9% / 905,560,000 shares from the
  words of its cover page; blank with a note where the page does not say them so. One row a holder, whatever name it files under; older than three years: under All.
/x/form_144 (AAPL): Khan proposes 1,000 shares worth 250,000 of 50,000,000 outstanding -> 250.00 a share, 0.002%; sold 400 + 600 = 1,000 in three months.
  Two classes in one notice are two rows (2,000 for 100,000 = 50.00; 10 for 30 = 3.00). A notice of Apple selling another company's stock is left out.
"""

import json
import re
import threading
import time

from _common import check, check_as_of, done, refused

import composite as C
import valuation
from composite.equity import insiders
from _fixtures import no_retry_delays, serve
from composite.core import contract as K
from composite.equity import sec_events as S


def near(a, b, tol=1e-9):
    return a is not None and b is not None and abs(a - b) <= tol


def form4(code_rows, owner="Doe Jane", rel="<isOfficer>1</isOfficer><officerTitle>CFO</officerTitle>", ticker="ABC", issuer="ABC Corp"):
    lots = "".join(
        f"<nonDerivativeTransaction><securityTitle><value>Common Stock</value></securityTitle>"
        f"<transactionDate><value>{d}</value></transactionDate><transactionCoding><transactionFormType>4</transactionFormType>"
        f"<transactionCode>{c}</transactionCode></transactionCoding><transactionAmounts><transactionShares><value>{sh}</value></transactionShares>"
        + (f"<transactionPricePerShare><value>{px}</value></transactionPricePerShare>" if px is not None else "<transactionPricePerShare><footnoteId id=\"F1\"/></transactionPricePerShare>")
        + "<transactionAcquiredDisposedCode><value>A</value></transactionAcquiredDisposedCode></transactionAmounts></nonDerivativeTransaction>"
        for c, sh, px, d in code_rows)
    return (f"<SEC-DOCUMENT>x\n<SEC-HEADER>h</SEC-HEADER>\n<DOCUMENT>\n<TYPE>4\n<TEXT>\n<XML>\n<?xml version=\"1.0\"?>\n<ownershipDocument>"
            f"<documentType>4</documentType><issuer><issuerCik>0000000999</issuerCik><issuerName>{issuer}</issuerName>"
            f"<issuerTradingSymbol>{ticker}</issuerTradingSymbol></issuer><reportingOwner><reportingOwnerId><rptOwnerCik>1</rptOwnerCik>"
            f"<rptOwnerName>{owner}</rptOwnerName></reportingOwnerId><reportingOwnerRelationship>{rel}</reportingOwnerRelationship>"
            f"</reportingOwner><nonDerivativeTable>{lots}</nonDerivativeTable></ownershipDocument>\n</XML>\n</TEXT>\n</DOCUMENT>\n</SEC-DOCUMENT>")


HEAD = ("Description:           Daily Index of EDGAR Dissemination Feed by Form Type\n\n"
        "Form Type   Company Name                                                  CIK         Date Filed  File Name\n"
        + "-" * 120 + "\n")


def idx_line(form, name, cik, day, acc):
    return f"{form:<17}{name:<62}{cik:<12}{day:<12}edgar/data/{cik}/{acc}.txt\n"


DAY4 = HEAD + "".join([
    idx_line("10-K", "SOMECO", 500, "20261204", "0000000500-26-000001"),
    idx_line("4", "ABC Corp", 111, "20261204", "0000000001-26-000001"),
    idx_line("4", "Doe Jane", 7001, "20261204", "0000000001-26-000001"),          # same filing under its reporting owner
    idx_line("4", "BIG HOLDINGS INC /DE/", 222, "20261204", "0000000002-26-000002"),
    idx_line("4", "SELLCO", 333, "20261204", "0000000003-26-000003"),
    idx_line("4", "TINY INC", 444, "20261204", "0000000004-26-000004"),
    idx_line("4", "NOPRICE INC", 555, "20261204", "0000000005-26-000005"),
    idx_line("4/A", "ABC Corp", 111, "20261204", "0000000001-26-000009"),
])
DAY3 = HEAD + idx_line("4", "OLDER CO", 666, "20261203", "0000000006-26-000006")
DOCS = {
    "0000000001-26-000001": form4([("P", "5000", "42.10", "2026-12-02")]),
    "0000000002-26-000002": form4([("P", "10000", "10.00", "2026-12-01"), ("P", "5000", "11.00", "2026-12-02"), ("A", "999", "0", "2026-12-02")],
                                  owner="Big Holder", rel="<isDirector>1</isDirector><isTenPercentOwner>1</isTenPercentOwner>",
                                  ticker="big", issuer="Big Holdings Inc"),
    "0000000003-26-000003": form4([("S", "7000", "55.00", "2026-12-03")]),
    "0000000004-26-000004": form4([("P", "50", "20.00", "2026-12-03")], ticker="n/a"),
    "0000000005-26-000005": form4([("P", "1000", None, "2026-12-03")], ticker="NOP"),
    "0000000006-26-000006": form4([("P", "3000", "100.00", "2026-12-02")], ticker="OLD"),
}
LISTING = {"directory": {"item": [{"name": "company.20261204.idx"}, {"name": "form.20261203.idx"}, {"name": "form.20261204.idx"},
                                  {"name": "master.20261204.idx"}]}}


def doc_for(url):
    acc = url.rsplit("/", 1)[-1][:-4]
    return DOCS.get(acc, "http404")


ROUTES4 = {r"daily-index/\d{4}/QTR\d/index\.json": LISTING, r"form\.20261204\.idx": DAY4, r"form\.20261203\.idx": DAY3,
           r"/Archives/edgar/data/\d+/\d{10}-\d{2}-\d{6}\.txt$": doc_for}


def clear_disk():
    if C.CACHE_DIR.exists():
        for pat in ("sec_form4_*.json", "sec_13dg*_*.json", "sec_144_*.json", "sec_company_tickers.json", "sec_submissions_*.json"):
            for f in C.CACHE_DIR.glob(pat):
                f.unlink()


def run(view, params, routes, disk=True):
    C._cache.clear()
    if disk:
        clear_disk()
    with no_retry_delays(), serve(routes) as rec:
        out = C.dispatch(view, dict(params))
    return out, rec


# ---- the outbound policy: SEC fair access (declared User-Agent with a contact, under 10 requests a second, no 429 retry)
pol = C.PROVIDERS[S.PROVIDER]
check("@" in pol["ua"] and "example.com" not in pol["ua"] and "LibreTerminal/" in pol["ua"]
      and pol["max_concurrency"] <= 4 and pol["min_interval"] >= 0.1 and 429 not in pol["retry_on"]
      and pol["cooldown_on_429"] >= 600, f"SEC policy: declared UA, polite rate ({pol})")
check(K.budget_for("insider_buys") == K.SLOW_BUDGET_S == 65.0, "insider_buys uses the 65 s slow budget")

# ---- parsing by hand
check(S.parse_index(DAY4) == [("0000000001-26-000001", "111", "2026-12-04"), ("0000000002-26-000002", "222", "2026-12-04"),
                              ("0000000003-26-000003", "333", "2026-12-04"), ("0000000004-26-000004", "444", "2026-12-04"),
                              ("0000000005-26-000005", "555", "2026-12-04")], f"index: Form 4 originals once each ({S.parse_index(DAY4)})")
a = S.parse_form4(DOCS["0000000001-26-000001"])
check(a["shares"] == 5000 and near(a["value_usd"], 210_500.0, 1e-6) and near(a["price"], 42.10, 1e-9), f"5,000 x 42.10 = 210,500 ({a})")
check(a["role"] == "CFO" and a["insider"] == "Doe Jane" and a["ticker"] == "ABC" and a["trade_date"] == "2026-12-02", "owner, role, ticker, date")
b = S.parse_form4(DOCS["0000000002-26-000002"])
check(b["shares"] == 15000 and near(b["value_usd"], 155_000.0, 1e-6) and near(b["price"], 155_000 / 15_000) and abs(b["price"] - 10.3333) < 1e-4
      and b["lots"] == 2, f"two lots: 15,000 shares, 155,000, average 10.3333 (the grant A left out) ({b})")
check(b["role"] == "Director, 10% owner" and b["ticker"] == "BIG", "roles joined, ticker upper case")
check(S.parse_form4(DOCS["0000000003-26-000003"]) is None, "a sale is no purchase")
e = S.parse_form4(DOCS["0000000005-26-000005"])
check(e["shares"] == 1000 and e["value_usd"] is None and e["price"] is None, "no price: value blank, never guessed")
check(S.parse_form4("<html>not a form</html>") is None and S.parse_form4("") is None, "not a Form 4")
check(S.parse_form4("\ufeff" + DOCS["0000000001-26-000001"])["shares"] == 5000, "Form 4 XML with UTF-8 BOM parses")

try:
    # ---- the view: one filing day, the 100k screen, newest first, value order within a day
    out, rec = run("insider_buys", {}, ROUTES4)
    rows = out["results"]
    check([r["ticker"] for r in rows] == ["ABC", "BIG"], f"purchases of 100,000 USD and more ({[r['ticker'] for r in rows]})")
    check(near(rows[0]["value_usd"], 210_500.0, 1e-6) and rows[0]["shares"] == 5000 and near(rows[0]["price"], 42.10)
          and rows[0]["filing_date"] == "2026-12-04" and rows[0]["trade_date"] == "2026-12-02" and rows[0]["role"] == "CFO",
          f"row A ({rows[0]})")
    check(rows[0]["document_url"] == "https://www.sec.gov/Archives/edgar/data/111/000000000126000001/0000000001-26-000001-index.htm",
          f"link to the filing index ({rows[0]['document_url']})")
    check(near(rows[1]["value_usd"], 155_000.0, 1e-6), "row B value 155,000")
    check(out.get("status") != "partial" and any("without a price" in n for n in out.get("notes") or []),
          f"complete; the unpriced purchase is noted ({out.get('status')}, {out.get('notes')})")
    check(out["sources"][0]["name"] == "SEC EDGAR" and out.get("currency") == "USD", "source and currency")
    check_as_of("insider_buys", out, "2026-12-04", "one day")
    check(not any("0000000001-26-000009" in u or "0000000500" in u for u in rec.urls), "4/A and 10-K never read")
    check(sum(1 for u in rec.urls if u.endswith("0000000001-26-000001.txt")) == 1, "a filing listed twice is read once")

    # ---- saved per day: a second request reads no Form 4 again; min_value 0 shows the small buy
    out, rec = run("insider_buys", {"min_value": "0"}, ROUTES4, disk=False)
    check([r["ticker"] for r in out["results"]] == ["ABC", "BIG", None] and not any(u.endswith(".txt") for u in rec.urls),
          f"min_value 0 from the saved day, no document read again ({[r['ticker'] for r in out['results']]})")

    # ---- two filing days
    out, rec = run("insider_buys", {"days": "2"}, ROUTES4)
    check([(r["filing_date"], r["ticker"]) for r in out["results"]] == [("2026-12-04", "ABC"), ("2026-12-04", "BIG"), ("2026-12-03", "OLD")]
          and near(out["results"][2]["value_usd"], 300_000.0, 1e-6), f"two days, newest first ({out['results']})")
    check_as_of("insider_buys", out, "2026-12-04", "two days")

    # ---- a day read a few at a time: partial, then continued where it stopped
    saved_cap = S.READ_CAP
    S.READ_CAP = 2
    try:
        out, rec = run("insider_buys", {}, ROUTES4)
        check(out.get("status") == "partial" and any("remaining 3 of 5" in n for n in out.get("notes") or [])
              and ") just now" not in str(out),
              f"unfinished day: partial, 3 of 5 left ({out.get('status')}, {out.get('notes')})")
        check(sum(1 for u in rec.urls if u.endswith(".txt")) == 2, "at most READ_CAP documents read")
        check(out["scan"] == {"read": 2, "total": 5, "pct": 40.0} and out["notes"][0].startswith("Scan 40.0% complete: 2 of 5 Form 4 filings read."),
              f"progress of the scan: 2 of 5 = 40% ({out['scan']}, {out['notes'][0]})")
        out, rec = run("insider_buys", {"min_value": "0"}, ROUTES4, disk=False)
        check(out["scan"] == {"read": 4, "total": 5, "pct": 80.0}, f"the next request goes on: 80% ({out['scan']})")
        clear_disk()
        run("insider_buys", {}, ROUTES4)
        out, rec = run("insider_buys", {}, ROUTES4, disk=False)
        out, rec = run("insider_buys", {}, ROUTES4, disk=False)
        check(out.get("status") != "partial" and [r["ticker"] for r in out["results"]] == ["ABC", "BIG"],
              f"continued on later requests until complete ({out.get('status')})")
    finally:
        S.READ_CAP = saved_cap

    out, _ = run("insider_buys", {}, ROUTES4)
    check(out["scan"] == {"read": 5, "total": 5, "pct": 100.0} and not any("Scan" in n for n in out.get("notes") or []), f"a whole day: 100%, no progress note ({out['scan']})")
    check("Open-market or private purchases" in out["convention"], "code P is not only open-market")

    # ---- a document EDGAR refuses: counted in a note, not shown as data
    routes = dict(ROUTES4)
    routes[r"/Archives/edgar/data/\d+/\d{10}-\d{2}-\d{6}\.txt$"] = lambda u: "http404" if "000000000226000002" in u or u.endswith("0000000002-26-000002.txt") else doc_for(u)
    out, _ = run("insider_buys", {}, routes)
    check([r["ticker"] for r in out["results"]] == ["ABC"] and any("could not be read" in n for n in out.get("notes") or []),
          f"refused document noted ({out.get('notes')})")

    # ---- concurrency: simultaneous requests serialize per day without duplicating EDGAR reads or clobbering saved state
    def run_concurrent(params_list):
        C._cache.clear()
        clear_disk()
        routes_slow = dict(ROUTES4)
        routes_slow[r"/Archives/edgar/data/\d+/\d{10}-\d{2}-\d{6}\.txt$"] = lambda u: (time.sleep(0.02), doc_for(u))[1]
        got = [None] * len(params_list)
        errs = []

        def worker(i, p):
            try:
                got[i] = C.dispatch("insider_buys", dict(p))
            except Exception as exc:  # noqa: BLE001
                errs.append(exc)

        with no_retry_delays(), serve(routes_slow) as rec:
            ts = [threading.Thread(target=worker, args=(i, p)) for i, p in enumerate(params_list)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
        check(not errs, f"concurrent insider_buys raised: {errs}")
        return got, rec

    got2, rec2 = run_concurrent([{"min_value": "100000"}, {"min_value": "200000"}])
    txts2 = [u for u in rec2.urls if u.endswith(".txt")]
    check(len(txts2) == 5 and len(set(txts2)) == 5 and [r["ticker"] for r in got2[0]["results"]] == ["ABC", "BIG"]
          and [r["ticker"] for r in got2[1]["results"]] == ["ABC"],
          f"concurrent full day: 5 unique .txt fetches (got {len(txts2)})")

    saved_cap = S.READ_CAP
    S.READ_CAP = 2
    try:
        got_cap, rec_cap = run_concurrent([{"min_value": "100000"}, {"min_value": "0"}])
        txts_cap = [u for u in rec_cap.urls if u.endswith(".txt")]
        saved_day = json.loads(S._day_path("20261204").read_text(encoding="utf-8"))
        check(len(txts_cap) == 4 and len(set(txts_cap)) == 4 and len(saved_day["v"]) == 4,
              f"concurrent READ_CAP=2: 4 distinct filings fetched and all 4 preserved on disk ({len(txts_cap)}, {len(saved_day['v'])})")
    finally:
        S.READ_CAP = saved_cap

    # ---- multi-day partial: one failing day keeps the working day and sets as_of from it
    routes_p = dict(ROUTES4)
    routes_p[r"form\.20261203\.idx"] = "http5xx"
    out_p, _ = run("insider_buys", {"days": "2"}, routes_p)
    check(out_p.get("status") == "partial" and [r["ticker"] for r in out_p["results"]] == ["ABC", "BIG"]
          and out_p.get("as_of") == "2026-12-04" and any("2026-12-03 could not be read" in n for n in out_p["notes"]), f"partial multi-day keeps surviving day ({out_p.get('status')}, {out_p.get('as_of')})")

    # ---- bad input
    for bad in ({"days": "4"}, {"min_value": "-5"}):
        try:
            C.dispatch("insider_buys", bad)
            check(False, f"{bad} refused")
        except C.CompositeError as ex:
            check(C.kind_of(ex) == "input", f"{bad}: input error ({ex})")
finally:
    clear_disk()
    C._cache.clear()

# ================================================================ Schedule 13D / 13G
G13 = """<?xml version="1.0" encoding="UTF-8"?>
<edgarSubmission xmlns="http://www.sec.gov/edgar/schedule13g" xmlns:com="http://www.sec.gov/edgar/common"><headerData>
<submissionType>SCHEDULE 13G</submissionType></headerData><formData><coverPageHeader><securitiesClassTitle>Common Stock</securitiesClassTitle>
<eventDateRequiresFilingThisStatement>03/31/2026</eventDateRequiresFilingThisStatement></coverPageHeader>
<coverPageHeaderReportingPersonDetails><reportingPersonName>Vanguard Capital Management</reportingPersonName>
<reportingPersonBeneficiallyOwnedAggregateNumberOfShares>1099168953</reportingPersonBeneficiallyOwnedAggregateNumberOfShares>
<classPercent>7.48</classPercent></coverPageHeaderReportingPersonDetails>
<items><item4><amountBeneficiallyOwned>1099168953</amountBeneficiallyOwned><classPercent>7.48</classPercent></item4></items></formData></edgarSubmission>"""
D13 = """<?xml version="1.0" encoding="UTF-8"?>
<edgarSubmission xmlns="http://www.sec.gov/edgar/schedule13D"><formData><coverPageHeader><dateOfEvent>09/23/2026</dateOfEvent></coverPageHeader>
<reportingPersons><reportingPersonInfo><reportingPersonName>Fund LP</reportingPersonName><aggregateAmountOwned>10826000.00</aggregateAmountOwned>
<percentOfClass>10.00</percentOfClass></reportingPersonInfo><reportingPersonInfo><reportingPersonName>Robert Carilli</reportingPersonName>
<aggregateAmountOwned>30237851.00</aggregateAmountOwned><percentOfClass>27.93</percentOfClass></reportingPersonInfo></reportingPersons></formData></edgarSubmission>"""
HDR = "<SEC-HEADER>x\n<TYPE>SC 13G/A\n<SUBJECT-COMPANY>\n<COMPANY-DATA>\n<CONFORMED-NAME>Apple Inc.\n</COMPANY-DATA>\n</SUBJECT-COMPANY>\n" \
      "<FILED-BY>\n<COMPANY-DATA>\n<CONFORMED-NAME>BERKSHIRE HATHAWAY INC\n<CIK>0001067983\n</COMPANY-DATA>\n</FILED-BY>\n</SEC-HEADER>\n"
TICKERS = {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}, "1": {"cik_str": 789019, "ticker": "MSFT", "title": "Microsoft"},
           "2": {"cik_str": 1067983, "ticker": "BRK-B", "title": "Berkshire"}, "3": {"cik_str": 31, "ticker": "OLDC", "title": "Old"}, "4": {"cik_str": 41, "ticker": "SELF", "title": "Self"}}


def subs(rows):
    keys = ("form", "filingDate", "accessionNumber", "primaryDocument")
    return {"cik": "x", "filings": {"recent": {k: [r[i] for r in rows] for i, k in enumerate(keys)}}}


AAPL = subs([("8-K", "2026-11-20", "0000320193-26-000100", "a.htm"),
             ("SCHEDULE 13G", "2026-04-29", "0002100119-26-000139", "xslSCHEDULE_13G_X02/primary_doc.xml"),
             ("SCHEDULE 13D/A", "2026-10-02", "0001493152-26-055367", "xslSCHEDULE_13D_X01/primary_doc.xml"),
             ("SC 13G/A", "2024-02-14", "0001193125-24-036431", "d751537dsc13ga.htm")])
MSFT = subs([("SC 13G", "2024-01-10", "0000000010-24-000001", "x.htm"), ("10-Q", "2026-10-28", "0000789019-26-000001", "q.htm")])
OLDC = subs([("SC 13D", "2019-01-10", "0000000010-19-000001", "x.htm")])
SELF = subs([("SC 13D/A", "2024-09-10", "0000000010-24-000009", "x.htm")])
BRK = subs([("10-Q", "2026-11-01", "0001067983-26-000001", "q.htm")])
LEGACY = ("<html><p>9. AGGREGATE AMOUNT BENEFICIALLY OWNED BY EACH REPORTING PERSON</p><p>905,560,000</p>"
          "<p>11. PERCENT OF CLASS REPRESENTED BY AMOUNT IN ROW 9</p><p>5.9%</p></html>")
ROUTES13 = {r"company_tickers\.json": TICKERS, r"CIK0000320193\.json": AAPL, r"CIK0000789019\.json": MSFT, r"CIK0001067983\.json": BRK, r"CIK0000000031\.json": OLDC, r"CIK0000000041\.json": SELF,
            r"000000001024000009/.*hdr\.sgml$": HDR.replace("BERKSHIRE HATHAWAY INC", "Apple Inc."),
            r"000210011926000139/primary_doc\.xml$": G13, r"000149315226055367/primary_doc\.xml$": D13, r"\.hdr\.sgml$": HDR, r"d751537dsc13ga\.htm$": LEGACY, r"/x\.htm$": "<html>Percent as in Exhibit 1</html>"}

check(S.parse_schedule(G13) == {"filer": "Vanguard Capital Management", "people": ["Vanguard Capital Management"], "pct_class": 7.48, "shares": 1099168953, "event_date": "2026-03-31", "subject": None, "class": None, "small": False, "cusip": None},
      f"13G: item 4 ({S.parse_schedule(G13)})")
check(S.parse_schedule(D13) == {"filer": "Fund LP (+1 joint filer)", "people": ["Fund LP", "Robert Carilli"], "pct_class": 27.93, "shares": 30237851, "event_date": "2026-09-23", "subject": None, "class": None, "small": False, "cusip": None},
      f"13D: the largest joint stake ({S.parse_schedule(D13)})")
check(S.parse_header_filer(HDR) == "BERKSHIRE HATHAWAY INC", "legacy filer from the header's FILED-BY, not the subject company")
check(S.parse_schedule("garbage") is None, "an unreadable document is None")
G13_PCT = G13.replace("<classPercent>7.48</classPercent>", "<classPercent>7.48%</classPercent>").replace(">1099168953<", ">1,099,168,953<")
check(S.parse_schedule("\ufeff" + G13_PCT) == {"filer": "Vanguard Capital Management", "people": ["Vanguard Capital Management"], "pct_class": 7.48, "shares": 1099168953, "event_date": "2026-03-31", "subject": None, "class": None, "small": False, "cusip": None},
      "13G with UTF-8 BOM, % sign and commas parses")

try:
    out, rec = run("schedule_13d", {"symbol": "AAPL", "show": "all"}, ROUTES13)
    rows = out["results"]
    check([(r["filing_date"], r["form"]) for r in rows] == [("2026-10-02", "SCHEDULE 13D/A"), ("2026-04-29", "SCHEDULE 13G"), ("2024-02-14", "SC 13G/A")],
          f"13D/13G only, newest first ({[(r['filing_date'], r['form']) for r in rows]})")
    check(rows[0]["pct_class"] == 27.93 and rows[0]["shares"] == 30237851 and rows[0]["kind"] == "13D (active)" and rows[0]["note"] is None, f"13D/A row ({rows[0]})")
    check(rows[1]["pct_class"] == 7.48 and rows[1]["shares"] == 1099168953 and rows[1]["filer"] == "Vanguard Capital Management"
          and rows[1]["kind"] == "13G (passive)", f"13G row ({rows[1]})")
    check(rows[2]["filer"] == "BERKSHIRE HATHAWAY INC" and rows[2]["pct_class"] == 5.9 and rows[2]["shares"] == 905_560_000
          and rows[2]["note"] is None, f"a filing from before the structured format: percent and shares from the cover page ({rows[2]})")
    check(rows[1]["document_url"] == "https://www.sec.gov/Archives/edgar/data/320193/000210011926000139/0002100119-26-000139-index.htm", "link")
    check(any("320193/000210011926000139/primary_doc.xml" in u for u in rec.urls) and not any("xslSCHEDULE" in u for u in rec.urls),
          "the raw XML is read, not the rendered page")
    check_as_of("schedule_13d", out, "2026-10-02", "AAPL")
    out, _ = run("schedule_13d", {"symbol": "AAPL"}, ROUTES13)
    check([r["filer"].split(" (")[0] for r in out["results"]] == ["Fund LP", "Vanguard Capital Management", "BERKSHIRE HATHAWAY INC"], f"holders: 13D first, then by percent ({out['results']})")
    out, rec = run("schedule_13d", {"symbol": "AAPL"}, ROUTES13, disk=False)
    check(not any("primary_doc" in u or "hdr.sgml" in u for u in rec.urls), "filings saved: not read again")
    out, _ = run("schedule_13d", {"symbol": "MSFT"}, ROUTES13)
    check_as_of("schedule_13d", out, "2024-01-10", "MSFT legacy only")
    check(out["results"][0]["pct_class"] is None and out["results"][0]["note"] == S.LEGACY_NOTE, f"no percent on the cover page: blank with a note ({out['results']})")
    out, _ = run("schedule_13d", {"symbol": "OLDC"}, ROUTES13)
    check(out["results"] == [] and "older filing" in out.get("as_of_na", ""), f"a stake last reported in 2019 is no holder of today ({out})")
    out, _ = run("schedule_13d", {"symbol": "OLDC", "show": "all"}, ROUTES13)
    check(len(out["results"]) == 1, "but its filing is in the full list")
    out, _ = run("schedule_13d", {"symbol": "SELF"}, ROUTES13)
    check([r["filer"] for r in out["results"]] == [S.NAMELESS], f"a filing sent in by the company itself (its employees' plan) does not make it its own holder, and is not left out ({out})")
    # ---- the company's own stakes in others stand in the same list, without its 005- file number; older lists are files of their own
    mixed = subs([("SCHEDULE 13D/A", "2026-08-31", "0001193125-26-377123", "own.xml"), ("SC 13G/A", "2025-02-14", "0001193125-24-036431", "d751537dsc13ga.htm")])
    mixed["filings"]["recent"]["fileNumber"] = ["", "005-33632"]
    mixed["filings"]["files"] = [{"name": "CIK0000320193-submissions-001.json", "filingTo": "2024-12-31"}, {"name": "CIK0000320193-submissions-002.json", "filingTo": "2019-12-31"}]
    old = {"form": ["SC 13G", "10-K"], "filingDate": ["2024-02-14", "2024-01-01"], "accessionNumber": ["0000000010-24-000001", "z"], "primaryDocument": ["x.htm", "k.htm"], "fileNumber": ["005-33632", "001-1"]}
    out, rec = run("schedule_13d", {"symbol": "AAPL", "show": "all"}, {**ROUTES13, r"CIK0000320193\.json": mixed, r"CIK0000320193-submissions-001\.json": old})
    check([r["filing_date"] for r in out["results"]] == ["2025-02-14", "2024-02-14"] and not any("own.xml" in u or "submissions-002" in u for u in rec.urls), f"filings about the company only, back three years ({out['results']})")
    try:
        run("schedule_13d", {"symbol": "AAPL"}, {**ROUTES13, r"primary_doc\.xml$": "http5xx", r"000210011926000139/primary_doc\.xml$": "http5xx", r"000149315226055367/primary_doc\.xml$": "http5xx", r"\.hdr\.sgml$": "http5xx"})
        check(False, "13D: nothing read, answered")
    except C.CompositeError as e:
        check(C.kind_of(e) == "timeout", f"nothing read yet is not 'nobody holds 5%' ({e})")
    other = G13.replace("<coverPageHeader>", "<coverPageHeader><issuerInfo><issuerCik>0001835830</issuerCik></issuerInfo>", 1)
    out, _ = run("schedule_13d", {"symbol": "AAPL", "show": "all"}, {**ROUTES13, r"000210011926000139/primary_doc\.xml$": other})
    check(len(out["results"]) == 2 and not any("Vanguard" in (r["filer"] or "") for r in out["results"]), "without file numbers, the document says whom it is about")
    row = lambda day, names, pct, kind="13D (active)": {"filing_date": day, "form": "x", "kind": kind, "filer": names[0], "people": names, "pct_class": pct, "shares": 1, "document_url": day}  # noqa: E731
    got = S.latest_13([row("2026-08-20", ["Icahn Partners LP", "Carl C. Icahn"], 3.3), row("2026-05-01", ["THE VANGUARD GROUP"], 9.0, "13G (passive)"), row("2026-02-13", ["ICAHN CARL C"], 6.7),
                       row("2025-02-13", ["VANGUARD GROUP INC"], 9.5, "13G (passive)"), row("2024-02-13", ["VANGUARD GROUP INC"], 8.0, "13G (passive)")])
    check([(r["filer"], r["pct_class"], r["pct_prev"]) for r in got] == [("THE VANGUARD GROUP", 9.0, 9.5), ("Icahn Partners LP", 3.3, 6.7)] and near(got[1]["pct_chg"], -3.4) and near(got[0]["pct_chg"], -0.5),
          f"one row a holder under any of its names, against its filing before; a stake fallen under 5% last ({got})")
    cls = lambda r, c, n=1: dict(r, shares=n, **{"class": c})  # noqa: E731
    gone = S.latest_13([dict(row("2026-03-26", ["THE VANGUARD GROUP"], 0.0, "13G (passive)"), shares=0), dict(row("2026-02-01", ["ACTIVE LP"], 0.0), shares=0), row("2026-02-01", ["SMALL LP"], 2.0, "13G (passive)"),
                        dict(row("2025-02-13", ["VANGUARD GROUP INC"], 8.8, "13G (passive)"), shares=100)])
    check([r["filer"] for r in gone] == ["SMALL LP", "ACTIVE LP", "THE VANGUARD GROUP"] and [S.has_left(r) for r in gone] == [False, True, True] and gone[2]["shares_chg"] == -100, f"who holds nothing now comes last ({gone})")
    said = S.readable_13(gone[2], True)
    check(said["_text"] == {"filer": "The Vanguard Group", "kind": "Left", "pct_class": "none", "shares": "none"} and (said["kind"], said["shares"]) == ("13G (passive)", 0), f"and says so; the filed figures stay ({said})")
    check("kind" not in S.readable_13(gone[2], False)["_text"] and not S.has_left(dict(gone[0], pct_class=0.0, shares=5)), "a filing among all filings reads as filed; a small stake is one")
    got = S.latest_13([cls(row("2026-04-01", ["VANGUARD"], 7.0), "A", 70), cls(row("2026-04-01", ["VANGUARD"], 6.0), "C", 60), cls(row("2026-01-01", ["VANGUARD"], 8.0), "A", 80), cls(row("2024-01-01", ["VANGUARD"], 9.0), None, 90)])
    check([(r["class"], r["pct_class"], r["pct_prev"], r["shares_chg"]) for r in got] == [("A", 7.0, 8.0, -10), ("C", 6.0, None, None)], f"each class against its own past ({got})")
    got = S.latest_13([row("2026-02-01", ["D. VICTOR PERLROTH, M.D."], 9.9), row("2024-02-01", ["PERLROTH VICTOR"], 10.4)])
    check(len(got) == 1 and got[0]["pct_prev"] == 10.4, f"a doctor is one holder ({got})")
    same = lambda a, b: S.same_holder(S._holder_key(a), S._holder_key(b))  # noqa: E731
    check(same("Ellison Lawrence Joseph", "Lawrence J. Ellison") and not same("Capital International Investors", "Capital International Inc") and not same("Walton Jim C", "Walton S Robson"), "a middle name; not two firms, nor two of a family")
    check(S.parse_legacy("<p>Item 9: 998,190,803 Item 11: 4.069% Item 12: HC</p>") == (4.069, 998190803), "a cover page by item numbers")
    check(S.parse_legacy_event("<p>(CUSIP Number)</p><p>September&nbsp;30, 2024</p><p>--------</p><p>(Date of Event Which Requires Filing of this Statement)", "2024-10-25") == "2024-09-30"
          and S.parse_legacy_event("Date of Event Which Requires Filing of this Statement: December 29, 2023 Check the", "2024-02-13") == "2023-12-29", "the date of the holding is on the cover page")
    check(S.parse_legacy_event("(CUSIP Number) (Date of Event Which Requires Filing)", "2024-02-13") is None and S.parse_legacy_event("March 1, 2025 (Date of Event", "2024-02-13") is None, "none, or one after the filing: unknown")
    f = insiders._factors([("2024-10-01", 10.0)])
    filing = lambda filed, event, shares, pct, cls=None: {"filing_date": filed, "event_date": event, "shares": shares, "pct_class": pct, "class": cls, "note": None}  # noqa: E731
    known = [filing("2024-02-14", "2023-12-31", 8_000_000.0, 14.0)]                     # 571 mn shares of today
    count = lambda *r: S.restated([filing(*r), *known], f)[0]["shares"]  # noqa: E731
    check(count("2024-10-25", "2024-09-30", 4_133_835.0, 7.1) == 41_338_350, "a holding of before the split is restated though it was filed after it")
    check(count("2024-11-14", "2024-09-30", 30_807_190.0, 5.3) == 30_807_190, "a count that already includes the split is not restated again")
    check(count("2024-10-25", None, 4_133_835.0, 7.1) == 41_338_350 and count("2024-10-25", None, 30_807_190.0, 5.3) == 30_807_190, "also in a filing that does not date its count")
    open_ = S.restated([filing("2024-10-25", "2024-09-30", 4_133_835.0, 7.1)], f)[0]
    check(open_["shares"] is None and "split" in open_["note"], "nothing to compare with: no count rather than a wrong one")
    check(count("2024-10-25", "2024-09-30", 5_000_000.0, 2.7) is None and count("2024-10-25", "2024-09-30", 100.0, None) is None, "neither reading fits")
    check(count("2025-02-14", None, 100.0, 1.0) == 100 and count("2024-09-25", "2024-09-20", 100.0, 1.0) == 1000, "no split between: as before")
    far = S.latest_13([dict(row("2026-02-01", ["ONE FUND"], 0.13), shares=100), dict(row("2025-02-01", ["ONE FUND"], 6.0), shares=120000)])[0]
    check(far["pct_prev"] == 6.0 and far["shares_chg"] is None, f"two counts a hundredfold apart for their percents: a split is missing between them, no change is claimed ({far})")
    gone = [filing("2025-11-04", "2025-09-30", 0.0, 0.0), filing("2025-01-10", "2025-01-02", 21416.0, 9.99), filing("2024-11-13", "2024-11-10", 5140.0, 9.9), filing("2024-08-16", "2024-08-08", 60210.0, 9.99)]
    kept = lambda rows: S.restated(rows, lambda day: 1.0)[-1]  # noqa: E731
    check(kept(gone)["shares"] is None and "split" in kept(gone)["note"], "a later filing shows a tenth of the company's shares: the source lacks a split, the older count is not shown")
    check(kept([*gone[:2], dict(gone[2], shares=700000.0), gone[3]])["shares"] == 60210 and kept([*gone[:2], dict(gone[2], **{"class": "B"}), gone[3]])["shares"] == 60210, "new shares issued, or another class, prove nothing")
    check(kept([gone[0], dict(gone[1], shares=60000.0), *gone[2:]])["shares"] == 60210 and kept([gone[0], *gone[2:]])["shares"] == 60210, "nor does one filing that no other bears out")
    paper = lambda filed, who, cusip, cls=None: dict(row(filed, [who], 6.0), cusip=cusip, **{"class": cls})  # noqa: E731
    got = S.by_class([paper("2026-04-29", "V", "02079K305"), paper("2026-04-29", "V", "02079K107"), paper("2025-08-14", "S", "02079K305", "A"), paper("2024-02-01", "B", "02079K305"), paper("2024-02-01", "B", "")])
    check([r["class"] for r in got] == ["A", "CUSIP 02079K107", "A", "A", None], f"'Common Stock' of two classes: told apart by their numbers ({[r['class'] for r in got]})")
    got = S.by_class([paper("2024-11-14", "V", "86800U302"), paper("2024-10-25", "V", "86800U104"), paper("2024-02-01", "B", "86800U104")])
    check([r["class"] for r in got] == [None] * 3, "a new number after a split is no second class")
    got = S.by_class([paper("2021-09-20", "R", "125525105"), paper("2021-06-30", "L", "125525584"), paper("2020-04-14", "R", "125525105"), paper("2020-01-30", "M", "125525584")])
    check([r["class"] for r in got] == [None] * 4, "nor is an old number some holders go on using, when no filing names a class")
    check(S.parse_legacy_paper("Name of issuer: Alphabet Inc. Class C Title of Class of Securities: Common Stock CUSIP Number: 02079K 107 Date") == ("02079K107", "C")
          and S.parse_legacy_paper("<p>Class A Common Stock Class B Common Stock</p> CUSIP 084670108") == ("084670108", None) and S.parse_legacy_paper("nothing") == (None, None), "class and number on the cover page")
    note = S.restated([dict(filing("2024-07-12", "2024-07-11", 28_500_000.0, 6.7), cusip="92766KAA4")], lambda day: 1.0)[0]
    check(note["shares"] is None and note["pct_class"] == 6.7 and note["note"], "the number of a convertible note: its count is not shown as shares")
    small = "<p>Aggregate Amount Beneficially Owned by Each Reporting Person {}</p><p>Percent of Class Represented by Amount in Row (9) {}%</p>"
    check(S.parse_legacy(small.format("449,403", ".9") + small.format("1,528,921", "3.1")) == (3.1, 1528921) and S.parse_legacy("<p>Item 9: 449,403 Item 11: .9%</p>") == (0.9, 449403), "a percent without its zero")
    check(S.parse_legacy_event("December 31, 2021 (Date of Event Which Requires Filing", "2023-02-14") is None, "an event of over a year before is a slip")
    rel = lambda title: S.ET.fromstring(f"<r><isOfficer>1</isOfficer><officerTitle>{title}</officerTitle></r>")  # noqa: E731
    check([S.role_of(rel("See Remarks"), "Title: Senior Vice President and Chief Financial Officer Exhibit 24 - Power of Attorney"), S.role_of(rel("CEO (see remarks)"), "Also a Member of the Strategy Committee"),
           S.role_of(rel("See Remarks"), "Exhibit 24 - Power of Attorney"), S.role_of(rel("CFO"), "President")] == ["Senior Vice President and Chief Financial Officer", "CEO", "Officer", "CFO"], "a title in the remarks, and remarks that are none")
    check(not same("Morgan Stanley", "Morgan Stanley Smith Barney"), "a parent and its subsidiary are two holders")
    cover = "<p>1.</p><p>Names of Reporting Persons</p><p>{}</p><p>2.</p><p>Check the Appropriate Box if a Member of a Group</p>"
    got = S.parse_legacy_people(cover.format("Richard Ressler") + cover.format("Avraham Shemesh") + cover.format("Richard Ressler"))
    check(got == ["Richard Ressler", "Avraham Shemesh"] and S.same_holder(S._holder_key(got[0]), S._holder_key("RESSLER RICHARD S")), f"the cover pages name who holds, each once ({got})")
    got = S.parse_legacy_people("NAME OF REPORTING PERSON I.R.S. IDENTIFICATION NO. OF ABOVE PERSON The Plan Trust, Inc. 2. CHECK THE APPROPRIATE [LINE]")
    check(got == ["The Plan Trust, Inc."], f"the heading's second line is not part of the name ({got})")
    got = S.parse_legacy_people(cover.format("United Bancorp, Inc., as Administrator of the United Bancorp, Inc. of Martins Ferry, Ohio Employee Stock Ownership Plan The United Bancorp, Inc."))
    check(len(got) == 1 and len(got[0]) <= 91 and got[0].endswith("…"), f"a very long name is cut at a word ({got})")
    check(S.parse_legacy_people("<p>Nothing of the kind</p>") == [], "a document without cover pages names no one")
    prose = S.parse_schedule(G13.replace("<amountBeneficiallyOwned>1099168953<", "<amountBeneficiallyOwned>See row 9 of the cover page.<"))
    check(prose["shares"] == 1099168953, f"a sentence in item 4: the count is on the cover page ({prose})")
    small = S.parse_schedule(re.sub(r"<classPercent>[^<]*</classPercent>", "", G13).replace("</item4>", "</item4><item5><classOwnership5PercentOrLess>Y</classOwnership5PercentOrLess></item5>"))
    check(small["small"] and small["pct_class"] is None, "a holder that only ticks '5 percent or less'")
    splits, valuation._splits = valuation._splits, lambda sym, ttl=0: [("2026-05-15", 4.0)]
    try:
        out, _ = run("schedule_13d", {"symbol": "AAPL", "show": "all"}, ROUTES13)
        count = {r["filing_date"]: r["shares"] for r in out["results"]}
        check(count["2026-04-29"] == 4 * 1099168953 and count["2026-10-02"] == 30237851, f"counts before a 4-for-1 split are restated ({count})")

        def down(sym, ttl=0):
            raise C.CompositeError("busy", kind="timeout")
        valuation._splits = down
        out, _ = run("schedule_13d", {"symbol": "AAPL"}, ROUTES13)
        check(out["status"] == "partial" and all(r["shares_chg"] is None for r in out["results"]), "no list of splits: no change in shares is claimed")
    finally:
        valuation._splits = splits
    got = S.latest_13([cls(row("2026-12-21", ["ESTATE OF W BUFFETT"], 38.4), "A", 182140), cls(row("2026-07-15", ["Warren E. Buffett"], 38.4), "A", 182140)])
    check(len(got) == 1 and "one stake" in got[0]["note"], f"the same shares filed twice are one stake ({got})")
    out, _ = run("schedule_13d", {"symbol": "BRK.B"}, ROUTES13)
    check(out["results"] == [] and "No Schedule 13D or 13G" in out.get("as_of_na", "") and out["status"] == "ok", f"none found: a reason ({out.get('as_of_na')})")
    try:
        run("schedule_13d", {"symbol": "ZZZZ"}, ROUTES13)
        check(False, "a ticker EDGAR does not list is refused")
    except C.CompositeError as ex:
        check(C.kind_of(ex) == "not_covered", f"unknown ticker: not_covered ({ex})")
    routes = dict(ROUTES13)
    routes[r"000210011926000139/primary_doc\.xml$"] = "http5xx"
    out, _ = run("schedule_13d", {"symbol": "AAPL", "show": "all"}, routes)
    r13g = [r for r in out["results"] if r["form"] == "SCHEDULE 13G"][0]
    check(out.get("status") == "partial" and r13g["pct_class"] is None and "Not read" in r13g["note"], f"a failed document: partial, blank with a note ({out.get('status')})")
    # ---- concurrency on schedule_13d: different limits on same ticker do not lose updates or duplicate reads
    C._cache.clear()
    clear_disk()
    routes_13_slow = dict(ROUTES13)
    routes_13_slow[r"000210011926000139/primary_doc\.xml$"] = lambda u: (time.sleep(0.02), G13)[1]
    routes_13_slow[r"000149315226055367/primary_doc\.xml$"] = lambda u: (time.sleep(0.02), D13)[1]
    routes_13_slow[r"\.hdr\.sgml$"] = lambda u: (time.sleep(0.02), HDR)[1]
    got13, errs13 = [None, None], []

    def w13(i, lim):
        try:
            got13[i] = C.dispatch("schedule_13d", {"symbol": "AAPL", "limit": str(lim)})
        except Exception as exc:  # noqa: BLE001
            errs13.append(exc)

    with no_retry_delays(), serve(routes_13_slow) as rec13:
        ts13 = [threading.Thread(target=w13, args=(0, 1)), threading.Thread(target=w13, args=(1, 3))]
        for t in ts13:
            t.start()
        for t in ts13:
            t.join()
    doc_hits = [u for u in rec13.urls if "primary_doc.xml" in u or u.endswith(".hdr.sgml")]
    saved_13 = json.loads((C.CACHE_DIR / "sec_13dg9_0000320193.json").read_text(encoding="utf-8"))
    check(not errs13 and len(doc_hits) == 3 and len(set(doc_hits)) == 3 and len(saved_13) == 3
          and len(got13[0]["results"]) == 1 and len(got13[1]["results"]) == 3,
          f"concurrent schedule_13d: 3 unique filing fetches and 3 saved ({len(doc_hits)}, {len(saved_13)})")
finally:
    clear_disk()
    C._cache.clear()

# ================================================================ Form 144
def form144(seller, classes, issuer="0000320193", rel=("Officer",), sold=(), plan=None, nothing=False, replaces=None):
    info = "".join(f"<securitiesInformation><securitiesClassTitle>{t}</securitiesClassTitle><brokerOrMarketmakerDetails><name>Broker LLC</name></brokerOrMarketmakerDetails>"
                   f"<noOfUnitsSold>{n}</noOfUnitsSold><aggregateMarketValue>{v}</aggregateMarketValue><noOfUnitsOutstanding>{o}</noOfUnitsOutstanding>"
                   f"<approxSaleDate>{d}</approxSaleDate></securitiesInformation>" for t, n, v, o, d in classes)
    return ('<?xml version="1.0"?><edgarSubmission xmlns="http://www.sec.gov/edgar/ownership"><headerData>'
            + (f"<previousAccessionNumber>{replaces}</previousAccessionNumber>" if replaces else "") + "</headerData><formData><issuerInfo>"
            f"<issuerCik>{issuer}</issuerCik><nameOfPersonForWhoseAccountTheSecuritiesAreToBeSold>{seller}</nameOfPersonForWhoseAccountTheSecuritiesAreToBeSold>"
            f"<relationshipsToIssuer>{''.join(f'<relationshipToIssuer>{r}</relationshipToIssuer>' for r in rel)}</relationshipsToIssuer></issuerInfo>{info}"
            "<securitiesToBeSold><natureOfAcquisitionTransaction>Restricted Stock Units</natureOfAcquisitionTransaction></securitiesToBeSold>"
            + (f"<nothingToReportFlagOnSecuritiesSoldInPast3Months>{'Y' if nothing else 'N'}</nothingToReportFlagOnSecuritiesSoldInPast3Months>")
            + "".join(f"<securitiesSoldInPast3Months><amountOfSecuritiesSold>{n}</amountOfSecuritiesSold></securitiesSoldInPast3Months>" for n in sold)
            + (f"<noticeSignature><planAdoptionDates><planAdoptionDate>{plan}</planAdoptionDate></planAdoptionDates></noticeSignature>" if plan else "") + "</formData></edgarSubmission>")


def hits(*rows, total=None):
    """(form, filed, accession) -> an answer of EDGAR full-text search."""
    return {"hits": {"total": {"value": len(rows) if total is None else total},
                     "hits": [{"_id": f"{a}:primary_doc.xml", "_source": {"adsh": a, "form": f, "file_date": d}} for f, d, a in rows]}}


KHAN = form144("Khan Sabih", [("Common", "1000", "250000.00", "50000000", "12/01/2026")], rel=("Officer", "Director"), sold=(400, 600), plan="03/02/2026")
TWO = form144("Trust A", [("Common", "2000", "100,000", "50000000", "11/03/2026"), ("Class B", "10", "30", "0", "11/03/2026")], rel=("Affiliate",), nothing=True)
A1, A2, A3, A4 = (f"000195000{i}-26-00000{i}" for i in (1, 2, 3, 4))
ROUTES144 = {r"company_tickers\.json": TICKERS,
             r"search-index\?.*ciks=0000320193": hits(("144", "2026-11-03", A2), ("144", "2026-12-01", A1), ("144", "2026-12-01", A1), ("144", "2026-10-05", A3)),
             r"search-index\?.*ciks=0000789019": hits(("144/A", "2026-09-15", A4)), r"search-index\?.*ciks=0001067983": hits(),
             rf"{A1.replace('-', '')}/primary_doc\.xml$": KHAN, rf"{A2.replace('-', '')}/primary_doc\.xml$": TWO,
             rf"{A3.replace('-', '')}/primary_doc\.xml$": form144("Apple Inc.", [("Common", "5", "50", "100", "10/05/2026")], issuer="0000000777"),
             rf"{A4.replace('-', '')}/primary_doc\.xml$": form144("Hood Amy", [("Common", "100", "40000", "7000000000", "09/15/2026")], issuer="0000789019")}

check(S.parse_144('<?xml version="1.0"?><edgarSubmission xmlns="x"><formData/></edgarSubmission>') == [], "a filing without a proposed sale: none")
for page in ("garbage", "<html><body>Maintenance</body></html>"):
    try:
        S.parse_144(page)
        check(False, "a page that is no filing is an error")
    except C.CompositeError as ex:
        check(C.kind_of(ex) == "upstream", f"{page[:9]}: upstream")
check([S._class(t) for t in ("Class A Common Stock", "Common Class A", "Common Stock, par value $0.01", "COMMON", None)] == ["A", "A", "", "", ""], "share classes by their letter")
try:
    out, rec = run("form_144", {"symbol": "AAPL"}, ROUTES144)
    check_as_of("form_144", out, "2026-12-01", "filing day of the newest notice, not the day of the sale")
    rows = out["results"]
    k, t, b = rows
    check((k["seller"], k["relationship"], k["sale_date"], k["plan_date"], k["acquired_by"]) == ("Khan Sabih", "Officer, Director", "2026-12-01", "2026-03-02", "Restricted Stock Units"), f"who and when ({k})")
    check(k["shares"] == 1000 and k["value_usd"] == 250_000 and near(k["price"], 250) and near(k["pct_out"], 0.002) and k["sold_3m"] == 1000, f"250,000 / 1,000 = 250; 1,000 of 50 mn = 0.002% ({k})")
    check(t["shares"] == 2000 and near(t["price"], 50) and t["sold_3m"] == 0 and t["plan_date"] is None, f"nothing sold before is 0, not blank ({t})")
    check(b["security"] == "Class B" and near(b["price"], 3) and b["pct_out"] is None, f"a class of its own; no share of an unknown count ({b})")
    check(len(rows) == 3 and not any(r["seller"] == "Apple Inc." for r in rows), "the company selling another company's stock is not its insider")
    check("not confirmed executions" in out["convention"] and out["status"] == "ok" and out["notes"] == ["1 notice(s) in which AAPL itself is the seller, of another company's stock, are left out."], f"labelled as an intention ({out['convention']})")
    check(k["document_url"].endswith(f"/320193/{A1.replace('-', '')}/{A1}-index.htm"), f"link ({k['document_url']})")
    _, rec = run("form_144", {"symbol": "AAPL"}, ROUTES144, disk=False)
    check(not any("primary_doc" in u for u in rec.urls), "a notice is read once")
    out, _ = run("form_144", {"symbol": "MSFT"}, ROUTES144)
    check_as_of("form_144", out, "2026-09-15", "MSFT")
    check(out["results"][0]["form"] == "144/A" and out["results"][0]["shares"] == 100 and not out.get("notes"), "a correction counts as the notice")
    out, _ = run("form_144", {"symbol": "BRK.B"}, ROUTES144)
    check(out["results"] == [] and "No Form 144 notice about BRK.B since" in out.get("as_of_na", "") and out["status"] == "ok", f"none: a reason ({out.get('as_of_na')})")
    out, _ = run("form_144", {"symbol": "AAPL"}, {**ROUTES144, rf"{A2.replace('-', '')}/primary_doc\.xml$": "http5xx"})
    lost = [r for r in out["results"] if r["filing_date"] == "2026-11-03"]
    check(out["status"] == "partial" and len(lost) == 1 and lost[0]["shares"] is None and any("1 notice(s) could not be read" in n for n in out["notes"]), f"a failed notice stays listed, blank ({out['status']}, {lost})")
    old, fix, wrong, gone = (f"0001950008-26-00000{i}" for i in range(4))
    out, _ = run("form_144", {"symbol": "AAPL"}, {**ROUTES144, r"search-index\?.*ciks=0000320193": hits(("144", "2026-09-08", old), ("144/A", "2026-09-14", fix), ("144", "2026-09-17", wrong), ("144/A", "2026-09-17", gone)),
                 rf"{old.replace('-', '')}/primary": form144("Puri", [("Common", "300", "54000", "0", "09/08/2026")]), rf"{fix.replace('-', '')}/primary": form144("Puri", [("Common", "300", "54600", "0", "09/08/2026")], replaces=old),
                 rf"{wrong.replace('-', '')}/primary": form144("Thiel", [("Common", "27505", "314932", "0", "09/17/2026")]), rf"{gone.replace('-', '')}/primary": form144("Thiel", [("Common", "0", "0", "0", "09/17/2026")], replaces=wrong)})
    check([(r["seller"], r["value_usd"]) for r in out["results"]] == [("Puri", 54600)] and out["notes"] == ["2 notice(s) replaced or withdrawn by a later one (144/A) are left out."],
          f"a corrected notice shows once, a withdrawn one not at all ({out['results']}, {out['notes']})")
    routes = {**ROUTES144, rf"{A2.replace('-', '')}/primary_doc\.xml$": "<html>Maintenance</html>"}
    out, _ = run("form_144", {"symbol": "AAPL"}, routes)
    check(out["status"] == "partial", "a maintenance page is no notice")
    out, _ = run("form_144", {"symbol": "AAPL"}, ROUTES144, disk=False)
    check(out["status"] == "ok" and len(out["results"]) == 3, f"and is asked for again ({out['status']})")
    saved = C.CACHE_DIR / "sec_144_list_0000320193.json"
    saved.write_text(json.dumps(dict(json.loads(saved.read_text(encoding="utf-8")), t=time.time() - 3600)), encoding="utf-8")
    out, _ = run("form_144", {"symbol": "AAPL"}, {**ROUTES144, r"search-index\?.*ciks=0000320193": "http5xx"}, disk=False)
    check(out["status"] == "stale" and len(out["results"]) == 3, f"a failed search shows the last list with its age ({out['status']})")
    C._backoff.clear()
    odd = [("144", f"2026-10-{d:02d}", f"0001950007-26-{d:06d}") for d in (1, 2, 3, 4)]
    docs = {rf"/0001950007260000{d:02d}/primary_doc\.xml$": form144(f"Seller {d}", [("Common" if d % 2 else "Common Stock", "100", v, "50000000", "10/05/2026")]) for d, v in ((1, "30000"), (2, "1500"), (3, "33000"), (4, "31000"))}
    out, _ = run("form_144", {"symbol": "AAPL"}, {**ROUTES144, r"search-index\?.*ciks=0000320193": hits(*odd), **docs})
    said = [n for n in out["notes"] if "error in the filing" in n]
    check([r["price"] for r in out["results"]] == [310, 330, 15, 300] and len(said) == 1 and "Seller 2 on 2026-10-02 (15.00 USD)." in said[0] and "Seller 1" not in said[0],
          f"15 a share beside 300 to 330: shown as filed and named ({out['notes']})")
    many = [("144", "2026-08-01", f"0001950009-26-{i:06d}") for i in range(S.LIMIT_144 + 5)]
    out, _ = run("form_144", {"symbol": "AAPL"}, {**ROUTES144, r"search-index\?.*ciks=0000320193": hits(*many, total=80), r"/00019500092600\d{4}/primary_doc\.xml$": KHAN})
    check(len(out["results"]) == 60 and any("60 newest of 80 notices" in n and "back to 2026-08-01" in n for n in out["notes"]), f"the cap is named ({len(out['results'])}, {out.get('notes')})")
    try:
        run("form_144", {"symbol": "AAPL"}, {**ROUTES144, r"search-index\?.*ciks=0000320193": {"error": "x"}})
        check(False, "an unreadable search answer is refused")
    except C.CompositeError as ex:
        check(C.kind_of(ex) == "upstream", f"unreadable search: upstream ({ex})")
finally:
    clear_disk()
    C._cache.clear()

refused("form_144", {"symbol": "SAP.DE"}, "not_covered")
refused("schedule_13d", {"symbol": "SAP.DE"}, "not_covered")
refused("schedule_13d", {"symbol": "7203.T"}, "not_covered")
check([s["name"] for s in C.static_sources("schedule_13d", {})] == ["SEC EDGAR"] and C.static_sources("insider_buys", {})[0]["name"] == "SEC EDGAR",
      "static sources")
check(re.search(r"\$1M", str(__import__("xwidgets").widgets()["x_insider_buys"]["params"])) is not None, "widget: size screen choices")
done("test_sec_events")
