"""Offline cell citations. Selected rows from the public views, with unrelated columns removed."""

from _common import check, done
from ai import datasets, tools, verify
from composite.markets.boards import _quote_row


def table(view, symbol, **row):
    return dict(view=view, symbol=symbol, results=[row], as_of="2026-12-30")


APPLE = table("financials", "AAPL", fiscal_year=2024, fiscal_period="FY", currency="USD",
              period_ending="2024-09-28", filing_date="2024-11-01", revenue=391035000000, net_income=93736000000)
ROWS = [
    APPLE,
    table("financials", "SAP.DE", period_ending="2025-12-31", fiscal_period="FY", reported_currency="EUR", revenue=36800000000),
    table("ratios", "JPM", period="FY", period_ending="2025-12-31", pe=15.7388),
    table("segments", "AMZN", segment="Amazon Web Services", measure="revenue", unit="USD mn", FY2024=107556.0),
    table("holders_13f", "AAPL", date="2026-09-30", holders=6169, shares_mn=9449.0383),
    table("insider_trades", "AAPL", trade_date="2026-12-29", filing_date="2026-12-30", insider="Newstead Jennifer",
          kind="Sale (10b5-1 plan)", security="Common Stock", held_as="Direct", price=344.24, value_usd=-853715.2),
    table("debt_maturity_wall", "AAPL", bucket="Year 1 (FY2027)", principal_bn=9.991),
    table("yield_curve_table", "", maturity="1M", as_of="2026-12-30", source="US Treasury (par)", **{"yield": 4.33}),
    dict(table("etf_overlap", "SPY", name="NVIDIA Corp", weight_a=7.517, weight_b=7.597),
         as_of="2026-06-30", metadata={"date_delta_days": 0}, columns={"weight_a": "SPY weight", "weight_b": "QQQ weight"}),
    dict(table("consensus", "AAPL", period="Q Dec 2026 (0q)", basis="GAAP", end_date="2026-12-31", rev=156576228620), currency="USD"),
    table("policy_rates", "", country="Euro area", code="XM", as_of="2026-12-31", rate=2.75),
    table("sec_ftd", "GME", settlement_date="2026-11-27", shares=42987),
    dict(table("capital_alloc", "AAPL", period="FY", period_ending="2026-09-26", buybacks=86390.0), currency="USD"),
    table("cds_indices", "", index="CDX IG", maturity="2031-12-20", date="2026-12-30", level=57.21, unit="bp"),
]
# Right and wrong pairs frozen before the first run. Same amount and address wherever possible.
PAIRS = [
    (0, "revenue", "In FY2024, Apple reported revenue of $391B", "In FY2023, Apple reported revenue of $391B"),
    (1, "revenue", "SAP.DE revenue for FY2025 was €36.8B", "SAP.DE revenue for FY2025 was $36.8B"),
    (2, "pe", "JPM's FY2025 P/E was 15.74x", "JPM FY pe = 15.74x"),
    (3, "FY2024", "AMZN Amazon Web Services revenue was $107.6B in FY2024", "AMZN FY2024 revenue = $107.6B"),
    (4, "holders", "AAPL had 6,169 13F holders on 2026-09-30", "AAPL had 6,169 13F holders on 2026-12-30"),
    (5, "price", "Newstead Jennifer sold AAPL at $344.24 on 2026-12-29", "Newstead Jennifer sold AAPL at $344.24 on 2026-12-30"),
    (5, "value_usd", "Newstead Jennifer sold $853,715 of AAPL on 2026-12-29", "Newstead Jennifer bought $853,715 of AAPL on 2026-12-29"),
    (6, "principal_bn", "AAPL principal due in FY2027 was $9.991B", "AAPL principal due in FY2028 was $9.991B"),
    (7, "yield", "The 1-month US Treasury yield was 4.33% on 2026-12-30", "10-year\nUS 2026-12-30 yield = 4.33%"),
    (8, "weight_a", "NVIDIA Corp had a 7.517% weight in SPY on 2026-06-30", "SPY 2026-06-30 weight = 7.517%"),
    (9, "rev", "Analysts expect AAPL revenue of $156.6B for the quarter ending 2026-12-31",
     "Reported results:\nAAPL revenue of $156.6B for the quarter ending 2026-12-31"),
    (10, "rate", "The Euro area policy rate stood at 2.75% on 2026-12-31", "The US policy rate stood at 2.75% on 2026-12-31"),
    (11, "shares", "GME failures to deliver on 2026-11-27 totaled 42,987 shares", "GME shares outstanding on 2026-11-27 totaled 42,987 shares"),
    (12, "buybacks", "In FY2026 AAPL buybacks totaled $86.39B", "In FY2026 AAPL buybacks totaled $86.39M"),
    (13, "level", "CDX IG maturing 2031-12-20 was at 57.21 bp on 2026-12-30", "CDX IG maturing 2029-12-20 was at 57.21 bp on 2026-12-30"),
]


def cite(text, column, capture=0):
    item = verify.extract_numbers(text)[capture]
    end = item["end"]
    return text[:end] + f"[t1:1:{column}]" + text[end:]


def score(pairs):
    good = bad = conflicts = 0
    for i, col, yes, no in pairs:
        for text in (yes, no):
            source = [ROWS[i]]
            bare = verify.verify_numbers(text, source)
            check(not bare["verified"], text)
            result = verify.verify_numbers(cite(text, col), source)
            if text == yes:
                good += result["figures"][0]["state"] == "Named"
                conflicts += any(x["state"] == "Conflict" for x in result["figures"])
                if result["figures"][0]["state"] != "Named":
                    print("miss", text, [x["why"] for x in result["figures"]])
            else:
                # An omitted qualifier need not contradict a cell. No prose earns a positive.
                bad += bool(result["verified"])
                if i not in (2, 8):
                    check(result["figures"][0]["state"] == "Conflict", str(result["figures"][0]) + no)
                check(not result["verified"], text)
    print("Right", good, "of", len(pairs), "wrong positives", bad, "false conflicts", conflicts)
    check(good >= len(pairs) * .9 and bad == conflicts == 0, "named cells in ordinary language")


score(PAIRS)

ORDINARY = [
    'AAPL FY2024 revenue = $391.0B',
    '- AAPL FY2024 revenue = $391.0B',
    '* AAPL FY2024 revenue = $391.0B',
    '1. AAPL FY2024 revenue = $391.0B',
    '**AAPL FY2024 revenue** = $391.0B',
    '- **AAPL FY2024 revenue:** $391.0B',
    'AAPL FY2024 revenue = **$391.0B**',
    'AAPL FY2024 revenue = $391.0B (SEC, 2024-09-28)',
    'AAPL FY2024 revenue = $391.0B, source: SEC',
    "Apple's revenue in FY2024 was $391.0B.",
    'Revenue in FY2024 was $391.0B.',
    "AAPL's FY2024 revenue was $391.0B.",
    'AAPL revenue was $391.0B in FY2024.',
    'In FY2024 AAPL revenue was $391.0B.',
    'AAPL revenue rose from $383.3B in FY2023 to $391.0B in FY2024.',
    'Apple earned $93.7B in FY2024 on revenue of $391.0B.',
    '| AAPL | FY2024 | $391.0B |',
    '| Period | revenue |\n|---|---|\n| FY2024 | $391.0B |\n| FY2023 | $383.3B |',
    'AAPL FY2024 total revenue = $391.0B',
    'AAPL FY2024 revenue = US$391.0B',
    'AAPL FY2024 revenue = USD 391.0B',
    'AAPL FY2024 revenue = 391.0 billion USD',
    'AAPL FY2024 revenue = about $391B',
    'AAPL 2024 revenue = $391.0B',
    'AAPL FY 2024 revenue = $391.0B',
    'AAPL FY24 revenue = $391.0B',
]

statement = dict(APPLE, results=APPLE["results"] + [dict(fiscal_year=2023, fiscal_period="FY", currency="USD", revenue=383285000000)])
supported = total = 0
for text in ORDINARY:
    annotated = text.replace("$391.0B", "$391.0B[t1:1:revenue]").replace("$383.3B", "$383.3B[t1:2:revenue]")
    annotated = annotated.replace("$391B", "$391B[t1:1:revenue]").replace("$93.7B", "$93.7B[t1:1:net_income]")
    for amount in ("USD 391.0B", "391.0 billion USD"):
        annotated = annotated.replace(amount, amount + "[t1:1:revenue]")
    result = verify.verify_numbers(annotated, [statement])
    check(result["text"] == text and result["checked"] > 0, "clean answer " + text)
    check(all(f["state"] != "Conflict" for f in result["figures"]), "no false alarm")
    check(not verify.verify_numbers(text, [statement])["verified"], "no implicit source")
    supported += sum(f["state"] == "Named" for f in result["figures"])
    total += result["checked"]
    if result["unverified"]:
        print("abstained", text)
print("Review wordings", supported, "of", total)
check(supported >= .9 * total, "ordinary presentation")

for extra in (dict(division="Cloud"), dict(approach="advanced"), dict(kind="guidance"), dict(segment="Cloud"), dict(holding="NVDA"),
              dict(maturity="2Y"), dict(strike=100), dict(tenor="1M"), dict(holder="Vanguard")):
    data = dict(APPLE, results=[dict(APPLE["results"][0], **extra)])
    check(verify.verify_numbers("AAPL FY2024 revenue = $391B[t1:1:revenue]", [data])["figures"][0]["state"] == "Unclear", str(extra))
for line in ("**10-year**\n", "This is false.\n", "Reported results:\n", "For another company, not Apple.\n"):
    check(not verify.verify_numbers(line + "AAPL FY2024 revenue = $391B[t1:1:revenue]", [APPLE])["verified"], line)
for ref in ("t1:2:revenue", "t1:1:net_income", "t2:1:revenue", "t1:1:made_up"):
    check(verify.verify_numbers(f"AAPL FY2024 revenue = $391B[{ref}]", [APPLE])["figures"][0]["state"] in ("Conflict", "Unclear"), ref)
check(verify.verify_numbers("AAPL FY2024 revenue = $391B[t1:1:revenue]", [dict(APPLE, view="x")])["figures"][0]["state"] == "Unclear", "undeclared table")

other = dict(APPLE, symbol="MSFT")
check(not verify.verify_numbers("Revenue in FY2024 was $391B[t1:1:revenue]", [APPLE, other])["verified"],
      "implicit subject across companies")
check(verify.verify_numbers("AAPL FY2024 revenue = $391B[t1:1:revenue] (SEC, 2024-11-01)", [APPLE])["figures"][0]["state"] == "Conflict",
      "filing date substituted for statement date")

# Signed quantities from the Q1 cash statement, including the original outflow.
cash = dict(symbol="AAPL", period_ending="2025-12-27", fiscal_period="Q1", fiscal_year=2026,
            reported_currency="USD", operating_cash_flow=53925000000, capex=-2373000000)
ctx = tools.TurnContext("cash", None)
tid = ctx.next_id("company_financials")
data = dict(view="financials", results=[cash], tool_call_id=tid)
ctx.store.put(datasets.build(tid, [cash], data, {"tool": "company_financials", "args": {}}))
ctx.record(tid, "company_financials", {}, data, False, shown=False)
ctx.note_shown("company_financials", data, 300, False)
for op, amount, expected in (("-", "56.298", "Unclear"), ("+", "51.552", "Calculated")):
    ref, payload, err = tools.execute("calc", dict(expression=f"o{op}c", label="fcf", vars={
        "o": "t1.operating_cash_flow", "c": "t1.capex"}), ctx)
    check(not err, str(payload))
    out = verify.verify_numbers(f"AAPL Q1 FY2026 free cash flow = ${amount}B[{ref}:1:fcf]", ctx.payloads())
    check(out["figures"][0]["state"] == expected, str(out)[:650])
for sentence in ("Apple brought in $391B of revenue.", "| Revenue | $391B |", "It was $391B over the year.",
                 "Revenue hit $391B, up 12% year over year."):
    result = verify.verify_numbers(cite(sentence, "revenue"), [APPLE])
    check(result["figures"][0]["state"] == "Named" and not result["verified"], sentence)
for sentence in ("Microsoft revenue $391B", "MSFT revenue $391B", "Apple FY23 revenue $391B",
                 "Apple quarterly revenue $391B", "Apple Q2 FY2024 revenue $391B", "Apple sales in 2025 were $391B",
                 "Apple's net income was $391B", "Apple Services segment revenue $391B",
                 "Apple cost of revenue $391B", "Apple cash flow $391B", "Apple GAAP EPS $391B", "Apple revenue $391B per diluted share",
                 "Apple FY2024 revenue $391B per share", "Apple FY2024 revenue was $391B%"):
    check(verify.verify_numbers(cite(sentence, "revenue"), [APPLE])["figures"][0]["state"] == "Conflict", sentence)
check(verify.verify_numbers("Revenue $391B[t1:1:revenue] CAD", [APPLE])["figures"][0]["state"] == "Conflict",
      "a currency after the address cannot silently detach it")
check(verify.verify_numbers("Revenue $391B[t1:1:revenue][t1:1:net_income]", [APPLE])["figures"][0]["state"] == "Unclear",
      "two cell addresses on one amount")
profit = table("financials", "AAPL", period_ending="2026-09-26", fiscal_period="FY", fiscal_year=2026, currency="USD", net_income=121e9)
for sentence, expected in (("Apple lost $121B[t1:1:net_income] in fiscal 2026.", "Conflict"), ("Apple lost about $121B[t1:1:net_income].", "Conflict"),
                           ("Apple lost share, yet net income was $121B[t1:1:net_income].", "Named"),
                           ("About a quarter became profit: $121B[t1:1:net_income].", "Named"),
                           ("In the quarter net income was $121B[t1:1:net_income].", "Conflict")):
    r = verify.verify_numbers(sentence, [profit])
    check(r["figures"][0]["state"] == expected, sentence + str(r))
intel = table("financials", "INTC", period_ending="2026-09-26", is_ltm=True, basis="4q", currency="USD",
              revenue=59.9e9, capex=-13.7e9, operating_cash_flow=17.5e9)
text = ("Intel revenue over the last 12 months was $59.9B[t1:1:revenue]. "
        "Capital spending took $13.7B[t1:1:capex] of $17.5B[t1:1:operating_cash_flow] operating cash flow.")
r = verify.verify_numbers(text, [intel])
check([f["state"] for f in r["figures"]] == ["Named"] * 3, str(r))
check(verify.verify_numbers("Capital spending +$13.7B[t1:1:capex]", [intel])["figures"][0]["state"] == "Conflict", "explicit sign")
# Quotes use the observation day. The table can have a later as_of.
def shown(view, row, col, amount, expected="Named", **extra):
    source = dict(view=view, results=[row], as_of="2026-12-31", **extra)
    output = verify.verify_numbers(amount + f"[t1:1:{col}]", [source])
    f, = output["figures"]
    check(f["state"] == expected, f"{amount}: {f}")
    if expected == "Named":
        check(f["fact"]["field"] == col and not output["verified"], "a source alone cannot verify text")
        duplicate = dict(source, results=[row, row])
        check(verify.verify_numbers(amount + f"[t1:1:{col}]", [duplicate])["figures"][0]["state"] == "Unclear", "duplicate " + view)
    return f["fact"]


day = "2026-12-29"
def quote(symbol, last):
    return _quote_row(symbol, symbol, [("2026-12-28", 100), (day, last)])


check(shown("board", quote("^GSPC", 6012), "price", "6,012")["date"] == day, "index date")
shown("board", quote("^TNX", 4.12), "price", "4.12%")
shown("board", quote("^TNX", 4.12), "price", "$4.12", "Conflict")
shown("board", quote("XLK", 105), "chg_pct", "5%")
shown("board", quote("XLK", 105), "price", "$105", "Unclear")
shown("board", dict(quote("XLK", 105), as_of=None), "chg_pct", "5%", "Unclear")
shown("board", quote("JPY=X", 153.4), "price", "USD/JPY 153.4")
shown("board", quote("JPY=X", 153.4), "price", "JPY/USD 153.4", "Conflict")
shown("board", quote("CL=F", 69.4), "price", "$69.40")
shown("board", quote("ZC=F", 450), "price", "$4.50")
shown("board", quote("ZC=F", 450), "price", "$450", "Conflict")
watch = dict(quote("RY.TO", 201), currency="CAD")
shown("watchlist", watch, "price", "CAD 201")
shown("watchlist", watch, "price", "201 CAD")
shown("watchlist", watch, "price", "C$201")
shown("watchlist", watch, "price", "TD.TO CAD 201", "Conflict")
shown("watchlist", watch, "price", "On 2026-12-31 CAD 201", "Conflict")
shown("watchlist", watch, "price", "$201", "Conflict")
shown("comps", dict(symbol="AAPL", mcap_usd=3210), "mcap_usd", "$3.21T")
shown("comps", dict(symbol="AAPL", pe=31.2), "pe", "31.2x")
shown("comps", dict(symbol="AAPL", div_yield=.0044), "div_yield", "0.44%")
shown("comps", dict(name="Peer median", pe=31.2), "pe", "31.2x", "Unclear", symbol="AAPL")
shown("snapshot", dict(symbol="AZN.L", currency="GBP", target_currency="GBp", target_mean=12500), "target_mean", "£125")
shown("earnings_history", dict(date=day, eps_est=2.4), "eps_est", "$2.40", symbol="INTC", currency="USD")
shown("consensus", dict(period="FY Dec 2027", end_date="2027-12-31", basis="GAAP", rev_high=112e9),
      "rev_high", "$112B", symbol="INTC", currency="USD")
shown("consensus", dict(period="Q Sep 2027", basis="Zacks adj.", eps=2.7), "eps", "$2.70", symbol="INTC", currency="USD")
shown("capital_alloc", dict(period="FY", period_ending=day, dividends=1250), "dividends", "$1.25B", symbol="AAPL", currency="USD")
shown("financials", dict(period="FY", period_ending=day, dividends_paid=-1250e6), "dividends_paid",
      "Apple paid dividends of $1.25B", symbol="AAPL", currency="USD")
shown("fx_matrix", dict(ccy="EUR", as_of=day, USD=1.09), "USD", "EUR/USD 1.09")
shown("fx_carry", dict(pair="USD/JPY", trade_date=day, days=91, spot=153.6), "spot", "153.6")
shown("futures_term_structure", dict(root="CL", front_month="Feb 2027", unit="$/bbl", as_of=day, front=69.5), "front", "$69.50")
monitor = dict(country="Japan", policy=1, policy_d=day, y10=2.02, rates_as_of="2026-12-30", unemp=.025,
               unemp_m="2026-11", gdp_yoy=.01, gdp_q="2026 Q3")
for col, amount, date in (("policy", "1%", day), ("y10", "2.02%", "2026-12-30"), ("gdp_yoy", "1%", "2026 Q3"), ("unemp", "2.5%", "2026-11")):
    check(shown("country_monitor", monitor, col, amount)["date"] == date, "per-series date " + col)
shown("country_monitor", monitor, "gdp_yoy", "Japan Q2 2026 1%", "Conflict")
shown("country_monitor", monitor, "policy", "Japan unemployment 1%", "Conflict")
shown("country_monitor", monitor, "policy", "Canada 1%", "Conflict")
shown("country_monitor", monitor, "policy", "Japan on 2026-12-30 1%", "Conflict")
shown("country_monitor", dict(monitor, policy_d=None), "policy", "1%", "Unclear")
done("Cell citations")
