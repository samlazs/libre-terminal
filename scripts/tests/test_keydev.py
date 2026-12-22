"""Key developments (terminal/keydev.py): SEC 8-K item codes decoded by hand, severity tags, category filters, newest
first, an empty filter dated by a reason, and a listing elsewhere refused before any call."""

from _common import check, check_as_of, done, refused

import composite as C
import keydev as K

# ---- decoding: one item, several (9.01 dropped beside them), 9.01 alone, an unknown code kept
check(K.parse_items("2.02,9.01") == ["2.02", "9.01"] and K.parse_items("Item 5.02; Item 9.01") == ["5.02", "9.01"]
      and K.parse_items(None) == [] and K.parse_items("1.01, 1.01") == ["1.01"], "item codes parsed in order, once each")
check(K.event_label(["2.02"]) == "Earnings / Results", "single item: 2.02 = Earnings / Results")
check(K.event_label(["1.01", "2.03", "9.01"]) == "Material Agreement; Financial Obligation", "exhibits dropped beside substantive items")
check(K.event_label(["9.01"]) == "Exhibits", "9.01 alone stays Exhibits")
check(K.event_label(["6.03"]) == "Item 6.03" and K.event_label(["8.01", "6.03"]) == "Other Material Event; Item 6.03", "unknown codes stay visible")
check(K.event_label([]) == "Current report", "a filing with no items is still listed")
check(len(K.ITEMS) == 25 and K.ITEMS["1.05"] == "Cybersecurity Incident" and K.ITEMS["4.02"] == "Non-Reliance on Financials", "the item list")

primary = "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/main.htm"
for code in ("2.02", "7.01"):
    check(K.decode({"items": code, "report_url": primary})["primary_url"] == primary, code + " offers EX-99.1")
docs = K.C._filing_documents
try:
    K.C._filing_documents = lambda url: [{"type": "EX-99.10", "url": primary},
                                        {"type": "EX-99.1", "url": primary.replace("123/", "124/")}]
    check(not K.exhibit(primary)["url"], "reject similar exhibit numbers and different accessions")
    K.C._filing_documents = lambda url: [{"type": "EX-99.1", "url": primary.replace("main", "ex991")}]
    check(K.exhibit(primary) == {"url": primary.replace("main", "ex991"), "type": "EX-99.1"}, "same accession and exact exhibit type")

    def pick(*types):
        K.C._filing_documents = lambda url: [{"type": t, "url": primary.replace("main", f"d{i}")} for i, t in enumerate(types)]
        return K.exhibit(primary)["type"]
    check(pick("EX-99", "EX-99.01", "EX-99.2", "EX-99.1") == "EX-99.1" and pick("EX-99", "EX-99.10", "EX-99.01") == "EX-99.01"
          and pick("8-K", "EX-99.2", "EX-99") == "EX-99", "EX-99.1, then EX-99.01, then a bare EX-99, whatever the filed order")
    check(pick("EX-99.2", "EX-99.10", "EX-99.11", "EX-99.02", "EX-10.1") is None, "never another exhibit")
    K.C._filing_documents = lambda url: []
    try:
        K.exhibit(primary)
        check(False, "a failed document lookup raises")
    except K.C.CompositeError as e:
        check(e.kind == "upstream", "a failed document lookup is a source error (retry), not a missing exhibit")
    K.C._filing_documents = lambda url: [{"type": "EX-99", "url": primary.replace("main", "deck")},
                                        {"type": "EX-99.1", "url": primary.replace("main.htm", "pr.txt")}]
    check(K.exhibit(primary)["type"] == "EX-99.1", "a text-file EX-99.1 still outranks a bare EX-99")
    K.C._filing_documents = lambda url: [{"type": "EX-99.1", "url": primary.replace("123/main", "124/other")},
                                        {"type": "EX-99", "url": primary.replace("main", "deck")}]
    check(K.exhibit(primary) == {"url": primary.replace("main", "deck"), "type": "EX-99"},
          "another filing's EX-99.1 never outranks this filing's bare EX-99, which keeps its own label")
finally:
    K.C._filing_documents = docs

# ---- severity: the highest of the filing's items
check(K.severity(["4.02", "9.01"]) == "Alert" and K.severity(["1.05"]) == "Alert" and K.severity(["5.01", "5.02"]) == "Alert", "Alert items")
check(K.severity(["2.02", "9.01"]) == "Major" and K.severity(["5.07"]) == "Major" and K.severity(["1.02", "7.01"]) == "Major", "Major items")
check(K.severity(["7.01", "9.01"]) == "Routine" and K.severity(["9.01"]) == "Routine" and K.severity(["6.03"]) == "Routine", "Routine items")

RAW = [
    {"filing_date": "2026-10-30", "accepted_date": "2026-10-30 16:31:00", "report_date": "2026-10-30", "report_type": "8-K", "items": "2.02,9.01",
     "filing_detail_url": "https://www.sec.gov/Archives/edgar/data/320193/a-index.htm", "primary_doc_description": "8-K"},
    {"filing_date": "2026-11-20", "accepted_date": "2026-11-20 08:00:00", "report_date": "2026-11-18", "report_type": "8-K", "items": "5.02",
     "report_url": "https://www.sec.gov/Archives/edgar/data/320193/b.htm"},
    {"filing_date": "2026-09-02", "report_date": "2026-08-29", "report_type": "8-K", "items": "1.01,2.03,9.01",
     "filing_detail_url": "https://www.sec.gov/c-index.htm"},
    {"filing_date": "2026-11-20", "accepted_date": "2026-11-20 17:05:00", "report_date": "2026-11-20", "report_type": "8-K/A", "items": "7.01,9.01",
     "filing_detail_url": "https://www.sec.gov/d-index.htm"},
    {"filing_date": "2026-08-01", "report_date": "2026-07-30", "report_type": "8-K", "items": "4.02", "filing_detail_url": "https://www.sec.gov/e-index.htm"},
    {"filing_date": "2026-07-01", "report_type": "10-Q", "items": "", "filing_detail_url": "https://www.sec.gov/q-index.htm"},   # not an 8-K
]

rows = K.feed(RAW, "all", 25)
check([r["filing_date"] for r in rows] == ["2026-11-20", "2026-11-20", "2026-10-30", "2026-09-02", "2026-08-01"], "newest first, 10-Q left out")
check(rows[0]["event"] == "Reg FD / Presentation" and rows[0]["form"] == "8-K/A", "same day: the later acceptance first")
check(rows[1] == {"filing_date": "2026-11-20", "accepted_date": "2026-11-20 08:00:00",
                  "event": "Officer / Director Change", "severity": "Major", "items": "5.02", "report_date": "2026-11-18",
                  "form": "8-K", "description": "", "document_url": "https://www.sec.gov/Archives/edgar/data/320193/b.htm"}, f"a row's fields ({rows[1]})")
check(rows[2]["event"] == "Earnings / Results" and rows[2]["items"] == "2.02, 9.01" and rows[2]["document_url"].endswith("a-index.htm"), "earnings row")
check(rows[4]["severity"] == "Alert" and rows[4]["event"] == "Non-Reliance on Financials", "4.02 is an Alert")
check(len(K.feed(RAW, "all", 2)) == 2, "limit")
check(rows[4]["accepted_date"] is None, "missing acceptance is not fabricated from filing date")
saved_full = C.api_full
try:
    answer = {"results": RAW[:5]}
    seen_kw = []

    def fake_full(*args, **kwargs):
        seen_kw.append(kwargs)
        return answer

    C.api_full = fake_full
    review = K.review_filings("aapl")
    check(review == {"symbol": "AAPL", "results": rows, "complete": True, "total": 5} and "start_date" in seen_kw[-1],
          "complete review uses bounded start_date and retains every decoded row")
    answer = {"results": []}
    quiet = K.review_filings("AAPL", since="2026-11-20")
    check(quiet == {"symbol": "AAPL", "results": [], "complete": True, "total": 0}
          and seen_kw[-1]["start_date"] == "2026-11-13",
          "since window adds 7-day overlap and accepts empty quiet-period responses")
    for answer in ({"results": RAW}, {"results": RAW[:1] * K.REVIEW_LIMIT}, {"results": RAW[:1], "extra": {"truncated": True}},
                   {"results": RAW[:1], "total": 2}, {"results": [{"report_type": "8-K"}]},
                   {"results": [{**RAW[0], "accepted_date": "bad"}]}, {"results": RAW[:1], "warnings": ["partial"]}):
        check(not K.review_filings("AAPL")["complete"], "capped, partial, malformed or skipped rows block review")
    for answer in ({"results": None}, {"results": []}, {"error": "unavailable"}, {"results": [None]}):
        try:
            K.review_filings("AAPL")
            check(False, "unverified response must fail")
        except C.CompositeError as error:
            check(error.kind == "upstream", "missing or broken SEC response fails closed")
finally:
    C.api_full = saved_full

# ---- category filters
check([r["items"] for r in K.feed(RAW, "alert", 25)] == ["4.02"], "alert")
check([r["items"] for r in K.feed(RAW, "leadership", 25)] == ["5.02"], "leadership")
check([r["items"] for r in K.feed(RAW, "deals", 25)] == ["1.01, 2.03, 9.01"], "deals")
check([r["items"] for r in K.feed(RAW, "earnings", 25)] == ["2.02, 9.01"], "earnings")
check([r["items"] for r in K.feed(RAW, "regfd", 25)] == ["7.01, 9.01"], "regfd")

# ---- through dispatch: envelope, as_of, empty filter, bad category, a listing elsewhere
saved = C.api
calls = []


def fake_api(base, path, **kw):
    calls.append((path, kw))
    return {"AAPL": RAW, "MSFT": RAW[1:3], "NOEV": RAW[:1]}.get(kw.get("symbol"), [])


try:
    C.api = fake_api
    C._cache.clear()
    out = C.dispatch("key_developments", {"symbol": "AAPL"})
    check(calls and calls[0][0] == "equity/fundamental/filings" and calls[0][1]["form_type"] == "8-K" and calls[0][1]["provider"] == "sec"
          and calls[0][1]["limit"] == 60, f"SEC 8-K filings asked for ({calls[:1]})")
    check(len(out["results"]) == 5 and out["sources"][0]["name"] == "SEC EDGAR" and "AAPL" in out["sources"][0]["detail"], "envelope: rows and source")
    check_as_of("key_developments", out, "2026-11-20", "AAPL")
    out = C.dispatch("key_developments", {"symbol": "MSFT", "category": "deals"})
    check([r["items"] for r in out["results"]] == ["1.01, 2.03, 9.01"], "a category through dispatch")
    check_as_of("key_developments", out, "2026-09-02", "MSFT deals")
    out = C.dispatch("key_developments", {"symbol": "NOEV", "category": "alert"})
    check(out["results"] == [] and not out.get("as_of") and "No matching" in out.get("as_of_na", "") and out["status"] == "ok",
          f"no matching 8-K: a reason, not a contract failure ({out.get('as_of_na')})")
    try:
        C.dispatch("key_developments", {"symbol": "AAPL", "category": "gossip"})
        check(False, "an unknown category is refused")
    except C.CompositeError as e:
        check(C.kind_of(e) == "input" and "alert" in str(e), f"unknown category: input error listing the choices ({e})")
finally:
    C.api = saved
    C._cache.clear()

refused("key_developments", {"symbol": "SAP.DE"}, "not_covered")
refused("key_developments", {"symbol": "7203.T", "category": "alert"}, "not_covered")
check([s["name"] for s in C.static_sources("key_developments", {})] == ["SEC EDGAR"], "static source")
done("test_keydev")
