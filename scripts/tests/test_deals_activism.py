"""Deal and activist filings (composite/equity/deals_activism.py), offline. Worked by hand, today being 2026-12-22, 30 days:

  T1  SC TO-T    2026-12-21  Target One, by Bidder AG          T2  SC TO-T/A  2026-12-18  the same offer, amended
  P1  PREM14A    2026-12-02  Seller Inc                        D1  DEFM14A    2026-12-21  Voter Corp (a later number than T1: first of the day)
  R1  SC 14D9    2026-12-19  Target One                        A1  DFAN14A    2026-12-17  Old Hotels, by Holder LP
  A2  DFAN14A    2026-12-16  one party only: who filed it is not known
  Form 425: 362 in the index, listed only when picked; 2 here (a company's own, and one filed by the other party).
By form: SC TO-T 2 (1 amendment), PREM14A 1, DEFM14A 1, SC 14D9 1, DFAN14A 2.
"""

import datetime as dt
import re

from _common import check, check_as_of, done, refused

import composite as C
from _fixtures import no_retry_delays, serve
from composite.equity import offerings as O

O._today = lambda: dt.date(2026, 12, 22)
CORE_Q, Q425 = r"forms=SC\+TO-T%2CPREM14A%2CDEFM14A%2CSC\+14D9%2CDFAN14A&", r"forms=425&"


def hit(form, filed, n, *names):
    return {"_id": f"0000000003-26-{n:06d}:d.htm", "_source": {"adsh": f"0000000003-26-{n:06d}", "form": form, "file_type": form, "file_date": filed, "display_names": list(names),
                                                              "ciks": [re.search(r"CIK (\d+)", x)[1] for x in names]}}


def answer(hits, total=None):
    return {"hits": {"total": {"value": len(hits) if total is None else total}, "hits": list(hits)}}


def run(params, routes):
    C._cache.clear()
    C._backoff.clear()
    C._neg.clear()
    with no_retry_delays(), serve(routes) as rec:
        return C.dispatch("deals_activism", params), rec


ONE, BID = "Target One, Inc.  (TGT1, TGT1W)  (CIK 0000001001)", "Bidder AG  (BIDR)  (CIK 0000001002)"
CORE = answer([hit("SC TO-T", "2026-12-21", 1, ONE, BID), hit("SC TO-T/A", "2026-12-18", 2, ONE, BID), hit("PREM14A", "2026-12-02", 3, "Seller Inc  (CIK 0000001003)"),
               hit("DEFM14A", "2026-12-21", 4, "Voter Corp  (VOTE)  (CIK 0000001004)"), hit("SC 14D9", "2026-12-19", 5, ONE),
               hit("DFAN14A", "2026-12-17", 6, "Old Hotels Inc.  (OLD, OLD-PB)  (CIK 0000001005)", "Holder LP  (CIK 0000001006)"),
               hit("DFAN14A", "2026-12-16", 7, "Someone LP  (CIK 0000001007)")])
C425 = answer([hit("425", "2026-12-22", 20, "Shell Corp  (SHEL1)  (CIK 0000002001)"), hit("425", "2026-12-20", 21, ONE, BID)])
ROUTES = {CORE_Q: CORE, Q425: answer(C425["hits"]["hits"], 362)}
try:
    out, rec = run({}, ROUTES)
    check_as_of("deals_activism", out, "2026-12-21", "newest filing day")
    rows = out["results"]
    check([int(r["accession"][-2:]) for r in rows] == [4, 1, 5, 2, 6, 7, 3] and out["status"] == "ok", f"newest first ({[r['accession'] for r in rows]}, {out['status']})")
    by = {int(r["accession"][-2:]): r for r in rows}
    check([by[i]["type"] for i in range(1, 8)] == ["Tender offer", "Tender offer", "Merger proxy, preliminary", "Merger proxy, final", "Target's response", "Outside proxy material", "Outside proxy material"], "types")
    check((by[1]["company"], by[1]["ticker"], by[1]["filed_by"]) == ("Target One, Inc.", "TGT1", "Bidder AG") and by[2]["form"] == "SC TO-T/A", f"the target first, then who filed ({by[1]})")
    check(by[3]["filed_by"] == by[4]["filed_by"] == by[5]["filed_by"] == "The company" and by[3]["ticker"] is None, "one party: the company's own filing")
    check(by[7]["filed_by"] is None and "1 filing(s) name one party only: open them to see who filed." in out["notes"], "a holder's filing with one party: who filed is not claimed")
    check(by[1]["document_url"] == "https://www.sec.gov/Archives/edgar/data/1001/000000000326000001/d.htm", f"link ({by[1]['document_url']})")
    check("Filings by form: SC TO-T 2 (/A: 1), PREM14A 1, DEFM14A 1, SC 14D9 1, DFAN14A 2." in out["notes"] and any(n.startswith("362 merger communications (Form 425) are left out") for n in out["notes"]), f"counts ({out['notes']})")
    check(not any(r["form"] == "425" for r in rows) and "not a completed deal" in out["convention"] and all("startdt=2026-11-22&enddt=2026-12-22" in u for u in rec.urls), "425 is off; no claim that a deal closes")

    out, rec = run({"kind": "425", "days": "7"}, ROUTES | {Q425: C425})
    check_as_of("deals_activism", out, "2026-12-22", "425 only")
    check([(r["company"], r["filed_by"]) for r in out["results"]] == [("Shell Corp", "The company"), ("Target One, Inc.", "Bidder AG")] and len(rec.urls) == 1, f"425 when picked ({out['results']})")
    out, _ = run({"kind": "activist"}, ROUTES)
    check_as_of("deals_activism", out, "2026-12-17", "activist proxies only")
    check([r["form"] for r in out["results"]] == ["DFAN14A"] * 2 and out["sources"][0]["url"].endswith("forms=DFAN14A"), "one type, its own source link")
    out, _ = run({"kind": "tender"}, ROUTES | {CORE_Q: answer([])})
    check(out["results"] == [] and out["as_of_na"] == "No such filing since 2026-11-22.", "none: a reason")

    # the count of 425 filings fails: the list stands, the answer is partial
    out, _ = run({}, ROUTES | {Q425: "http5xx"})
    check(out["status"] == "partial" and len(out["results"]) == 7 and not any("425" in n and "left out" in n for n in out["notes"]), "no count is made up")
    try:
        run({}, {CORE_Q: "http5xx", Q425: C425})
        check(False, "no list, no answer")
    except C.CompositeError as ex:
        check(C.kind_of(ex) == "upstream", "the search fails: an error, not an empty list")

    # 150 filings, and five that fall between two pages: page 2 repeats numbers 95 to 99 instead of listing 100 to 104; half a page apart they are found
    every = [hit("DFAN14A", "2026-12-10", 100 + i, ONE, BID) for i in range(150)]
    pages = {CORE_Q + ".*from=0$": answer(every[:100], 150), CORE_Q + ".*from=100$": answer([*every[95:100], *every[105:]], 150), CORE_Q + ".*from=50$": answer(every[50:], 150)}
    out, rec = run({}, {**pages, Q425: answer([])})
    check(len(out["results"]) == 150 and out["status"] == "ok", f"all 150 ({len(out['results'])}, {out['status']})")
    lost = {CORE_Q + ".*from=(50|25|125)$": answer(every[50:100], 150), Q425: answer([])}
    out, _ = run({}, {k: v for k, v in pages.items() if "=50" not in k} | lost)
    check(len(out["results"]) == 145 and out["status"] == "partial", f"145 of 150 is said ({len(out['results'])}, {out['status']})")
    out, _ = run({}, {k: v for k, v in pages.items() if "=50" not in k} | lost | {CORE_Q + ".*from=100$": answer(every[100:149], 150)})
    check(len(out["results"]) == 149 and out["status"] == "ok" and any(n.startswith("EDGAR's search counts 1 more document(s) than it lists") for n in out["notes"]), f"a count one too high is said, not taken for a failure ({out['notes']})")
    out, _ = run({}, {k: v for k, v in pages.items() if "=50" not in k} | {CORE_Q + ".*from=(50|25|125)$": "http5xx", CORE_Q + ".*from=100$": answer(every[100:149], 150), Q425: answer([])})
    check(len(out["results"]) == 149 and out["status"] == "partial", f"one missing after a failed request is no difference of counts ({len(out['results'])}, {out['status']})")
    out, _ = run({}, {CORE_Q: answer(every[:1], 2), Q425: answer([])})
    check(len(out["results"]) == 1 and out["status"] == "partial", f"nor is one missing from a single page ({out['status']})")
    out, _ = run({}, {**pages, CORE_Q + ".*from=100$": "http5xx", Q425: answer([])})
    check(len(out["results"]) == 150 and out["status"] == "ok", "a page that fails is made good by the second reading")
finally:
    C._cache.clear()

refused("deals_activism", {"kind": "rumours"}, "input")
refused("deals_activism", {"days": "365"}, "input")
check(C.static_sources("deals_activism", {})[0]["name"] == "SEC EDGAR", "static sources")
done("test_deals_activism")
