"""Registered offerings and late-filing notices (composite/equity/offerings.py), offline. Worked by hand, today being 2026-12-22:

/x/offerings, 7 days: 424B5 filings A (notes), B (shares sold at the market), C (preliminary, depositary shares of preferred stock); 424B2 filings D (a
  bank's plain notes), E (mortgage certificates, SIC 6189), F (its cover says 'linked to the performance': a structured note). The search for an estimated
  value counts 38 filings of Form 424B2, one of them E (the value of its properties): 38 - 1 + 1 (F, structured by its cover) = 38 structured notes.
  Filed today: G, one of the 38, and H, an asset-backed deal the other searches miss: it states an estimated value but is no structured note.
/x/late_filings, 30 days:
  AAA  NT 10-Q 2026-12-10 for 2026-10-31, 10-Q filed 2026-12-15 for that period       -> 5 days
  BBB  NT 10-K 2026-12-01 for 2026-08-31, only a 10-Q since                           -> none found, 21 days to today
  CCC  NT 10-Q 2026-12-04 naming 2026-12-04 as the period, 10-Q 2026-12-09 for 2026-10-25 -> 5 days, with a note
  DDD  NT 10-Q 2026-12-14 for 2026-10-31, a 10-Q/A and a 10-Q for 2026-07-31          -> none found, 8 days, with a note
  AAA's second notice (NT 10-Q/A) for the same period is left out.
"""

import datetime as dt
import json
import re

from _common import check, check_as_of, done, refused

import composite as C
from _fixtures import no_retry_delays, serve
from composite.equity import offerings as O

O._today = lambda: dt.date(2026, 12, 22)


def hit(form, filed, acc, names, doc="d.htm", period=None, sics=("6021",), file_type=None):
    return {"_id": f"{acc}:{doc}", "_source": {"adsh": acc, "form": form, "file_type": file_type or form, "file_date": filed, "period_ending": period, "sics": list(sics),
                                               "display_names": names, "ciks": [re.search(r"CIK (\d+)", n)[1] for n in names]}}


def answer(*hits, total=None):
    return {"hits": {"total": {"value": len(hits) if total is None else total}, "hits": list(hits)}}


def page(*lines, top="Filed Pursuant to Rule 424(b)(5) Registration No. 333-1"):
    return "<DOCUMENT><TYPE>424B5<TEXT><html><head><title>x</title></head><body>" + "".join(f"<p>{x}</p>" for x in (top, "PROSPECTUS SUPPLEMENT", "(To Prospectus dated March 1, 2026)") + lines) + "</body></html>"


def run(view, params, routes):
    C._cache.clear()
    C._backoff.clear()
    C._neg.clear()
    with no_retry_delays(), serve(routes) as rec:
        return C.dispatch(view, params), rec


def clear_disk():
    for f in C.CACHE_DIR.glob("sec_424_*.json"):
        f.unlink()


# ---------------------------------------------------------------- the cover page
def cover(*lines, **kw):
    v = O.read_cover(page(*lines, **kw).encode("utf-8"))
    return v["type"], v["security"], v["method"], v["stage"]


check(cover("$450,000,000", "5.800% Notes due 2036", "We are offering $450,000,000 of notes.") == ("Debt", "$450,000,000 5.800% Notes due 2036", None, "Final"), "the amount above the title belongs to it")
check(cover("$900,000,000", "Acme Inc.", "$400,000,000 5.0% Senior Notes due 2029", "$500,000,000 5.5% Senior Notes due 2034")[1]
      == "$400,000,000 5.0% Senior Notes due 2029; $500,000,000 5.5% Senior Notes due 2034", "two series, each with its own amount")
check(cover("$900,000,000", "$400,000,000 5.0% Senior Notes due 2029")[1] == "$400,000,000 5.0% Senior Notes due 2029", "the total is not put before a tranche that has its own amount")
check(cover("3,200,000", "Common\n   Shares", "Acme Corp. is offering 3,200,000 common shares.")[:2] == ("Equity", "3,200,000 Common Shares"), "a line break in the file is a space")
check(cover("Up to $75,000,000", "Common Stock", "We entered into an At Market Issuance Sales Agreement with Broker LLC.") == ("Equity", "Up to $75,000,000 Common Stock", "At the market", "Final"), "a program at the market")
check(cover("Subject to Completion, dated December 7, 2026", "1,250,000 Depositary Shares", "Each representing a 1/100th interest in a share of", "Series O Preferred Stock")
      == ("Preferred", "1,250,000 Depositary Shares; Each representing a 1/100th interest in a share of Series O Preferred Stock", None, "Preliminary"), "depositary shares of preferred stock are preferred")
check(cover("Convertible Senior Notes due 2031", "and the shares of common stock issuable on conversion")[0] == "Convertible debt", "convertible notes")
check(cover("5,100,780 Ordinary Shares", "Offered by the Selling Shareholder")[2] == "Sale by holders", "a sale by holders")
check(cover("Notes due 2028", "Notes Linked to the Performance of the Example Index")[0] == "Structured notes", "linked to an index")
check(cover("Capped Floating Rate Notes Linked to Compounded SOFR, due January 18, 2028")[0] == "Debt", "a floating rate is no underlying")
check(cover("Redeemable Fixed Rate Notes,", "Due October 30, 2028")[1] == "Redeemable Fixed Rate Notes, Due October 30, 2028", "the maturity on the next line")
check(cover("Acme Inc. is offering 6,042,887 units of limited interest pursuant to this supplement")[:2] == ("Equity", "6,042,887 units of limited interest"), "from the sentence when no line is a title")
CONTENTS = ("ABOUT THIS PROSPECTUS SUPPLEMENT", "SELLING SECURITYHOLDERS", "28", "PLAN OF DISTRIBUTION")
check(cover("2,748,099 Shares of Common Stock", "We are offering 2,748,099 shares of our common stock.", "x" * 600, *CONTENTS)[2] is None
      and cover("2,748,099 Shares of Common Stock", "SELLING SECURITYHOLDERS 28")[2] is None, "a line of the contents is no sale by holders")
check(cover("3,428,571 Shares of Class B Common Stock", "x" * 600, "The date of this prospectus supplement is November 10, 2026", "We will sell no more under the at the market offering agreement prospectus.")[2] is None,
      "another program told of after the cover")
check(cover("Up to 77,451,568 Ordinary Shares", "This relates to the sale of ordinary shares pursuant to the sales agreement, dated November 28, 2025, with Broker LLC.")[2] == "At the market", "a sales agreement is a program at the market")
check(cover("€500,000,000", "3.9% Senior Notes due 2033", "Payments on the notes will not be linked to the performance of the Eligible Green Projects.")[0] == "Debt", "'not linked to' is no link")
check(cover("$ Floating Rate Notes due December 1, 2076", "x" * 5000, "securities that are linked to less volatile rates")[0] == "Debt", "a risk told of after the cover")
check(cover("$750,000,000 5.609% Senior Non-Preferred Fixed Rate Notes due 2029")[0] == cover("$1,000,000 Senior Preferred Fixed Rate Notes due 2029")[0] == cover("Senior Non\u2011Preferred Notes due 2030")[0] == "Debt",
      "a bank's senior preferred and non-preferred notes are debt")
check(cover("6.5% Series A Senior Preferred Stock")[0] == "Preferred" and cover("Preferred Stock and Notes")[0] == "Preferred", "preferred stock still is")
check(cover("Common Stock", "We have entered into an ATM Equity Offering Sales Agreement with Broker LLC.")[2] == cover("Common Stock", "sales deemed to be \u201cat the market\u201d offerings")[2]
      == cover("Common Stock", "sales deemed to be \u201cat the market,\u201d offerings")[2] == cover("Common Stock", "We may sell shares from time to time under the several equity sales agreements with the agents.")[2] == "At the market", "other words for a program at the market")
check(cover("Principal at Risk Securities Linked to the Common Stock of Acme Inc. due 2028")[0] == cover("3,000,000 ETRACS Crude Oil Shares Covered Call ETNs due April 24, 2037")[0]
      == cover("Units", "$10 principal amount per unit")[0] == "Structured notes", "notes on shares are not shares")
check(cover("$ 5.75% Fixed Rate Senior Notes due 2034")[1] == "5.75% Fixed Rate Senior Notes due 2034", "an amount left blank is left out")
check(cover("Medium-Term Notes, Series AA", "$", "Fixed Rate Callable Notes", "Notes due December 31, 2033")[1] == "Fixed Rate Callable Notes; Notes due December 31, 2033", "the note, not the program it belongs to")
check(cover("Medium-Term Notes, Series B", "Fully and Unconditionally Guaranteed by Big Bank", "$20,800,000", "Fixed Rate Callable Notes")[1] == "$20,800,000 Fixed Rate Callable Notes", "with its amount")
check(cover("Medium-Term Notes, Series C", "Terms of the Notes")[:2] == ("Debt", "Medium-Term Notes, Series C"), "the program when nothing else is named")
check(cover("Proxy Statement/Prospectus", "Q. Will shareholders receive new shares of the Acquiring Fund?")[:2] == (None, None), "a merger put to a vote is no offering")
check(O.read_cover(b"%PDF-1.7 prospectus")["type"] is None, "a PDF is not read")
check(O.read_cover("<TEXT><p>Prospectus supplement</p><p>€500,000,000 3.9% Notes due 2029</p>".encode("cp1252"))["security"] == "€500,000,000 3.9% Notes due 2029", "a Windows-1252 file")
try:
    O.read_cover(b"<html><body>Site maintenance</body></html>")
    check(False, "a maintenance page is an error")
except C.CompositeError as ex:
    check(C.kind_of(ex) == "upstream", "a maintenance page: asked for again")
check(O.parties({"display_names": ["Oatly Group AB  (OTLY)  (CIK 0001843586)", "BANK  /DE/  (BAC, BAC-PB)  (CIK 0000070858)", "Trust (2026)  (CIK 0000000001)"]})
      == [("Oatly Group AB", ["OTLY"], "0001843586"), ("BANK", ["BAC", "BAC-PB"], "0000070858"), ("Trust (2026)", [], "0000000001")], "names without the state EDGAR adds, tickers, CIK")
check(O.ticker_of(O.parties({"display_names": ["BARCLAYS BANK PLC  (DJP, GRN)  (CIK 0000312070)"]})) == "BCS", "a bank whose own tickers are notes shows its parent's shares")

SEC_LIST = {str(i): {"cik_str": c, "ticker": t} for i, (c, t) in enumerate(((1137774, "PRU"), (1889539, "CRBG"), (1889539, "CRBD"), (1137774, "PRS"), (1137774, "PFH"), (77, "NEWCO"), (88, "TAVIU"), (88, "TAVI")))}


def shown_ticker(names, listed=SEC_LIST):
    C._cache.clear()
    C._neg.clear()
    C._backoff.clear()
    for f in C.CACHE_DIR.glob("sec_company_tickers*.json"):
        f.unlink()
    with no_retry_delays(), serve({r"company_tickers\.json": listed}) as rec:
        try:
            return O.ticker_of(O.parties({"display_names": names})), len(rec.urls)
        finally:
            C._cache.clear()


check(shown_ticker(["PRUDENTIAL FINANCIAL INC  (PFH, PRH, PRS, PRU)  (CIK 0001137774)"])[0] == "PRU" and shown_ticker(["Corebridge Financial, Inc.  (CRBD, CRBG)  (CIK 0001889539)"])[0] == "CRBG",
      "the shares, not the listed notes that come first by name")
check(shown_ticker(["Tavia Acquisition Corp.  (TAVI, TAVIR, TAVIU)  (CIK 0000000088)"]) == ("TAVI", 0) and shown_ticker(["Solo  (SOLO)  (CIK 0000000099)"]) == ("SOLO", 0), "the share the units and rights are named after, without asking")
check(shown_ticker(["Carmart  (CRMT, CRMTQ)  (CIK 0000000044)"]) == ("CRMTQ", 0), "after a bankruptcy filing the shares trade with a Q")
check([shown_ticker([f"X  ({t})  (CIK 0000000043)"])[0] for t in ("MS, MS-PA, MS-PQ", "LVWR, LVWWQ", "INV, INVLQ, INVVQ")] == ["MS", "LVWR", "INV"], "a preferred of series Q or a warrant is not the shares")
check(shown_ticker(["Blank Check VI  (KCA-UN, KCAC-WT)  (CIK 0000000077)"])[0] == "NEWCO", "units and warrants only: the company's ticker today")
check(shown_ticker(["Unlisted  (XA, YB)  (CIK 0000000066)"])[0] == "XA", "not in the SEC's list: as the search gives it")
check(shown_ticker(["PRUDENTIAL FINANCIAL INC  (PFH, PRU)  (CIK 0001137774)"], "http5xx")[0] is None, "without the SEC's list no ticker is guessed")
check(shown_ticker(["Depositor  (CIK 0000000055)", "Parent  (PRNT)  (CIK 0000000056)"])[0] == "PRNT", "the first registrant that has one")

# ---------------------------------------------------------------- offerings
A, B, CC, D, E, F = (f"0000000001-26-00000{i}" for i in range(1, 7))
N = {k: f"{k} Corp  ({k})  (CIK 000000{i}000)" for i, k in enumerate(("AAA", "BBB", "CCC", "DDD"), 1)}
BANK = "BIG BANK CORP  (BIG, BIG-PA)  (CIK 0000005000)"
QN, QA, QS = r"search-index\?.*q=prospectus", r"search-index\?.*q=%22asset-backed", r"startdt=2026-12-15&enddt=2026-12-22&q=%22estimated"
DAY = r"startdt=(\S+)&enddt=\1&q=%22estimated"
ROUTES = {QN: answer(hit("424B2", "2026-12-17", D, [BANK], "d.pdf"), hit("424B2", "2026-12-17", D, [BANK]), hit("424B2", "2026-12-17", D, [BANK], "fee.htm", file_type="EX-FILING FEES"), hit("424B2", "2026-12-16", F, [BANK])),
          QA: answer(hit("424B2", "2026-12-15", E, ["Mortgage Depositor  (CIK 0000006000)", "Mortgage Trust 2026-1  (CIK 0000006001)"], sics=("6189", "6189"))),
          r"forms=424B5&": answer(hit("424B5", "2026-12-18", A, [N["AAA"]], sics=("2834",)), hit("424B5", "2026-12-21", B, [N["BBB"]], sics=()), hit("424B5", "2026-12-16", CC, [N["CCC"]])),
          QS: answer(hit("424B2", "2026-12-17", "0000000001-26-000050", [BANK]), total=38),
          DAY.replace(r"(\S+)", "(2026-12-22)"): answer(hit("424B2", "2026-12-22", "0000000001-26-000099", [BANK, "Big Bank Finance LLC  (CIK 0000005001)"]),
                                                        hit("424B2", "2026-12-22", "0000000001-26-000098", ["Trust 9  (CIK 0000005002)"], sics=("6189",))),
          DAY: answer(),
          r"000000000126000001/d\.htm$": page("$450,000,000", "5.800% Notes due 2036"), r"000000000126000002/d\.htm$": page("Up to $75,000,000", "Common Stock", "An At Market Issuance Sales Agreement"),
          r"000000000126000003/d\.htm$": page("Subject to completion", "Depositary Shares", "Series O Preferred Stock"), r"000000000126000004/d\.htm$": page("$2,000,000", "Callable Fixed Rate Notes due 2031", top="Filed under Rule 424(b)(2)"),
          r"000000000126000005/d\.htm$": page("Commercial Mortgage Pass-Through Certificates"), r"000000000126000006/d\.htm$": page("Notes due 2029", "Linked to the Performance of an Index")}
try:
    out, rec = run("offerings", {}, ROUTES)
    check_as_of("offerings", out, "2026-12-21", "newest filing day listed")
    rows = {r["accession"]: r for r in out["results"]}
    check([r["accession"] for r in out["results"]] == [B, A, D, CC, E] and out["status"] == "ok", f"newest first, no structured note ({[r['accession'] for r in out['results']]}, {out['status']})")
    check([rows[k]["type"] for k in (A, B, CC, D, E)] == ["Debt", "Equity", "Preferred", "Debt", "Asset-backed"], f"types ({[(k, v['type']) for k, v in rows.items()]})")
    check(rows[E]["issuer"] == "Mortgage Depositor / Mortgage Trust 2026-1" and rows[E]["ticker"] is None and rows[D]["ticker"] == "BIG" and rows[D]["document_url"].endswith("/5000/000000000126000004/d.htm"),
          f"issuer, ticker, link: the HTML document, not its PDF copy or an exhibit ({rows[E]}, {rows[D]})")
    check(out["structured_count"] == 38 and any(n.startswith("About 38 structured notes") for n in out["notes"]) and "Filings by type: Debt 2, Asset-backed 1, Equity 1, Preferred 1." in out["notes"], f"38 - 1 + 1 ({out['notes']})")
    check("not a completed sale" in out["convention"] and all("startdt=2026-12-15&enddt=2026-12-22" in u for u in rec.urls if "search-index" in u), "7 days; an offer, not a sale")
    out, rec = run("offerings", {"kind": "equity"}, ROUTES)
    check([r["accession"] for r in out["results"]] == [B, CC] and not any("/Archives/" in u for u in rec.urls), "shares and preferred; a cover is read once")
    out, _ = run("offerings", {"kind": "debt", "days": "3"}, ROUTES)
    check_as_of("offerings", out, "2026-12-18", "debt only")
    real = O.search
    O.search = lambda *a, **k: (*real(*a, **k)[:2], 1) if a[1] == a[2] == dt.date(2026, 12, 22) else real(*a, **k)
    try:
        out, _ = run("offerings", {"kind": "structured"}, ROUTES)
        check(any(n.startswith("EDGAR's search counts 1 more document(s)") for n in out["notes"]), f"a structured note counted but not listed is said ({out['notes']})")
    finally:
        O.search = real
    out, _ = run("offerings", {"kind": "structured"}, ROUTES)
    check([(r["form"], r["filing_date"], r["type"]) for r in out["results"]] == [("424B2", "2026-12-22", "Structured notes"), ("424B2", "2026-12-16", "Structured notes")]
          and any("newest 2 of about 38" in n for n in out["notes"]), f"structured: from the index, and the one its cover shows ({out['results']}, {out['notes']})")
    out, _ = run("offerings", {}, {**ROUTES, QN: "http5xx"})
    check(out["status"] == "partial" and {r["form"] for r in out["results"]} == {"424B5"} and out["structured_count"] is None, f"without the 424B2 search nothing is called structured ({out['status']}, {out['structured_count']})")
    try:
        run("offerings", {"kind": "structured"}, {**ROUTES, DAY.replace(r"(\S+)", "(2026-12-22)"): "http5xx"})
        check(False, "no structured notes without the search for them")
    except C.CompositeError as ex:
        check(C.kind_of(ex) == "upstream", "structured without the search: upstream")
    clear_disk()
    out, _ = run("offerings", {}, {**ROUTES, r"000000000126000001/d\.htm$": "http5xx"})
    lost = next(r for r in out["results"] if r["accession"] == A)
    check(out["status"] == "partial" and lost["type"] == "Not read" and lost["security"] is None, f"a cover that fails: listed, not typed ({lost})")
    clear_disk()
    O.READ_CAP = 2
    out, _ = run("offerings", {}, ROUTES)
    check(out["status"] == "partial" and sum(r["type"] == "Not read" for r in out["results"]) == 3 and next(r for r in out["results"] if r["accession"] == B)["type"] == "Equity",
          f"the newest covers first, the rest later (the asset-backed one is known by its industry code) ({[(r['accession'], r['type']) for r in out['results']]})")
    O.READ_CAP = 160
    none = answer()
    out, _ = run("offerings", {}, {r"search-index": none})
    check(out["results"] == [] and "No such prospectus supplement filed since 2026-12-15" in out["as_of_na"], f"an empty week has a reason ({out.get('as_of_na')})")
finally:
    clear_disk()
    C._cache.clear()

# ---------------------------------------------------------------- late filings
S = [f"0000000002-26-00000{i}" for i in range(9)]
NT = answer(hit("NT 10-Q", "2026-12-10", S[0], [N["AAA"]], period="2026-10-31"), hit("NT 10-Q/A", "2026-12-11", S[1], [N["AAA"]], period="2026-10-31"), hit("NT 10-K", "2026-12-01", S[2], [N["BBB"]], period="2026-08-31"),
            hit("NT 10-Q", "2026-12-04", S[3], [N["CCC"]], period="2026-12-04"), hit("NT 10-Q", "2026-12-14", S[4], [N["DDD"]], period="2026-10-31"))
REPORTS = answer(hit("10-Q", "2026-12-15", S[5], [N["AAA"]], "q.htm", "2026-10-31"), hit("10-Q", "2026-12-15", S[5], [N["AAA"]], "ex99.htm", "2026-10-31", file_type="EX-99.1"), hit("10-Q", "2026-12-16", S[6], [N["BBB"]], period="2026-11-30"),
                 hit("10-Q", "2026-12-09", S[7], [N["CCC"]], period="2026-10-25"), hit("10-Q/A", "2026-12-21", S[8], [N["DDD"]], period="2026-10-31"), hit("10-Q", "2026-12-18", "0000000002-26-000010", [N["DDD"]], period="2026-07-31"))
LATE = {r"forms=NT\+10-K": NT, r"forms=10-K%2C10-Q": REPORTS}
try:
    out, rec = run("late_filings", {}, LATE)
    check_as_of("late_filings", out, "2026-12-14", "newest notice")
    got = {r["ticker"]: r for r in out["results"]}
    check({k: (r["status"], r["days"], r["report_date"]) for k, r in got.items()} == {"AAA": ("Report filed since", 5, "2026-12-15"), "BBB": ("No report found yet", 21, None),
                                                                                      "CCC": ("Report filed since", 5, "2026-12-09"), "DDD": ("No report found yet", 8, None)}, f"days ({got})")
    check(got["AAA"]["report_url"].endswith("/000000000226000005/q.htm") and got["AAA"]["note"] is None and got["AAA"]["document_url"].endswith("/000000000226000000/d.htm"), "links to the report and to the first notice")
    check(got["CCC"]["note"] == "The notice names 2026-12-04 as the period; the report is for 2026-10-25." and got["DDD"]["note"] == "A 10-Q for 2026-07-31 was filed on 2026-12-18." and got["BBB"]["note"] is None,
          f"notes ({got['CCC']['note']}, {got['DDD']['note']})")
    check(out["notes"] == ["4 notices: a report followed for 2, none found yet for 2.", "1 repeated or corrected notice(s) for the same period are left out: the first one counts."], f"counts ({out['notes']})")
    check("does not say whether a company is within that time" in out["convention"] and any("ciks=0000001000%2C0000002000%2C0000003000%2C0000004000" in u for u in rec.urls), "no claim about deadlines; one search for all companies")
    out, _ = run("late_filings", {"show": "open"}, LATE)
    check([r["ticker"] for r in out["results"]] == ["DDD", "BBB"], "those without a report")
    out, _ = run("late_filings", {"show": "filed", "days": "90"}, {**LATE, r"forms=NT\+10-K": answer(hit("NT 10-K", "2026-10-01", S[2], [N["BBB"]], period="2026-06-30")),
                                                                 r"forms=10-K%2C10-Q": answer(hit("10-KT", "2026-09-30", S[5], [N["BBB"]], period="2026-06-30"))})
    check_as_of("late_filings", out, "2026-10-01", "another window")
    check(out["results"][0]["days"] is None and out["results"][0]["note"] == "The report was filed before the notice.", f"a report before the notice has no days ({out['results']})")
    out, _ = run("late_filings", {}, {**LATE, r"forms=10-K%2C10-Q": "http5xx"})
    check(out["status"] == "partial" and {(r["status"], r["days"]) for r in out["results"]} == {(None, None)}, f"a failed search is not 'no report found' ({out['results'][0]})")
    # 150 reports: more than a page may leave one out, so each half of the companies is asked for alone; a half that fails or lists fewer than it counts is not 'no report found'
    many = json.loads(json.dumps(REPORTS))
    many["hits"]["total"]["value"] = 150
    ALL, LEFT, RIGHT = (r"forms=10-K%2C10-Q.*ciks=" + "%2C".join(c) + "&" for c in (["0000001000", "0000002000", "0000003000", "0000004000"], ["0000001000", "0000002000"], ["0000003000", "0000004000"]))
    out, rec = run("late_filings", {}, {r"forms=NT\+10-K": NT, ALL: many, LEFT: REPORTS, RIGHT: REPORTS})
    check(out["status"] == "ok" and {r["ticker"]: r["days"] for r in out["results"]} == {"AAA": 5, "BBB": 21, "CCC": 5, "DDD": 8} and len(rec.urls) == 4, f"by halves ({out['status']}, {rec.urls})")
    empty = json.loads(json.dumps(answer()))
    empty["hits"]["total"]["value"] = 1
    for bad, why in (("http5xx", "a half that fails"), (empty, "one report counted, none listed")):
        out, _ = run("late_filings", {}, {r"forms=NT\+10-K": NT, ALL: many, LEFT: REPORTS, RIGHT: bad})
        check(out["status"] == "partial" and {r["ticker"]: r["status"] for r in out["results"]} == {"AAA": "Report filed since", "BBB": "No report found yet", "CCC": "Report filed since", "DDD": None}, f"{why} ({out['results']})")
        out, _ = run("late_filings", {"show": "open"}, {r"forms=NT\+10-K": NT, ALL: many, LEFT: REPORTS, RIGHT: bad})
        check([r["ticker"] for r in out["results"]] == ["BBB"], f"{why}: not listed as without a report")
    # one server counts a report it does not list, the next counts none; the third failed page is the last one asked for
    real = O._page
    try:
        for answers, doubt, asked in (([([], 1), ([], 0)], {"1", "2"}, 2), ([([{"_id": "a"}], 2), ([{"_id": "b"}], 2)], set(), 2), ([C.CompositeError("HTTP 500", kind="upstream")] * 9, {"1", "2"}, 1)):
            left = list(answers)

            def page(params, at):
                got = left.pop(0)
                if isinstance(got, Exception):
                    raise got
                return got
            O._page = page
            got = O.company_hits({}, ["1", "2"])
            check(got[1] == doubt and len(answers) - len(left) == asked, f"the highest count stands ({got}, {len(answers) - len(left)})")
        left = [C.CompositeError("HTTP 500", kind="upstream")] * 9
        got = O.company_hits({}, [str(i) for i in range(9)], 1, 9)
        check(len(left) == 6 and len(got[1]) == 9 and got[2], f"none after three that failed ({len(left)})")
    finally:
        O._page = real
    out, _ = run("late_filings", {}, {r"search-index": answer()})
    check(out["results"] == [] and "No late-filing notice since 2026-11-22" in out["as_of_na"], "none: a reason")
finally:
    C._cache.clear()

refused("offerings", {"kind": "loans"}, "input")
refused("offerings", {"days": "30"}, "input")
refused("late_filings", {"days": "7"}, "input")
refused("late_filings", {"show": "late"}, "input")
check([C.static_sources(v, {})[0]["name"] for v in ("offerings", "late_filings")] == ["SEC EDGAR"] * 2, "static sources")
done("test_offerings")
