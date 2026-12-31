"""Shareholder votes, offline. Support excludes abstentions and includes both against and withheld."""

from _common import check, check_as_of, done, refused
from _fixtures import serve

import composite as C
import xwidgets
from composite.equity import shareholder_votes as V

SEC = "https://www.sec.gov/Archives/edgar/data/1234/000000123426000001/vote.htm"
PAY = {"ticker": "ABC", "meeting": "2026-04-01", "for": 9, "against": 1, "abstain": 40, "support": 90, "filing": SEC}
ELECTIONS = [
    dict(PAY, director="A. Lee", against=0, withheld=0, support=100),
    dict(PAY, director="B. Jones", against=1, withheld=2, support=75),  # 9 / (9 + 1 + 2)
    dict(PAY, ticker="EX-B", meeting="2026-03-02", director="C. Lowe", against=None, withheld=6, support=60),  # 9 / 15
]


def feed(name, rows):
    return {"dataset": "sp500-" + name, "schemaVersion": 1, "counts": {name: len(rows)}, "records": rows}


def fixtures(pay=None, directors=None):
    return serve({r"/say-on-pay\.json$": pay or feed("say-on-pay", [PAY]),
                  r"/director-votes\.json$": directors or feed("director-votes", ELECTIONS)})


def votes(sym):
    return C.dispatch("shareholder_votes", {"symbol": sym})


def fails(sym, kind):
    try:
        votes(sym)
    except C.CompositeError as e:
        check(e.kind == kind, f"{sym}: {e.kind} should be {kind}")
    else:
        raise AssertionError(f"{sym} should have failed")


refused("shareholder_votes", {"symbol": "SAP.DE"}, "not_covered")
refused("shareholder_votes", {"symbol": ""}, "input")
refused("shareholder_votes", {"symbol": "ABC,EX-B"}, "input")
check(C.provider_of(V.BASE + "director-votes.json") == "execscout", "vote files use the provider policy")
widget = xwidgets.widgets()["x_shareholder_votes"]
check(widget["endpoint"] == "/x/shareholder_votes" and widget["data"]["dataKey"] == "results", "widget reads the view")
with fixtures() as asked:
    a = votes("abc")
    check_as_of("shareholder_votes", a, "2026-04-01")
    check(a["status"] == "ok" and not a["notes"] and "CC BY 4.0" in a["sources"][0]["detail"], "credited complete answer")
    rows = a["results"]
    check([(r["vote"], r["support"]) for r in rows] == [("Say on pay", 90), ("B. Jones", 75), ("A. Lee", 100)],
          "pay first, then lowest support, no mixing of tickers")
    check(rows[1]["document_url"] == SEC and rows[1]["abstain"] == 40 and rows[2]["against"] == 0, "source and zero votes preserved")
    b = votes("EX.B")
    check_as_of("shareholder_votes", b, "2026-03-02")
    only, = b["results"]
    check(only["against"] is None and only["withheld"] == 6 and only["support"] == 60, "withheld only, missing against stays blank")
    check(b["status"] == "ok" and "pay vote" in " ".join(b["notes"]), "no pay vote in a valid snapshot")
    fails("ABSENT", "not_covered")
    check(asked.urls == [V.BASE + "say-on-pay.json", V.BASE + "director-votes.json"], "one request per file, no ticker sent")

for broken in ("html_body", "http404", dict(feed("director-votes", ELECTIONS), schemaVersion=2),
               dict(feed("director-votes", ELECTIONS), counts={"director-votes": 4}),
               feed("director-votes", [dict(ELECTIONS[1], support=90)]),
               feed("director-votes", [dict(ELECTIONS[0], withheld=False)]),
               feed("director-votes", [dict(ELECTIONS[1], filing="https://www.sec.gov/Archives/edgar/data/1/000000123426000001/..")]),
               feed("director-votes", [dict(ELECTIONS[1], filing="https://www.sec.gov.example/filing.htm")]),
               feed("director-votes", [dict(ELECTIONS[1], withheld=-1)])):
    C.reset_runtime_caches()
    with fixtures(directors=broken):
        partial = votes("ABC")
        check(partial["status"] == "partial" and len(partial["results"]) == 1, "keep the pay result when elections fail")
        check("Director elections" in " ".join(partial["notes"]), "name the missing file")
        fails("EX-B", "upstream")  # cannot infer absence from a broken source

C.reset_runtime_caches()
with fixtures(pay="http404", directors="http404"):
    fails("ABC", "upstream")

C.reset_runtime_caches()
with fixtures(pay="html_body"):
    partial = votes("ABC")
    check(partial["status"] == "partial" and len(partial["results"]) == 2, "keep elections if pay is unavailable")

done("test_shareholder_votes")
