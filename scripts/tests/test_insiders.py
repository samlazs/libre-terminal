"""Insiders of one company (composite/equity/insiders.py) and the summary of its owners (composite/equity/ownership.py), offline. Today is 2026-12-22; three months = since
2026-09-22. A 2-for-1 split on 2026-06-01. Every figure is worked by hand, in shares of after the split:

  CEO    2026-12-10  sells 1,000 at 50 + 500 at 52: 1,500 sh, 76,000 USD, by choice, 8,500 held after: 1,500 / 10,000 = 15% of the holding
         2026-12-01  sells 2,000 at 49 with the 10b5-1 box: 98,000 planned
         2026-11-20  exercise of 3,000 at 10, 1,200 withheld for taxes at 48, a gift of 100: routine, no value traded
         2026-05-01  sells 100 at 90 before the split: 200 sh at 45 = 9,000 by choice
  CFO    2026-11-15  sells 400 at 47 "to cover tax withholding obligations": 18,800 for taxes
         2026-11-16  buys 1,000 at 46 = 46,000; a 4/A of 2026-11-20 says 1,100 at 46 = 50,600: that one counts
  FUND   10% holder, 2026-10-05 buys 10,000 at 40 = 400,000; its manager PAT, a director, reports the same trade: counted once
  DIR    2026-10-20  sells 100 at 4,500 (a total written as a price; the market is at 45): no value
         a Form 3 with 700 shares held, no trade by NEW
  Three months: bought 50,600 + 400,000 = 450,600; sold 76,000; net 374,600; planned 98,000; taxes 18,800. Twelve: sold 85,000, net 365,600.
"""

import datetime as dt
import json

from _common import check, check_as_of, covered, done, refused

import composite as C
import valuation
from _fixtures import no_retry_delays, serve
from composite.equity import holdings_13f, insiders, ownership, sec_events

CIK = "0000000077"
TODAY = dt.date(2026, 12, 22)


def near(a, b, tol=1e-6):
    return a is not None and b is not None and abs(a - b) <= tol


def line(code, shares, price, day, post, note="", own="D", nature="", security="Common Stock"):
    out = "D" if code in "SFGD" else "A"
    return (f"<nonDerivativeTransaction><securityTitle><value>{security}</value></securityTitle><transactionDate><value>{day}</value></transactionDate>"
            f"<transactionCoding><transactionCode>{code}</transactionCode>{f'<footnoteId id={chr(34)}{note}{chr(34)}/>' if note else ''}</transactionCoding><transactionAmounts>"
            f"<transactionShares><value>{shares}</value></transactionShares><transactionPricePerShare><value>{price}</value></transactionPricePerShare>"
            f"<transactionAcquiredDisposedCode><value>{out}</value></transactionAcquiredDisposedCode></transactionAmounts><postTransactionAmounts><sharesOwnedFollowingTransaction><value>{post}</value>"
            f"</sharesOwnedFollowingTransaction></postTransactionAmounts><ownershipNature><directOrIndirectOwnership><value>{own}</value></directOrIndirectOwnership>"
            f"<natureOfOwnership><value>{nature}</value></natureOfOwnership></ownershipNature></nonDerivativeTransaction>")


def holding(post):
    return (f"<nonDerivativeHolding><securityTitle><value>Common Stock</value></securityTitle><postTransactionAmounts><sharesOwnedFollowingTransaction><value>{post}</value>"
            "</sharesOwnedFollowingTransaction></postTransactionAmounts><ownershipNature><directOrIndirectOwnership><value>D</value></directOrIndirectOwnership></ownershipNature></nonDerivativeHolding>")


ROLES = {1: ("CHIEF ANN", "<isOfficer>1</isOfficer><officerTitle>CEO</officerTitle>"), 2: ("FINANCE BOB", "<isOfficer>1</isOfficer><officerTitle>CFO</officerTitle>"),
         3: ("FUND LP", "<isTenPercentOwner>1</isTenPercentOwner>"), 4: ("PARTNER PAT", "<isDirector>1</isDirector>"), 5: ("DIRECTOR DAN", "<isDirector>1</isDirector>"),
         6: ("NEW NED", "<isDirector>1</isDirector>")}
NOTES = {"T": "Shares sold to cover tax withholding obligations upon the vesting of restricted stock units.", "N": "This sale was not made pursuant to a Rule 10b5-1 trading plan.",
         "P": "Sold under a Rule 10b5-1 trading plan adopted on March 1, 2026.", "W": "The price is a weighted average of several transactions.",
         "U": "Purchased at a price to the public of $126.00 per share in an underwritten offering that closed on December 18, 2026.",
         "X": "All shares, except those withheld for taxes, were sold pursuant to a Rule 10b5-1 trading plan.",
         "R": "Pursuant to Company policy, market transactions by officers and directors are permitted only in a window after quarterly earnings, except pursuant to approved 10b5-1 trading plans.",
         "O": "Reflects multiple open-market purchases. Includes 25,000 shares purchased in the Issuer's initial public offering.", "C": "Purchased pursuant to a subscription agreement with the Issuer dated December 17, 2026."}


def form(owner, *lines, kind="4", plan=False, issuer=CIK):
    name, rel = ROLES[owner]
    return (f"<?xml version=\"1.0\"?><ownershipDocument><documentType>{kind}</documentType><issuer><issuerCik>{issuer}</issuerCik></issuer><aff10b5One>{int(plan)}</aff10b5One>"
            f"<reportingOwner><reportingOwnerId><rptOwnerCik>{owner:010d}</rptOwnerCik><rptOwnerName>{name}</rptOwnerName></reportingOwnerId><reportingOwnerRelationship>{rel}</reportingOwnerRelationship>"
            f"</reportingOwner><nonDerivativeTable>{''.join(lines)}</nonDerivativeTable><footnotes>{''.join(f'<footnote id={chr(34)}{k}{chr(34)}>{v}</footnote>' for k, v in NOTES.items())}</footnotes></ownershipDocument>")


BUY = ("P", 10000, 40, "2026-10-05", 60000)
FILINGS = [        # (accession, form, filed, document)
    ("0000000001-26-000009", "4", "2026-12-11", form(1, line("S", 1000, 50, "2026-12-10", 9000, "N"), line("S", 500, 52, "2026-12-10", 8500, "N"))),
    ("0000000001-26-000008", "4", "2026-12-02", form(1, line("S", 2000, 49, "2026-12-01", 10000), plan=True)),
    ("0000000001-26-000007", "4", "2026-11-23", form(1, line("M", 3000, 10, "2026-11-20", 13300), line("F", 1200, 48, "2026-11-20", 12100), line("G", 100, 0, "2026-11-20", 12000))),
    ("0000000002-26-000003", "4/A", "2026-11-20", form(2, line("P", 1100, 46, "2026-11-16", 2700), kind="4/A")),
    ("0000000002-26-000002", "4", "2026-11-18", form(2, line("S", 400, 47, "2026-11-15", 1600, "T"), line("P", 1000, 46, "2026-11-16", 2600))),
    ("0000000005-26-000001", "4", "2026-10-21", form(5, line("S", 100, 4500, "2026-10-20", 900))),
    ("0000000004-26-000001", "4", "2026-10-07", form(4, line(*BUY, own="I", nature="By Fund LP"))),
    ("0000000003-26-000001", "4", "2026-10-06", form(3, line(*BUY, own="I", nature="By Fund LP"))),
    ("0000000006-26-000001", "3", "2026-08-01", form(6, holding(700), kind="3")),
    ("0000000001-26-000001", "4", "2026-05-04", form(1, line("S", 100, 90, "2026-05-01", 5000))),
    ("0000000001-26-000005", "4", "2026-04-01", form(1, line("S", 9999, 90, "2026-03-31", 1), issuer="0000000555")),        # the CEO's trade in another company, listed here
    ("0000000001-25-000001", "4", "2025-11-04", "<never asked for>"),
]
BY_ACC = {f[0].replace("-", ""): f[3] for f in FILINGS}
SUBMISSIONS = {"filings": {"recent": {"accessionNumber": [f[0] for f in FILINGS], "form": [f[1] for f in FILINGS], "filingDate": [f[2] for f in FILINGS],
                                      "primaryDocument": ["xslF345X06/form4.xml" for _ in FILINGS]}}}
ROUTES = {r"company_tickers\.json": {"0": {"cik_str": 77, "ticker": "TST", "title": "Test"}, "1": {"cik_str": 78, "ticker": "NIL", "title": "Nil"}},
          r"CIK0000000077\.json": SUBMISSIONS, r"CIK0000000078\.json": {"filings": {"recent": {"accessionNumber": [], "form": [], "filingDate": [], "primaryDocument": []}}},
          r"/edgar/data/77/\d{18}/form4\.xml$": lambda url: BY_ACC[url.split("/")[-2]]}


class Clock(dt.datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(TODAY.year, TODAY.month, TODAY.day, 12, tzinfo=tz)


def clear():
    C._cache.clear()
    C._neg.clear()
    C._backoff.clear()
    for pat in ("sec_form4_*_00000000*.json", "sec_13dg*_00000000*.json", "sec_submissions_00000000*.json", "sec_company_tickers.json"):
        for f in C.CACHE_DIR.glob(pat):
            f.unlink()


def ask(view, routes=None, **params):
    with no_retry_delays(), serve(routes or ROUTES) as rec:
        return C.dispatch(view, params), rec


def fails(view, params, kind, text):
    try:
        ask(view, **params)
    except C.CompositeError as e:
        check(C.kind_of(e) == kind and text in str(e), f"{view} {params}: {kind}, {text!r} (got {C.kind_of(e)}: {e})")
        return
    check(False, f"{view} {params}: answered instead of {kind}")


def test_trades():
    out, rec = ask("insider_trades", symbol="TST")
    check_as_of("insider_trades", out, "2026-12-11", "the newest filing")
    check(not any("000000000125000001" in u for u in rec.urls), "older than twelve months: not read")
    rows = {(r["insider"], r["trade_date"], r["kind"]): r for r in out["results"]}
    check([r["trade_date"] for r in out["results"]] == sorted((r["trade_date"] for r in out["results"]), reverse=True) and len(rows) == 7, f"newest first, each trade once ({list(rows)})")
    a = rows["CHIEF ANN", "2026-12-10", "Sale"]
    check(a["shares"] == -1500 and near(a["value_usd"], -76_000) and near(a["price"], 76_000 / 1500) and near(a["pct_holding"], -0.15) and a["held_after"] == 8500, f"two lots, one sale of 15% of the holding ({a})")
    check(near(rows["CHIEF ANN", "2026-12-01", "Sale (10b5-1 plan)"]["value_usd"], -98_000), "the box of the form: planned")
    b = rows["CHIEF ANN", "2026-05-01", "Sale"]
    check(b["shares"] == -200 and near(b["price"], 45) and near(b["value_usd"], -9000) and b["held_after"] == 10000, f"before the split: restated ({b})")
    check(near(rows["FINANCE BOB", "2026-11-15", "Sale to pay taxes"]["value_usd"], -18_800), "the footnote says why")
    p = rows["FINANCE BOB", "2026-11-16", "Purchase"]
    check(p["shares"] == 1100 and near(p["value_usd"], 50_600), f"the amendment replaces the line ({p})")
    d = rows["DIRECTOR DAN", "2026-10-20", "Sale"]
    check(d["value_usd"] is None and any("Dan Director on 2026-10-20" in n for n in out["notes"]), f"a price 100 times the market's: no value, with a note ({out['notes']})")
    check(sum(r["trade_date"] == "2026-10-05" for r in out["results"]) == 1 and any("counted once" in n for n in out["notes"]), "one trade reported by the fund and by its manager")
    through = {"By Trust": "By Trust", "Please see footnotes": "Indirect", "See Footnote (1)": "Indirect", "By LLC (see footnote 2)": "By LLC", "Footnote 3": "Indirect", "": "Indirect",
               "By Seeley Family Trust": "By Seeley Family Trust"}
    check({k: insiders._through(k) for k in through} == through, f"held through whom, without a pointer to a footnote ({[insiders._through(k) for k in through]})")
    kinds = lambda show, **more: sorted(r["kind"] for r in ask("insider_trades", symbol="TST", show=show, **more)[0]["results"])  # noqa: E731
    check(kinds("choice") == ["Purchase", "Purchase", "Sale", "Sale", "Sale"] and kinds("planned") == ["Sale (10b5-1 plan)"], f"by choice, planned ({kinds('choice')})")
    check(kinds("routine") == ["Exercise or vesting", "Gift", "Withheld for taxes"], f"routine ({kinds('routine')})")
    check(kinds("trades", insider="4") == ["Purchase"] and kinds("trades", insider="3") == ["Purchase"], "either reporter of the shared trade finds it")
    out, _ = ask("insider_trades", symbol="TST", insider="6")
    check(out["results"] == [] and any("Ned New reported nothing" in n for n in out["notes"]), "a person without a trade: said so")
    rows, load = [dict(r, kind="Gift") for r in insiders.load("TST")["rows"] if r["owner_cik"] == "0000000005"], insiders.load
    insiders.load = lambda sym: dict(load(sym), rows=rows)
    try:
        out, _ = ask("insider_trades", symbol="TST", insider="5")
    finally:
        insiders.load = load
    check([r["kind"] for r in out["results"]] == ["Gift"] and "no purchase or sale" in out["notes"][0], f"a person with gifts and grants only: those, not an empty table ({out['notes']})")
    check(len(ask("insider_trades", symbol="TST", insider="123456")[0]["results"]) == 7, "a person of another company: everyone")
    fails("insider_trades", {"symbol": "TST", "show": "x"}, "input", "Choose what to show")
    fails("insider_trades", {"symbol": "TST", "insider": "x"}, "input", "Choose an insider")
    fails("insider_trades", {"symbol": "ZZZZ"}, "not_covered", "not in SEC EDGAR")


def doc(owner, *lines, acc="a1", filed="2026-08-18", plan=False, table=""):
    text = form(owner, *lines, plan=plan).replace("</nonDerivativeTable>", "</nonDerivativeTable><derivativeTable>" + table + "</derivativeTable>")
    return dict(insiders.parse(text), acc=acc, filed=filed, cik=CIK)


def class_b(post, own="D", nature="", title="Class B Common Stock", under=None):
    return (f"<derivativeHolding><securityTitle><value>{title}</value></securityTitle><underlyingSecurity><underlyingSecurityTitle><value>Class A Common Stock</value></underlyingSecurityTitle>"
            f"<underlyingSecurityShares><value>{under or post}</value></underlyingSecurityShares></underlyingSecurity><postTransactionAmounts><sharesOwnedFollowingTransaction><value>{post}</value>"
            f"</sharesOwnedFollowingTransaction></postTransactionAmounts><ownershipNature><directOrIndirectOwnership><value>{own}</value></directOrIndirectOwnership>"
            f"<natureOfOwnership><value>{nature}</value></natureOfOwnership></ownershipNature></derivativeHolding>")


def trust(code, shares, post, note=""):
    return line(code, shares, 10, "2026-08-14", post, note, own="I", nature="Footnotes")


def test_accounts():
    """What a person holds: every account, also those that carry the same words, and the class that converts into the listed one."""
    held = lambda *docs: insiders.holdings_of(list(docs))["0000000003"]  # noqa: E731
    fund = doc(3, trust("S", 100, 900), trust("S", 50, 850), trust("S", 100, 4900), trust("S", 50, 4850), holding(700).replace("<value>D<", "<value>I<").replace("</directOrIndirectOwnership>", "</directOrIndirectOwnership><natureOfOwnership><value>Footnotes</value></natureOfOwnership>"))
    check(held(fund)["indirect"] == 850 + 4850 + 700, f"three accounts under the same words are three ({held(fund)})")
    rows = insiders.trades_of([fund])[0]
    check(len(rows) == 1 and rows[0]["shares"] == -300 and near(rows[0]["pct_holding"], -300 / 6700) and rows[0]["held_after"] == 5700, f"300 of all 6,700 shares ({rows})")
    newest = doc(3, trust("S", 50, 850), trust("S", 100, 900))
    closing = doc(3, trust("S", 100, 850), trust("S", 50, 850))
    check(held(newest)["indirect"] == 850 and held(closing)["indirect"] == 850, "newest line first, or the closing balance on each line: one account")
    twin = [doc(3, trust("S", 100, 900), trust("S", 100, 900)), doc(3, trust("S", 100, 900), trust("S", 10, 890 - 2)), doc(3, trust("S", 100, 900), holding(900).replace("<value>D<", "<value>I<").replace("</directOrIndirectOwnership>", "</directOrIndirectOwnership><natureOfOwnership><value>Footnotes</value></natureOfOwnership>"))]
    check(all(insiders.holdings_of([d]) == {} and insiders.trades_of([d])[0][0]["pct_holding"] is None for d in twin), "one account or two alike: nothing is stated")
    berkshire = doc(3, line("C", 9_225_000, 0, "2026-11-16", 9_226_162, security="Class B Common Stock"), table=class_b(182_140, title="Class A Common Stock").replace("<underlyingSecurityShares><value>182140</value></underlyingSecurityShares>", "")
                    .replace("derivativeHolding", "derivativeTransaction").replace("<underlyingSecurity>", "<transactionDate><value>2026-11-16</value></transactionDate><transactionCoding><transactionCode>C</transactionCode></transactionCoding>"
                                                                                  "<transactionAmounts><transactionShares><value>6150</value></transactionShares></transactionAmounts><underlyingSecurity>").replace("<underlyingSecurityTitle><value>Class A", "<underlyingSecurityTitle><value>Class B"))
    check(held(berkshire)["direct"] == 9_226_162 + 182_140 * 1500, f"Class A at 1,500 shares of Class B each, from the lines converted that day ({held(berkshire)})")
    converted = lambda moved, under, post, *lines: doc(3, *lines, table=class_b(post, under=under).replace("derivativeHolding", "derivativeTransaction").replace(  # noqa: E731
        "<underlyingSecurity>", "<transactionDate><value>2026-11-30</value></transactionDate><transactionCoding><transactionCode>C</transactionCode></transactionCoding>"
        f"<transactionAmounts><transactionShares><value>{moved}</value></transactionShares></transactionAmounts><underlyingSecurity>"))
    brin = converted(58_220, 357_863_158, 357_863_158)
    check(held(brin)["direct"] == 357_863_158, f"the shares left written where those converted belong: one for one, not 6,147 ({held(brin)})")
    into = converted(58_220, 357_863_158, 300_000, line("C", 58_220, 0, "2026-11-30", 58_220, security="Class A Common Stock"))
    check(held(into)["direct"] == 358_220 and insiders.holdings_of([converted(58_220, 1_000_000, 300_000)]) == {}, "the lines converted that day come first; a ratio that is no whole number is not believed")
    said = lambda text: (m := insiders._RATIO.search(text)) and m[1]  # noqa: E731
    check(said("Each share of Class A Common Stock is convertible at any time at the option of the holder into 1,500 shares of Class B Common Stock.") == "1,500" and said("is convertible into one share of the Issuer's Class A Common Stock") == "one", "or from the footnote")
    lost = doc(3, table=class_b(5000).replace("<underlyingSecurityShares><value>5000</value></underlyingSecurityShares>", ""))
    check(insiders.holdings_of([lost]) == {}, "no ratio anywhere: nothing is stated")
    founder = doc(3, line("S", 100, 10, "2026-08-14", 900, security="Class A Common Stock"), table=class_b(50_000) + class_b(20_000, "I", "By Trust") + class_b(20_000, "I", "By Trust")
                  + class_b(9_999, title="Restricted Stock Units") + class_b(9_999, title="Stock Option (right to buy)") + class_b(9_999, title="LLC Units"))
    check(held(founder) == {"direct": 50_900, "indirect": 40_000, "as_of": "2026-08-18"}, f"Class B counts, units and options do not ({held(founder)})")
    check(near(insiders.trades_of([founder])[0][0]["pct_holding"], -100 / 91_000), "a founder's sale against all that person holds")
    later = doc(3, line("S", 100, 10, "2026-09-14", 800, security="Class A Common Stock"), acc="a2", filed="2026-09-15")
    check(held(founder, later)["direct"] == 50_800, "a later filing without the Class B lines does not forget them")


def test_reasons():
    kind = lambda note, code="S", box=True: [r["kind"] for r in insiders.trades_of([doc(3, line(code, 10, 10, "2026-08-14", 100, note), plan=box)])[0]]  # noqa: E731
    check(kind("P") == ["Sale (10b5-1 plan)"] and kind("W") == ["Sale (10b5-1 plan)"], "the box is ticked and the footnote only explains the price: planned")
    check(kind("N") == ["Sale"] and kind("T") == ["Sale to pay taxes"] and kind("W", box=False) == ["Sale"], "a footnote with another reason has the last word")
    check(kind("C", "P") == ["Purchase from the company"] and kind("W", "P", False) == ["Purchase"], "a subscription is not a purchase in the market")
    check(kind("U", "P", False) == ["Purchase from the company"] and kind("O", "P", False) == ["Purchase"], "an underwritten offering; not a purchase in the open market whose note recalls one")
    check(kind("R", "P", False) == ["Purchase"] and kind("R", "P") == ["Purchase (10b5-1 plan)"], "a footnote on the company's trading policy says nothing of this trade: the box decides")
    check(kind("X", box=False) == ["Sale (10b5-1 plan)"], "'except' for other shares: this trade was planned")
    told = insiders._from_company
    check(not told("Shares purchased by the Company's CEO in open market transactions") and not told("Purchased from the Company's former CFO in a private deal") and told("The shares were issued and sold by the Issuer"), "who sold them counts")
    for text in ("Purchased with a warrant (the 'Second Closing PIPE Warrant')", "Acquired in a registered offering of the Issuer", "Shares purchased in the IPO", "Issued in a private offering",
                 "Purchased in an underwritten offering and not in the open market", "Bought under the Issuer's at-the-market offering program"):
        check(told(text), f"bought from the company: {text}")
    check(not told("Purchased in brokers' transactions following the public offering") and not told("Shares purchased on the Nasdaq Global Market following completion of the Issuer's public offering")
          and told("Issued in a registered offering; no shares were bought in open market transactions"), "where they were bought counts, not what is recalled")
    check(not told("Broker transactions in the weeks following the Issuer's follow-on offering") and not told("Bought at the market price by a pipe maker's director"), "bought in the market")
    both = insiders.trades_of([doc(3, line("S", 10, 10, "2026-08-14", 100, "P"), line("S", 5, 11, "2026-08-14", 95, "W"), plan=True)])[0]
    check([r["kind"] for r in both] == ["Sale (10b5-1 plan)"], f"also beside lots that name the plan ({both})")


def test_people():
    d = insiders.load("TST")
    q, y = insiders.totals(d, 91), insiders.totals(d, 365)
    check(near(q["bought"], 450_600) and near(q["sold"], 76_000) and near(q["net"], 374_600) and near(q["planned"], 98_000) and near(q["taxes"], 18_800), f"three months ({q})")
    check(near(y["sold"], 85_000) and near(y["net"], 365_600) and near(y["holders_net"], 400_000), f"twelve months ({y})")
    short, _ = ask("insider_people", symbol="TST")
    out, _ = ask("insider_people", symbol="TST", show="all")
    check([r["insider"] for r in short["results"]] == [r["insider"] for r in out["results"]][:-1] and any("1 more filed without buying or selling: under All filers" in n for n in short["notes"]), f"those who traded, and how many did not ({short.get('notes')})")
    refused("insider_people", {"symbol": "TST", "show": "nobody"}, "input")
    rows = {r["insider"]: r for r in out["results"]}
    a = rows["CHIEF ANN"]
    check(rows["DIRECTOR DAN"]["_text"] == {"insider": "Dan Director"} and rows["FUND LP"]["_text"] == {"insider": "Fund LP"}, f"given name first, the filed name kept ({rows['DIRECTOR DAN']})")
    check(near(a["net_3m"], -76_000) and near(a["net_12m"], -85_000) and near(a["planned_12m"], -98_000), f"planned sales stay apart ({a})")
    check(a["held"] == 8500 and near(a["holding_chg"], -3700 / 12200), f"sold 3,700 in twelve months, 8,500 left ({a})")
    check(rows["FINANCE BOB"]["held"] == 2700 and near(rows["FINANCE BOB"]["net_12m"], 50_600), f"CFO ({rows['FINANCE BOB']})")
    n = rows["NEW NED"]
    check((n["held"], n["net_12m"], n["last_kind"]) == (700, None, "No share transaction"), f"a Form 3: a holding, no trade ({n})")
    check(near(rows["FUND LP"]["net_3m"], 400_000) and near(rows["PARTNER PAT"]["net_3m"], 400_000), "both reporters of the shared trade show it")
    check(sorted("same trades as" in (rows[n]["role"] or "") for n in ("FUND LP", "PARTNER PAT")) == [False, True], "and one row names the other")
    check(list(rows)[-1] == "NEW NED" and list(rows)[0] == "CHIEF ANN", f"latest traders first ({list(rows)})")
    names, _ = ask("insider_names", symbol="TST")
    check(names["results"][0] == {"label": "Everyone", "value": ""} and {"label": "Ann Chief (CEO)", "value": "0000000001"} in names["results"], f"the picker ({names['results']})")


def test_dates():
    """Each view is dated by the newest filing it read: with the two newest left out of the list, by the third."""
    recent = SUBMISSIONS["filings"]["recent"]
    older = {**ROUTES, r"CIK0000000077\.json": {"filings": {"recent": {k: v[2:] for k, v in recent.items()}}}}
    now = {v: ask(v, symbol="TST")[0] for v in ("insider_people", "insider_flow", "insider_names")}
    clear()
    was = {v: ask(v, older, symbol="TST")[0] for v in ("insider_people", "insider_flow", "insider_names", "insider_trades")}
    clear()
    check_as_of("insider_people", now["insider_people"], "2026-12-11", "the newest filing")
    check_as_of("insider_people", was["insider_people"], "2026-11-23", "the third")
    check_as_of("insider_flow", now["insider_flow"], "2026-12-11", "the newest filing, not the last month")
    check_as_of("insider_flow", was["insider_flow"], "2026-11-23", "the third")
    check_as_of("insider_names", now["insider_names"], "2026-12-11", "the newest filing")
    check_as_of("insider_names", was["insider_names"], "2026-11-23", "the third")
    check_as_of("insider_trades", was["insider_trades"], "2026-11-23", "the third")


def test_quiet():
    """Nobody bought or sold: whoever filed is shown, and it is said."""
    load, insiders.load = insiders.load, lambda sym: {**load(sym), "rows": [r for r in load(sym)["rows"] if not insiders.is_trade(r)]}
    try:
        out, _ = ask("insider_people", symbol="TST")
    finally:
        insiders.load = load
    check(len(out["results"]) >= 5 and "Nobody bought or sold since 2025-12-22" in out["notes"][0], f"everyone, and why ({out['notes'][:1]})")


def test_notices():
    """Form 144 beside the Form 4 that should follow. ANN's notice of 10 December: sold that day. Of 21 December: nothing yet. BOB, who only sold for taxes on 15 November, gave notice on the 14th: a sale, reported.
    PAT gave notice in January and never sold. A trust that files no Form 4 is not judged."""
    note = lambda filed, who, n, sale=None, price=50.0: {"filing_date": filed, "sale_date": sale or filed, "seller": who, "relationship": "Officer", "shares": n, "value_usd": n * price, "price": price, "pct_out": 0.01, "sold_3m": 0,  # noqa: E731
                                                         "plan_date": None, "acquired_by": "Restricted Stock", "broker": "B", "security": "Common", "form": "144", "document_url": f"https://www.sec.gov/{filed}"}
    got = {"results": [note("2026-12-21", "ANN CHIEF", 700), note("2026-12-10", "Ann Chief", 1500), note("2026-11-14", "BOB FINANCE", 400), note("2026-11-02", "SMITH FAMILY TRUST", 5), note("2026-01-05", "Pat Partner", 9)],
           "sources": [C.src("SEC EDGAR", "Form 144", "https://www.sec.gov/")], "currency": "USD", "as_of": "2026-12-21", "convention": "Proposed sales.", "notes": ["One could not be read."]}
    real, sec_events.form_144 = sec_events.form_144, lambda symbol, **_: got
    try:
        out, _ = ask("insider_trades", symbol="TST", show="notices")
        one, _ = ask("insider_trades", symbol="TST", show="notices", insider="0000000001")
        load, insiders.load = insiders.load, lambda sym: {**load(sym), "unread": 2}
        try:
            C._cache.clear()
            blind, _ = ask("insider_trades", symbol="TST", show="notices")
        finally:
            insiders.load = load
        got = {**got, "results": [dict(note("2026-05-01", "Ann Chief", 100, price=90.0), sold_3m=20)]}
        C._cache.clear()
        old = ask("insider_trades", symbol="TST", show="notices")[0]["results"][0]
        got = {"results": [], "sources": got["sources"], "currency": "USD", "as_of_na": "No Form 144 notice about TST since 2025-12-22."}
        C._cache.clear()
        none, _ = ask("insider_trades", symbol="TST", show="notices")
    finally:
        sec_events.form_144 = real
    rows = out["results"]
    check([r["followed"] for r in rows] == ["None yet", "Sale reported", "Sale reported", None, "No sale reported"], f"the Form 4 that followed ({[r['followed'] for r in rows]})")
    a, trust = rows[0], rows[3]
    check((a["trade_date"], a["shares"], a["value_usd"], a["price"], a["kind"], a["owner_cik"], a["_text"]["insider"]) == ("2026-12-21", -700, -35_000, 50.0, "Planned sale", "0000000001", "Ann Chief"), f"in the columns of the card ({a})")
    check(trust["owner_cik"] is None and trust["_fmt"] == {"insider": {"renderFn": None}} and trust["_text"]["insider"] == "Smith Family Trust", f"no click without a number ({trust})")
    check(out["notes"][0] == "1 notice of the last 10 days has no sale on a Form 4 yet: Ann Chief (2026-12-21)." and "One could not be read." in out["notes"] and out["as_of"] == "2026-12-21", f"what is still to come is named ({out['notes']})")
    check([r["filing_date"] for r in one["results"]] == ["2026-12-21", "2026-12-10"] and one["notes"][0] == "Only notices signed as Ann Chief are shown: one signed by or for a trust is listed under Everyone.", f"one person's notices, and where a trust's are ({one['notes']})")
    check({r["followed"] for r in blind["results"]} == {"Sale reported", None}, "with filings unread, a missing sale is not claimed")
    check((old["shares"], old["price"], old["value_usd"], old["sold_3m"], old["followed"]) == (-200, 45.0, -9000, 40, "Sale reported"), f"a notice from before the 2-for-1 split, in shares of today as its sale is ({old})")
    check(none["results"] == [] and "No Form 144 notice" in none["as_of_na"], "none: a reason")


def test_followed():
    """How much of a notice was sold: each sale counts once, for the notice it came under."""
    sale = lambda day, n, price=50.0, cik="1", also=(): {"trade_date": day, "filing_date": day, "kind": "Sale", "shares": -n, "price": price, "owner_cik": cik, "also": list(also)}  # noqa: E731
    note = lambda filed, n, sale=None, price=50.0, cik="1": (cik, {"filing_date": filed, "sale_date": sale or filed, "shares": n, "price": price})  # noqa: E731

    def said(notes, *sales, filed="2026-12-20", **more):
        return insiders._followed({"today": "2026-12-22", "unread": 0, "back": "2025-12-22", "rows": list(sales), "owners": {"1": {"filed": filed}, "2": {"filed": filed}}, **more}, notes)
    check(said([note("2026-09-10", 1000), note("2026-09-01", 500_000)], sale("2026-09-10", 1000)) == ["Sale reported", "No sale reported"], "a sale under a later notice does not settle an earlier, larger one")
    check(said([note("2026-09-02", 5_000_000)], sale("2026-09-03", 3_000_000), sale("2026-10-01", 651_740)) == ["Part sold: 3,651,740"], "fewer shares than announced: how many")
    check(said([note("2026-09-10", 100), note("2026-09-01", 1000)], sale("2026-09-10", 1100)) == ["Sale reported", "Sale reported"], "what exceeds the later notice counts for the earlier one")
    check(said([note("2026-09-11", 20), note("2026-09-10", 10)], sale("2026-09-10", 10), sale("2026-09-11", 20)) == ["Sale reported"] * 2, "notices on two days running")
    check(said([note("2026-09-15", 5000), note("2026-09-11", 1000)], sale("2026-09-14", 1000)) == ["No sale reported", "Sale reported"], "the day before a notice belongs to the older one while that is open")
    check(said([note("2026-09-15", 1000)], sale("2026-09-14", 1000)) == ["Sale reported"], "and to the new one when nothing else claims it")
    check(said([note("2026-09-11", 2000)], sale("2026-09-11", 1000), sale("2026-09-11", 1000, price=None)) == ["Sale reported"], "two equal sales of one day, one without a price")
    two = [note("2026-09-15", 1000), note("2026-09-11", 1000)]
    check(said(two, sale("2026-09-14", 1000), sale("2026-09-11", 1000)) == ["Sale reported"] * 2, "the older notice takes its own sale first, the later one stays for the next")
    three = [note("2026-09-15", 5000), note("2026-09-11", 1000), note("2026-08-31", 10_000)]
    check(said(three, sale("2026-09-14", 1000), sale("2026-09-11", 1000)) == ["No sale reported", "Sale reported", "Part sold: 1,000"], "any older notice still open comes before one of the next day")
    check(said([note("2026-07-20", 1000)], sale("2026-08-05", 100), back="2026-08-01") == ["Sale reported"], "filings not read back to the notice: no amount")
    check(said([note("2026-09-10", 60), note("2026-09-10", 40)], sale("2026-09-10", 50)) == ["Part sold: 50"] * 2, "two lines of one day are one intention")
    check(said([note("2026-11-12", 10, "2026-11-11")], sale("2026-11-11", 10)) == ["Sale reported"] and said([note("2026-09-01", 10)], sale("2026-12-10", 10)) == ["No sale reported"], "notice a day late; a sale after 90 days")
    check(said([note("2026-06-22", 10)], filed="2026-05-14") == ["No Form 4 since"], "who files no more may have sold: not 'no sale'")
    check(said([note("2026-12-21", 10)], filed="2026-05-14") == ["None yet"] and said([note("2026-12-01", 10)]) == ["No sale reported"], "yet: while a Form 4 can still be on its way")
    check(said([note("2026-06-22", 10, price=500.0)], sale("2026-06-22", 5)) == ["Sale reported"], "a split between the two counts: no comparison")
    check(said([note("2026-06-22", 10)], sale("2026-06-22", 5), unread=3) == ["Sale reported"] and said([note("2026-06-22", 10)], unread=3) == [None] == said([note("2026-06-22", 10)], back="2026-08-01"), "filings unread: no amount, no missing sale")
    check(said([note("2026-06-22", 10, cik=None), note("2026-06-22", 10, cik="2")], sale("2026-06-22", 10, also=["2"])) == [None, "Sale reported"], "a seller nobody knows; a sale another person reports too")


def test_flow():
    out, _ = ask("insider_flow", symbol="TST")
    m = {r["month"]: r for r in out["results"]}
    check(near(m["2026-12"]["sold"], 76_000) and near(m["2026-12"]["planned"], 98_000) and near(m["2026-11"]["bought"], 50_600) and near(m["2026-05"]["sold"], 9000), f"by month ({m['2026-12']})")
    check(len(m) == 13 and out["data"][1]["y"][-1] == -76 and out["data"][0]["y"][-3] == 400, f"thousands of USD, sales downward ({out['data'][1]['y']})")
    refused("insider_trades", {"symbol": "SAP.DE"}, "not_covered")
    refused("insider_flow", {"symbol": "SAP.DE"}, "not_covered")
    refused("insider_names", {"symbol": "SAP.DE"}, "not_covered")
    out, _ = ask("insider_trades", symbol="NIL")
    check(out["results"] == [] and "No insider filing" in out["as_of_na"], "no filing: a reason")
    fails("insider_flow", {"symbol": "NIL"}, "not_covered", "No insider filing")
    refused("insider_people", {"symbol": "SAP.DE"}, "not_covered")


def test_partial():
    clear()
    ask("insider_trades", symbol="TST")                      # the others are read before: an error pauses the whole source for a while
    saved = next(C.CACHE_DIR.glob(f"sec_form4_*_{CIK}.json"))
    saved.write_text(json.dumps({k: v for k, v in json.loads(saved.read_text(encoding="utf-8")).items() if k != "0000000002-26-000003"}), encoding="utf-8")
    C._cache.clear()
    routes = dict(ROUTES)
    routes = {r"/77/000000000226000003/form4\.xml$": "http5xx", **routes}
    out, _ = ask("insider_trades", routes, symbol="TST")
    p = next(r for r in out["results"] if r["insider"] == "FINANCE BOB" and r["kind"] == "Purchase")
    check(out["status"] == "partial" and p["shares"] == 1000, "a filing that fails: partial, the rest stands")


def test_unread():
    """Filings that could not be read are no sign that nobody filed."""
    clear()
    try:
        ask("insider_people", {**ROUTES, r"/edgar/data/77/\d{18}/form4\.xml$": "http5xx"}, symbol="TST")
        check(False, "no filing read: answered")
    except C.CompositeError as e:
        check(C.kind_of(e) == "timeout" and "still being read" in str(e), f"no filing read: said so, not 'nobody filed' ({e})")
    clear()
    out, _ = ask("insider_people", {r"/77/000000000226000003/form4\.xml$": "http5xx", **ROUTES}, symbol="TST")
    check(any("not read yet: the sums can still change" in n for n in out["notes"]), f"some unread: said so ({out['notes']})")


def test_summary():
    clear()
    held = {"rows": [{"holder": "BIG FUND", "status": "Added", "shares": 600, "pct_out": 0.06, "shares_prev": 500, "change": 100}, {"holder": "GONE LP", "status": "No report", "shares": 0, "pct_out": 0,
                                                                                                                                  "shares_prev": 300, "change": None}],
            "period": "2026-09-30", "prev": "2026-06-30", "outstanding": 10_000, "outstanding_now": 10_000, "outstanding_day": None, "shares": 600, "shares_prev": 800, "change": 0.2, "gone": []}
    held["gone"] = held["rows"][1:]
    old = holdings_13f.sides, sec_events.schedule_13d, ownership._majors
    stake = lambda who, pct, kind: {"filer": who, "pct_class": pct, "kind": kind, "filing_date": "2026-11-01"}  # noqa: E731
    holdings_13f.sides, ownership._majors = lambda sym: held, lambda sym: {"insiders_percent_held": 0.0123, "institutions_percent_held": 0.4, "institutions_count": 12}
    sec_events.schedule_13d = lambda sym: {"results": [stake("ACTIVE LP", 9.1, "13D (active)"), stake("INDEX CO", 7.0, "13G (passive)"), stake("LEFT LP", 3.0, "13D (active)")], "sources": [], "as_of": "2026-11-01"}
    try:
        out, _ = ask("ownership", symbol="TST")
        covered("ownership", "us", out)
        check({s["name"] for s in out["sources"]} == {"SEC EDGAR"}, f"no duplicate SEC + SEC EDGAR source ({[s['name'] for s in out['sources']]})")
        check_as_of("ownership", out, "2026-12-11", "the insiders' newest filing")
        t = {x["question"]: x for x in out["tiles"]}
        own, moves, ins, act = (t[k] for k in (ownership.OWNS, ownership.MOVES, ownership.INSIDE, ownership.STAKES))
        check(own["value"] == "6.0%" and "Sep 30, 2026" in own["as_of"], f"600 of 10,000 shares ({own})")
        check(moves["value"] == "Adding" and moves["label"].startswith("+20.0%") and any("Gone LP" in x and "not counted as a sale" in x for x in moves["lines"]), f"the direction leaves out a manager without a report ({moves})")
        check(ins["value"] == "Net buying" and ins["label"].startswith("+$375 k") and any("Under 10b5-1 plans in 12 months: $98 k sold" == x for x in ins["lines"]) and any("Ann Chief sold 1,500" in x and "15.0% of the shares held" in x for x in ins["lines"]), f"insiders ({ins})")
        check(act["value"] == "1 holder on 13D" and act["lines"][0] == "13D: Active LP 9.1% (2026-11)" and "On 13D until it fell under 5%: Left LP 3.0% (2026-11)" in act["lines"], f"a stake under 5% is no stake, and is named as gone ({act})")
        check(len(out["results"]) == 4 and "Net buying" in out["content"] and out["as_of"] == "2026-12-11", "the same as rows and as text")

        load, insiders.load = insiders.load, lambda sym: {**load(sym), "rows": [dict(r, kind="Purchase (10b5-1 plan)", shares=10, value_usd=59_367) for r in load(sym)["rows"][:1]]}
        try:
            C._cache.clear()
            ins = next(x for x in ask("ownership", symbol="TST")[0]["tiles"] if x["question"] == ownership.INSIDE)
        finally:
            insiders.load = load
        check(ins["lines"][1] == "Under 10b5-1 plans in 12 months: $59 k bought" and ins["value"] == "No discretionary trades", f"a purchase under a plan is named ({ins})")

        got = {"results": [dict(stake("RESSLER RICHARD S (+6 joint filers)", 4.6, "13D (active)"), filing_date="2026-02-01"), dict(stake("BIG B", 38.4, "13D (active)"), **{"class": "A"})], "as_of": "2026-11-01"}
        ins = {"owners": {"9": {"name": "RESSLER RICHARD S"}}, "held": {"9": {"direct": 100, "indirect": 1400, "as_of": "2026-12-22"}}}
        blind = ownership._stakes({"results": [dict(stake("FMR LLC", None, "13G (passive)"), note=None)], "as_of": "2026-11-01"})["lines"]
        check(blind == ["1 holder without a readable percent: see the table"], f"a percent that could not be read is not 'no holder' ({blind})")
        lines = ownership._stakes(got, ins, 10_000)["lines"]
        check(not any("until it fell" in x for x in lines) and "By a newer insider filing: Richard S. Ressler about 15.0% (2026-12)" in lines and any("38.4% of Class A" in x for x in lines), f"a newer Form 4 overrules an old 13D ({lines})")
        check(any("until it fell" in x for x in ownership._stakes(got, ins, 10 ** 6)["lines"]), "but only with 5% or more")

        def broken(sym):
            raise C.CompositeError("busy", kind="timeout")
        holdings_13f.sides = broken
        C._cache.clear()
        out, _ = ask("ownership", symbol="TST")
        check_as_of("ownership", out, "2026-12-11", "without the holders")
        check(out["status"] == "partial" and [x["value"] for x in out["tiles"]] == ["Not read yet", "Not read yet", "Net buying", "1 holder on 13D"], f"one source down: the others stand ({out['status']})")
        trade = lambda day, who, code, n, v: {"transaction_date": day, "owner_name": who, "transaction_type_code": code, "securities_transacted": n, "market_value": v}  # noqa: E731
        api, C.api = C.api, lambda *a, **k: [trade("2026-11-02", "A", 1, -100, -4_000_000), trade("2026-02-02", "B", 1, 10, 500_000), trade("2026-11-03", "A", 5, 100, 9e9), trade("2025-01-02", "A", 1, -1, -9e9)]
        try:
            out, _ = ask("ownership", symbol="ABC.TO")
        finally:
            C.api = api
        t = {x["question"]: x for x in out["tiles"]}
        check(len(t) == 3 and t[ownership.OWNS]["value"] == "40.0%" and t[ownership.INSIDE]["label"].startswith("-C$4.0 mn") and "12 months: -C$3.5 mn (1 buyer, 1 seller)" in t[ownership.INSIDE]["lines"], f"Canada ({t})")
        row = lambda day, who, text, n: {"transaction_date": day, "owner_name": who, "description": text, "securities_transacted": n}  # noqa: E731
        api, C.api = C.api, lambda *a, **k: [row("2026-08-01", "C", "Purchase at price 5.00 per share.", 10), row("2026-10-30", "S", "Sold at price 54.25 per share.", 33000), row("2026-11-30", "S", "", 99),
                                             row("2025-10-30", "S", "Sold at price 1 per share.", 7)]
        try:
            out, _ = ask("ownership", symbol="ABC.L")
            C.api = lambda *a, **k: []
            none, _ = ask("ownership", symbol="ABC.DE")
        finally:
            C.api = api
        covered("ownership", "gbp", out)
        covered("ownership", "eur", none)
        t = out["tiles"][1]
        check(t["value"] == "1 sale, 1 purchase" and t["lines"][0] == "Latest: S sold 33,000 shares on Oct 30, 2026" and t["tone"] == "flat", f"elsewhere: counted, a grant without a price is neither ({t})")
        check([x["tone"] for x in none["tiles"]] == ["flat", "na", "na"] and none.get("as_of_na") and none["tiles"][1]["value"] == "No free source", "nothing to show: said so")
    finally:
        holdings_13f.sides, sec_events.schedule_13d, ownership._majors = old


if __name__ == "__main__":
    days = [(TODAY - dt.timedelta(days=i)).isoformat() for i in range(400, -1, -1)]
    valuation._splits = lambda sym, ttl=0: [("2026-06-01", 2.0)]
    C.history = lambda syms, start: {syms[0]: [(d, 45.0) for d in days]}
    C._today = lambda: TODAY
    for module in (insiders, sec_events):
        module.dt = type("dt", (), {**{k: getattr(dt, k) for k in ("date", "timedelta", "timezone")}, "datetime": Clock})
    clear()
    try:
        test_trades()
        test_people()
        test_dates()
        test_quiet()
        test_notices()
        test_followed()
        test_flow()
        test_accounts()
        test_reasons()
        test_partial()
        test_unread()
        test_summary()
    finally:
        clear()
        C._cache.clear()
    done("test_insiders")
