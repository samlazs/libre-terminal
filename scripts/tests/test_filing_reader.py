"""The filing reader (terminal/composite/equity/filing_text.py and filing_reader.py), offline: filings, lists and index pages written by
hand behind the module's own fetch. Every word of the filings is made up."""

import json

from _common import check, check_as_of, covered, done, make_tmp_dir

import composite as C
import local_paths
from composite.core import contract as K
from composite.equity import filing_reader as R
from composite.equity import filing_text as X

tmp = make_tmp_dir()
local_paths.LOCAL = tmp

# ------------------------------------------------------------------ a page of a word processor into words
B = 'style="font-weight:700"'
PAGE = f"""<html><head><title>x</title></head><body><ix:header><div>hidden figure 77</div></ix:header>
<div {B}>ANNUAL REPORT</div><div>Example Corp. The cover says who files, and that it is a long enough line.</div>
<div><a href="#i1">Item 1.</a> <a href="#i1">Business</a> <a href="#i1">3</a></div><div><a href="#i7">Item 7.</a> <a href="#i7">Management&#8217;s Discussion</a> <a href="#i7">9</a></div>
<div><a href="#i8">Item 8.</a> <a href="#i8">Financial Statements</a> <a href="#i8">12</a></div>
<div id="i1" {B}>Item 1. Business</div><div>We make <b>pumps</b>.</div><div>The sentence goes on over the end of a page and</div><div>4</div>
<div><a href="#toc">Table of Contents</a></div><div>ends here.</div><div>&#8226;</div><div>A point on a line of its own</div>
<div style="display:none">never shown</div>
<div id="i7" {B}>Item 7. Management&#8217;s Discussion</div><div><i>Tariffs</i><br>Tariffs cost us &#8220;much&#8221;. {"Sales rose. " * 120}</div>
<table><tr><td></td><td></td><td colspan="2">2026</td><td></td><td colspan="3">2025</td></tr>
<tr><td>Net sales</td><td></td><td>$</td><td>1,234</td><td></td><td>$</td><td>(56</td><td>)</td></tr>
<tr><td {B}>Total</td><td></td><td colspan="2" {B}>12</td><td></td><td colspan="2">7</td><td>%</td></tr></table>
<div id="i8" {B}>Item 8. Financial Statements</div><div>See tariffs in Item 7.</div><script>alert(1)</script><p>&lt;b&gt;as typed&lt;/b&gt;</p></body></html>"""
doc = X.document(PAGE)
text = "\n".join(b["text"] for b in doc["blocks"])
check([s["title"] for s in doc["sections"]] == ["Cover", "Item 1. Business", "Item 7. Management\u2019s Discussion", "Item 8. Financial Statements"], f"sections from the filing's own contents: {[s['title'] for s in doc['sections']]}")
check("hidden figure" not in text and "never shown" not in text and "alert" not in text, "what nobody sees is left out")
check("over the end of a page and ends here." in text, "a sentence cut by a page number is whole again")
check("\u2022 A point on a line of its own" in text, "a bullet and its words are one line")
check("<b>as typed</b>" in text, "typed markup stays text")
kinds = {b["text"]: b for b in doc["blocks"]}
check(kinds["Item 1. Business"]["kind"] == "h" and kinds["Item 1. Business"]["level"] == 1 and kinds["Tariffs"]["kind"] == "h", "bold lines, and a heading before a line break, are headings")
rows = next(b for b in doc["blocks"] if b["kind"] == "table")["rows"]
plain = [[X._plain(c) for c in r["c"]] for r in rows]
check(plain[1] == ["Net sales", "$1,234", "$(56)"] and plain[0][1:] == ["2026", "2025"] and plain[2] == ["Total", "12", "7%"], f"a sign, its figure and its bracket are one cell under their year: {plain}")

eight = X.document(f"<html><body><div {B}>FORM 8-K</div><div {B}>Item 8.01</div><div {B}>Other Events.</div><div>{'We sold notes. ' * 30}</div><div {B}>Item 9.01</div><div {B}>Exhibits</div><p>None.</p></body></html>")
check([s["title"] for s in eight["sections"]] == ["Cover", "Item 8.01. Other Events.", "Item 9.01. Exhibits"], f"items without contents: {[s['title'] for s in eight['sections']]}")
old = X.document("<DOCUMENT>\n<TYPE>10-K\n<TEXT>\n<PAGE>\nItem 1.  Business\n\nWe made radios\nin a barn.\n\nItem 7.  Management's Discussion\n\nSales      1994     1993\nRadios       10        9\n\n</TEXT></DOCUMENT><DOCUMENT><TEXT>other</TEXT>")
check([b["kind"] for b in old["blocks"]] == ["h", "p", "h", "pre"] and old["blocks"][1]["text"] == "We made radios in a barn." and "other" not in str(old), "a filing of 1994 is plain text: its first document, tables as typed")
long = X.document("<html><body>" + "<p>" + "</p><p>".join("Word " * 400 + "end." for _ in range(200)) + "</p></body></html>")
check(len(long["sections"]) > 3 and long["sections"][0]["title"] == f"Part 1 of {len(long['sections'])}" and long["sections"][-1]["to"] == len(long["blocks"]), "a book without headings comes in parts, none lost")
check(X.document("") == {"blocks": [], "sections": []}, "an empty page")

# ------------------------------------------------------------------ the list and the reader behind the SEC's own files
CIK, ACC = "0000001234", "0000001234-26-000007"
AT = "https://www.sec.gov/Archives/edgar/data/1234/000000123426000007/"


def listing(*rows):
    cols = ("form", "filingDate", "reportDate", "accessionNumber", "primaryDocument", "items", "primaryDocDescription", "acceptanceDateTime")
    return {"name": "EXAMPLE CORP", "filings": {"recent": {c: [r[i] if i < len(r) else "" for r in rows] for i, c in enumerate(cols)}, "files": []}}


SUB = listing(("4", "2026-12-20", "2026-12-18", "0000001234-26-000009", "form4.xml"),
              ("8-K", "2026-12-10", "2026-12-10", "0000001234-26-000008", "k.htm", "2.02,9.01"),
              ("10-K", "2026-11-03", "2026-09-26", ACC, "a.htm"),
              ("424B2", "2026-10-01", "", "0000001234-26-000006", "n.htm"),
              ("DEF 14A", "2026-01-08", "2026-02-24", "0000001234-26-000005", "p.htm"))
SIX = listing(("6-K", "2026-12-30", "2026-12-31", "0000005678-26-000001", "s.htm"), ("20-F", "2026-04-09", "2025-12-31", "0000005678-26-000002", "f.htm"))
SIX_PAGE = (f"<html><body><div {B}>FORM 6-K</div><div>For the month of December 2026</div><div {B}>Muster SE</div><div>Form 20-F [X] Form 40-F [ ]</div>"
            f"<div>Yes ____ No ____X</div><div {B}>Muster buys a wind farm</div><p>{'It is big. ' * 5}</p></body></html>")


def index(form, filed, docs, items=""):
    rows = "".join(f'<tr><td>{i + 1}</td><td>{about}</td><td><a href="{href}">x</a></td><td>{kind}</td><td>1</td></tr>' for i, (about, href, kind) in enumerate(docs))
    return (f'<div id="formName"><strong>Form {form}</strong></div><div class="infoHead">Filing Date</div><div class="info">{filed}</div><div class="infoHead">Period of Report</div>'
            f'<div class="info">2026-09-26</div>{items}<table>{rows}</table><span class="companyName">EXAMPLE CORP (Filer) <acronym>CIK</acronym></span>')


P8 = "/Archives/edgar/data/1234/000000123426000008/"
PAGES = {
    "https://www.sec.gov/files/company_tickers.json": {"0": {"cik_str": 1234, "ticker": "EXC", "title": "EXAMPLE CORP"}, "1": {"cik_str": 5678, "ticker": "MUS", "title": "MUSTER SE"},
                                                      "2": {"cik_str": 1, "ticker": "TWA", "title": "Twin Inc"}, "3": {"cik_str": 2, "ticker": "TWB", "title": "TWIN CORP"}},
    f"https://data.sec.gov/submissions/CIK{CIK}.json": SUB,
    "https://data.sec.gov/submissions/CIK0000005678.json": SIX,
    AT + ACC + "-index.htm": index("10-K", "2026-11-03", [("10-K", "/ix?doc=" + AT[19:] + "a.htm", "10-K"), ("EX-21.1", AT[19:] + "e21.htm", "EX-21.1"), ("chart", AT[19:] + "g1.jpg", "GRAPHIC"),
                                                            ("Complete submission text file", AT[19:] + ACC + ".txt", "&nbsp;")]),
    AT + "a.htm": PAGE,
    AT + "e21.htm": "<html><body><p>Subsidiaries: none at all.</p></body></html>",
    f"https://www.sec.gov{P8}0000001234-26-000008-index.htm": index("8-K", "2026-12-10", [("8-K", P8 + "k.htm", "8-K"), ("PRESS RELEASE", P8 + "e99.htm", "EX-99.1")], "Item 2.02: Results Item 9.01: Exhibits"),
    f"https://www.sec.gov{P8}k.htm": f"<html><body><div {B}>Item 2.02</div><div {B}>Results</div><p>See Exhibit 99.1.</p></body></html>",
    f"https://www.sec.gov{P8}e99.htm": f"<html><body><div {B}>Example sells more pumps</div><p>{'Pumps went up. ' * 20}</p></body></html>",
    "https://www.sec.gov/Archives/edgar/data/5678/000000567826000001/s.htm": SIX_PAGE,
    "https://www.sec.gov/Archives/edgar/data/5678/000000567826000002/0000005678-26-000002-index.htm": index("20-F", "2026-04-09", [("20-F", "/Archives/edgar/data/5678/000000567826000002/f.htm", "20-F")]),
    "https://www.sec.gov/Archives/edgar/data/5678/000000567826000002/f.htm": PAGE,
}
asked = []


def fetch(url, provider=None, parse="text", **_):
    asked.append(url)
    if url not in PAGES:
        raise C.CompositeError(f"no page {url}", kind="upstream")
    got = PAGES[url]
    return json.loads(json.dumps(got))


C.fetch = fetch
import news_lists  # noqa: E402

NAMES = {"MUS.DE": "Muster SE", "NONE.SW": "Keine AG", "TWN.L": "Twin plc"}
news_lists._name = lambda sym: NAMES.get(sym, "")

out = C.dispatch("filings", {"symbol": "EXC"})
check([(r["form"], r["what"]) for r in out["results"]] == [("8-K", "Earnings / Results"), ("10-K", "Annual report"), ("DEF 14A", "Shareholder meeting: votes, directors, pay")],
      f"reports and news in plain words, without insiders and note prospectuses: {out['results']}")
check(out["results"][1]["url"] == AT + "a.htm" and out["company"] == "Example Corp", "each row leads to its document")
check_as_of("filings", out, "2026-12-10", "the newest row shown")
covered("filings", "us", out)
check([r["form"] for r in C.dispatch("filings", {"symbol": "EXC", "show": "all"})["results"]] == ["4", "8-K", "10-K", "424B2", "DEF 14A"], "all of them on request")
check([r["form"] for r in C.dispatch("filings", {"symbol": "EXC", "show": "insiders"})["results"]] == ["4"], "insiders on request")
none = C.dispatch("filings", {"symbol": "EXC", "show": "quarterly"})
check(not none["results"] and "filed nothing of this kind" in none["notes"][-1] and none.get("as_of_na"), "an empty choice says so")

home = C.dispatch("filings", {"symbol": "MUS.DE"})
check(home["results"][0]["what"] == "Muster buys a wind farm" and "read as Muster SE" in home["notes"][0], f"a share listed in Frankfurt is its company at the SEC, its news under their own headline: {home['results'][:1]}")
check_as_of("filings", home, "2026-12-30", "a filer from abroad")
covered("filings", "eur", home)
check(R.subject_of(X.document(f"<html><body><div {B}>MUSTER S.A.</div><div {B}>Muster informs about the sale of</div><div {B}>its barn in Hamburg</div></body></html>"), "Muster SE") == "Muster informs about the sale of its barn in Hamburg",
      "a headline on two lines, and not the company's own name")
for sym, word in (("NONE.SW", "Keine AG does not file"), ("TWN.L", "Twin plc does not file"), ("ZZZZ", "not in the SEC's list")):
    a, b = C.dispatch("filings", {"symbol": sym}), C.dispatch("filing", {"symbol": sym})
    check(not a["results"] and not b["results"] and word in a["notes"][0] and word in b["notes"][0], f"{sym}: no filer, or two of that name: a plain sentence, never a guess ({a.get('notes')})")

one = C.dispatch("filing", {"symbol": "EXC"})
check(one["filing"]["form"] == "10-K" and one["sections"][int(one["section"])]["label"].startswith("Item 7"), "without a choice: the newest annual or quarterly report, at what the management says")
check_as_of("filing", one, "2026-11-03", "the day it was filed")
covered("filing", "us", one)
covered("filing", "eur", C.dispatch("filing", {"symbol": "MUS.DE"}))
check([d["label"] for d in one["documents"]] == ["Report", "Exhibit 21.1: Subsidiaries"], f"documents by what they are, no pictures: {one['documents']}")
check({q["part"] for q in one["quick"]} == {"mda", "business", "figures"}, "buttons only for the parts there are")
table = next(r for r in one["results"] if r["kind"] == "table")
check("Net sales | $1,234 | $(56)" in table["text"] and table["rows"], "a table is there as rows and as text for other programs")
n = len(asked)
found = C.dispatch("filing", {"symbol": "EXC", "find": "TARIFFS", "section": "business"})
check(found["found"]["hits"] == [{"section": "2", "n": 2}, {"section": "3", "n": 1}] and found["section"] == "1" and len(asked) == n, f"a search counts every section and asks nobody again: {found['found']}, {len(asked) - n}")
check(C.dispatch("filing", {"symbol": "EXC", "find": '"much"'})["found"]["hits"][0]["n"] == 1, "straight quotes find curly ones")
check(C.dispatch("filing", {"symbol": "EXC", "find": "x"})["found"] is None, "one letter is no search")
ex = C.dispatch("filing", {"url": AT + "a.htm", "document": AT + "e21.htm"})
check_as_of("filing", ex, "2026-11-03", "an exhibit has the day of its filing")
check(ex["document"].endswith("e21.htm") and "none at all" in ex["results"][0]["text"], "an exhibit by its address")
press = C.dispatch("filing", {"url": f"https://www.sec.gov{P8}k.htm"})
check(press["document"].endswith("e99.htm") and press["filing"]["what"] == "Earnings / Results", "an 8-K that only names its exhibit opens at the press release")
check(C.dispatch("filing", {"document": f"https://www.sec.gov{P8}k.htm"})["document"].endswith("k.htm"), "the form itself when it was picked")
check(C.dispatch("filing", {"url": "https://www.sec.gov/ix?doc=" + AT[19:] + "a.htm"})["document"] == AT + "a.htm" and
      C.dispatch("filing", {"url": AT + ACC + "-index.htm"})["document"] == AT + "a.htm", "the viewer's address and the index page lead to the same report")
for url in ("https://evil.example/Archives/edgar/data/1234/000000123426000007/a.htm", "https://www.sec.gov.evil.example/Archives/edgar/data/1234/000000123426000007/a.htm",
            "file:///Archives/edgar/data/1234/000000123426000007/a.htm", AT + "../../../../files/x.htm", "https://www.sec.gov/files/company_tickers.json"):
    n = len(asked)
    try:
        C.dispatch("filing", {"url": url})
        check(False, f"{url} was read")
    except C.CompositeError as e:
        check(K.kind_of(e) == "input" and len(asked) == n, f"only documents in the SEC's archive: {url}")
try:
    C.dispatch("filing", {"url": AT + "annual.pdf"})
    check(False, "a PDF was read")
except C.CompositeError as e:
    check(K.kind_of(e) == "not_covered" and "PDF" in str(e), "a PDF says that it is one")

check([R.in_words(f) for f in ("10-K/A", "424B5", "4", "XYZ")] == ["Annual report (amended)", "Prospectus", "Insider trade", ""], "forms in plain words, an unknown one without a guess")
check(R._said("ROYAL BANK OF CANADA") == "Royal Bank of Canada" and R._said("SAP SE") == "SAP SE" and R._said("Shell plc") == "Shell plc", "names in capitals as people write them")
done("test_filing_reader")
