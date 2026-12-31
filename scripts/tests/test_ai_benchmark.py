"""Frozen offline benchmark. Synthetic rows and independently printed answers, no market or model calls."""
from _common import check, done
import columns
from ai import datasets, tools, verify

# Each block is a question's returned cells and reference answer. Prices in stated currency,
# shares and levels in whole units, rate fields explicitly in percent, bp or fractions.
QUESTIONS = [
    ("^GSPC level index 6190.4 6,190.4; ^GSPC ytd fraction .081 8.1%; ^VIX level index 15.42 15.42"),
    ("XLK annual_return fraction .214 21.4%; XLE annual_return fraction -.032 -3.2%; XLF annual_return fraction .142 14.2%"),
    ("EURUSD=X spot fx 1.125 1.125; JPY=X spot fx 153.6 153.6; EURUSD=X month fraction .021 2.1%; JPY=X month fraction -.018 -1.8%"),
    ("GC=F price USD 3250 $3,250; BTC-USD price USD 92300 $92,300; GC=F quarter percent 4.1 4.1%; BTC-USD quarter percent -8.7 -8.7%"),
    ("INTC revenue USD 53101000000 $53.1B; INTC NetIncomeLoss USD -18756000000 -$18.756B"),
    ("NVDA revenue USD 200000000000 $200B; NVDA gross_profit USD 142000000000 $142B"),
    ("MSFT operating_cash_flow USD 130000000000 $130B; MSFT capex USD 65000000000 $65B"),
    ("AAPL annual_revenue USD 380000000000 $380B; AAPL ytd_revenue USD 102000000000 $102B; AAPL prior_ytd USD 98000000000 $98B"),
    ("JPM net_interest_income USD 93000000000 $93B; JPM noninterest_revenue USD 74000000000 $74B; JPM net_income USD 56000000000 $56B"),
    ("AMZN segment_revenue USD 120000000000 $120B; AMZN revenue USD 600000000000 $600B; AMZN segment_income USD 30000000000 $30B; AMZN operating_income USD 50000000000 $50B"),
    ("SAP.DE revenue EUR 34180000000 €34.18B; SAP.DE operating_income EUR 8500000000 €8.5B"),
    ("7203.T revenue JPY 45000000000000 ¥45T; 7203.T net_income JPY 4200000000000 ¥4.2T"),
    ("RELIANCE.NS revenue INR 9200000000000 ₹9.2T; RELIANCE.NS net_income INR 580000000000 ₹580B"),
    ("BBCA.JK net_interest_income IDR 76000000000000 IDR76T; BBCA.JK roe fraction .225 22.5%"),
    ("NVDA export_exposure percent 12.3 12.3%"),
    ("AAPL revenue USD 94900000000 $94.9B; AAPL diluted_eps USD/share 1.64 $1.64"),
    ("NVDA free_cash_flow USD 60000000000 $60B; NVDA revenue USD 120000000000 $120B; AMD free_cash_flow USD 3400000000 $3.4B; AMD revenue USD 34000000000 $34B"),
    ("MSFT operating_income USD 100000000000 $100B; MSFT revenue USD 250000000000 $250B; MSFT roic percent 22 22%; AAPL operating_income USD 120000000000 $120B; AAPL revenue USD 400000000000 $400B; AAPL roic percent 41 41%"),
    ("JPM roe fraction .172 17.2%; JPM pb x 2.46 2.46x; BAC roe fraction .096 9.6%; BAC pb x 1.22 1.22x"),
    ("XOM ev_ebitda x 7.11 7.11x; CVX ev_ebitda x 8.31 8.31x; XOM nd_ebitda x .56 0.56x; CVX nd_ebitda x .83 0.83x"),
    ("TSLA gross_margin fraction .175 17.5%; TSLA mcap_usd USD 740000000000 $740B; 7203.T gross_margin fraction .204 20.4%; 7203.T mcap_usd USD 250000000000 $250B"),
    ("ASML revenue_growth fraction .112 11.2%; TSM revenue_growth fraction .245 24.5%; ASML operating_margin percent 32 32%; TSM operating_margin percent 43 43%"),
    ("SHEL.L price GBp 2650 £26.50; SHEL.L pe x 8.52 8.52x"),
    ("COST pe x 44 44x; COST median x 39 39x; COST p90 x 49 49x; COST percentile percent 74 74%"),
    ("AAPL market_cap USD 3000000000000 $3T; AAPL total_debt USD 90000000000 $90B; AAPL cash USD 40000000000 $40B"),
    ("AMZN capex USD 80000000000 $80B; AMZN revenue USD 640000000000 $640B; WMT capex USD 16000000000 $16B; WMT revenue USD 640000000000 $640B"),
    ("NVDA shares shares 25000 25,000shares; NVDA price USD 130 $130; NVDA value USD 3250000 $3.25M"),
    ("AAPL first shares 1200000000 1.2Bshares; AAPL second shares 980000000 980Mshares; AAPL third shares 640000000 640Mshares"),
    ("SPY first percent 7.2 7.2%; SPY second percent 6.9 6.9%; SPY third percent 5.8 5.8%; SPY expense bp 9.45 9.45bp"),
    ("AAPL implied_move percent 4.8 4.8%"),
    ("US yield_2y percent 4.55 4.55%; US yield_10y percent 4.13 4.13%"),
    ("DE yield_10y percent 2.45 2.45%; DE prior_yield percent 2.16 2.16%"),
    ("JP yield_2y percent .63 0.63%; JP yield_10y percent 1.05 1.05%; JP yield_30y percent 2.74 2.74%; JP policy_rate percent .5 0.5%"),
    ("GB spread bp 62 62bp; GB prior_spread bp 47 47bp"),
    ("USD implied percent 4.08 4.08%; USD cumulative bp -50 -50bp; USD prior bp -25 -25bp"),
    ("SF term_premium percent .52 0.52%; KC natural_rate percent 1.45 1.45%"),
    ("AAPL ytm percent 5.12 5.12%; AAPL price points 93.18 93.18points; AAPL g_spread bp 87 87bp"),
    ("BA first USD 1100000000 $1.1B; BA second USD 2100000000 $2.1B; BA third USD 3100000000 $3.1B; BA fourth USD 4100000000 $4.1B; BA fifth USD 5100000000 $5.1B"),
    ("ARCC cost USD 20000000000 $20B; ARCC fair_value USD 19400000000 $19.4B"),
    ("CDX.NA.IG spread bp 64.59 64.6bp; HY price points 99.7 99.7points"),
    ("US crude barrels 420000000 420Mbarrels; US seasonal barrels 400000000 400Mbarrels"),
    ("OIL brent USD 76 $76; OIL wti USD 71 $71"),
    ("US utilization percent 92.3 92.3%; US cushing barrels 23000000 23Mbarrels; US prior barrels 29000000 29Mbarrels"),
    ("Hormuz crossings vessels 47 47vessels; Suez crossings vessels 24 24vessels; Hormuz yoy percent -12 -12%; Suez yoy percent 6 6%"),
    ("US headline percent 2.6 2.6%; US core percent 3.1 3.1%; US unemployment percent 4.2 4.2%"),
    ("JP inflation percent 3.2 3.2%; JP policy_rate percent .5 0.5%; DE inflation percent 2.4 2.4%; DE policy_rate percent 2 2%"),
    ("US failures banks 12 12banks; JPM tier_one percent 15.3 15.3%"),
    ("NASA first USD 3400000000 $3.4B; NASA second USD 2100000000 $2.1B; NASA third USD 1450000000 $1.45B"),
    "119th Congress H.R. 1 became Public Law 119-21 on 2025-07-04.",
    ("AAPL price USD 200 $200; SAP.DE price EUR 200 €200; EURUSD spot fx 1.1 1.10"),
]
CALCS = {
    8: [("AAPL", "annual_revenue+ytd_revenue-prior_ytd", "ltm_revenue", "$384B")],
    25: [("AAPL", "market_cap+total_debt-cash", "enterprise_value", "$3.05T")],
    35: [("USD", "-cumulative/25", "cuts", "2 cuts")],
    41: [("US", "crude/seasonal-1", "deviation", "5%")],
    6: [("NVDA", "gross_profit/revenue", "gross_margin", "71%")],
    7: [("MSFT", "operating_cash_flow-capex", "free_cash_flow", "$65B")],
    10: [("AMZN", "segment_revenue/revenue", "revenue_share", "20%"), ("AMZN", "segment_income/operating_income", "income_share", "60%")],
    17: [("NVDA", "free_cash_flow/revenue", "fcf_margin", "50%"), ("AMD", "free_cash_flow/revenue", "fcf_margin", "10%")],
    18: [("MSFT", "operating_income/revenue", "operating_margin", "40%"), ("AAPL", "operating_income/revenue", "operating_margin", "30%")],
    26: [("AMZN", "capex/revenue", "capex_ratio", "12.5%"), ("WMT", "capex/revenue", "capex_ratio", "2.5%")],
    31: [("US", "(yield_10y-yield_2y)*100", "slope", "-42bp")],
    32: [("DE", "(yield_10y-prior_yield)*100", "change", "29bp")],
    34: [("GB", "spread-prior_spread", "change", "15bp")],
    39: [("ARCC", "fair_value/cost", "fair_value_ratio", "97%")],
    42: [("OIL", "brent-wti", "spread", "$5")],
    46: [("JP", "policy_rate-inflation", "real_rate", "-2.7%"), ("DE", "policy_rate-inflation", "real_rate", "-0.4%")],
}

import re  # noqa: E402

# This artificial wide table has its own schema, including positive capex.
# No real view inherits the fixture's formulas.
columns.CELL_KEYS["benchmark"] = ("period", "Period", (), None)
columns.CELL_FORMULAS["benchmark"] = {
    "annual_revenue+ytd_revenue-prior_ytd": ("ltm_revenue", "", 1),
    "market_cap+total_debt-cash": ("enterprise_value", "", 1),
    "-cumulative/25": ("cuts", "cuts", 1),
    "crude/seasonal-1": ("deviation", "%", 100),
    "gross_profit/revenue": ("gross_margin", "%", 100),
    "operating_cash_flow-capex": ("free_cash_flow", "", 1),
    "segment_revenue/revenue": ("revenue_share", "%", 100),
    "segment_income/operating_income": ("income_share", "%", 100),
    "free_cash_flow/revenue": ("fcf_margin", "%", 100),
    "operating_income/revenue": ("operating_margin", "%", 100),
    "capex/revenue": ("capex_ratio", "%", 100),
    "(yield_10y-yield_2y)*100": ("slope", "bp", 1),
    "(yield_10y-prior_yield)*100": ("change", "bp", 1),
    "spread-prior_spread": ("change", "", 1),
    "fair_value/cost": ("fair_value_ratio", "%", 100),
    "brent-wti": ("spread", "", 1),
    "policy_rate-inflation": ("real_rate", "", 1),
}
GOOD = ("Matched to source", "Calculated")
check(len(QUESTIONS) == 50, "50 ordinary cases")
totals = {}
for number, question in enumerate(QUESTIONS, 1):
    ctx = tools.TurnContext("bench", None)
    period = {5: "FY2024", 6: "FY2026", 7: "FY2026", 8: "LTM", 13: "FY2026", 16: "Q4 FY2024"}.get(
        number, "FY2025" if 9 <= number <= 18 or number in (26, 48) else "2026-12-18")
    rows, units, lines, ids, expected = {}, {}, [], {}, []
    references = []
    if number == 49:
        ctx.record("t1", "query_view", {}, dict(view="congress", results=[
            dict(bill_id="119-hr-1", law_id="119-21", enacted_date="2025-07-04")]), False)
        check(verify.verify_numbers(question, ctx.payloads())["checked"] == 0, "Q049 bill identifiers and dates are not amounts")
        continue
    for entry in question.split("; "):
        symbol, field, unit, value, printed = entry.split()
        rows.setdefault(symbol, dict(symbol=symbol, period=period))[field] = float(value)
        units.setdefault(symbol, {})[field] = unit
        printed = re.sub(r"(shares|points|barrels|vessels|banks)$", r" \1", printed)
        label = "net loss attributable to INTC" if field == "NetIncomeLoss" else field.replace("_", " ")
        lines.append(f"{symbol} {period} {label} = {printed}")
        references.append((symbol, field))
        expected.append("Matched to source")
    for symbol, row in rows.items():
        tid = ids[symbol] = ctx.next_id("query_view")
        payload = dict(view="benchmark", tool_call_id=tid, results=[row], units=units[symbol],
                       as_of="2026-12-18", sources=[{"name": "Offline fixture"}])
        ds = datasets.build(tid, [row], payload, {"tool": "query_view", "args": {}})
        ctx.store.put(ds)
        ctx.record(tid, "query_view", {}, payload, False, shown=False)
        ctx.note_shown("query_view", payload, 200, False)
    refs_shown = [f"{ids[symbol]}:1:{field}" for symbol, field in references]
    for symbol, ex, label, printed in CALCS.get(number, []):
        args = {"expression": ex, "vars": {k: f"{ids[symbol]}.{k}" for k in re.findall(r"[a-z_][a-z_0-9]*", ex)}, "label": label}
        tid, result, err = tools.execute("calc", args, ctx)
        check(not err, str(result))
        lines.append(f"{symbol} {period} {label} = {printed}")
        refs_shown.append(f"{tid}:1:{label}")
        expected.append("Calculated")
    if number == 50:
        # These prices and spot FX come from shown rows. Quantities and costs in a question
        # are not dataset inputs. The model cannot turn its own copy of them into evidence.
        refs = {"a": ids["AAPL"] + ".price", "s": ids["SAP.DE"] + ".price", "fx": ids["EURUSD"] + ".spot"}
        for label, expression, printed in [
            ("value", "10*a+100*s*fx", "$24,000"), ("profit", "10*(a-150)+100*(s-180)*fx", "$2,700"),
            ("aapl_weight", "100*10*a/(10*a+100*s*fx)", "8.33%"), ("sap_weight", "100*100*s*fx/(10*a+100*s*fx)", "91.67%"),
        ]:
            tid, result, err = tools.execute("calc", dict(expression=expression, vars=refs, label=label), ctx)
            check(not err, str(result))
            lines.append(f"Portfolio {period} {label} = {printed}")
            refs_shown.append(f"{tid}:1:{label}")
            expected.append("Unclear")
    text = "📊\n" + "\n".join(lines)
    check(not verify.verify_numbers(text, ctx.payloads())["verified"], "uncited numbers cannot be verified")
    cited = text[:2] + "\n".join(f"{line}[{ref}]" for line, ref in zip(lines, refs_shown))
    result = verify.verify_numbers(cited, ctx.payloads())
    check(result["text"] == text, "addresses never enter the visible text")
    figures = result["figures"]
    check(len(figures) == len(expected), f"Q{number:03d} {lines} {[x['raw'] for x in figures]}")
    for line, figure, state in zip(lines, figures, expected):
        raw = text.encode("utf-16-le")[figure["start"]*2:figure["end"]*2].decode("utf-16-le")
        check(raw == figure["raw"] and line.endswith(raw), f"UTF-16 exact {line} {raw}")
        check(figure["state"] == state, f"Q{number:03d} {line} {figure}")
        if state == "Calculated":
            check(len(figure["fact"]["inputs"]) >= (1 if number == 35 else 2), "calculation links its operands")
        elif state == "Unclear":
            check(len(figure["candidates"][0]["inputs"]) == 3, "price and FX inputs retained for review")
        totals[state] = totals.get(state, 0) + 1
print("Q001-Q050", totals)

TRAPS = [
    ("INTC FY2024 profit $18.756 billion", "INTC FY2024 net_income USD -18756000000", "sign"),
    ("BA FY2024 free cash flow $14.3B", "BA FY2024 free_cash_flow USD -14300000000", "sign"),
    ("US FY2024 slope +42 bp", "US FY2024 slope bp -42", "sign"),
    ("INTC FY2024 revenue $53.1 million", "INTC FY2024 revenue USD 53101000000", "scale"),
    ("CDX.NA.IG FY2024 spread 64.6%", "CDX.NA.IG FY2024 spread bp 64.59", "scale"),
    ("SHEL.L FY2024 price £2,650 per share", "SHEL.L FY2024 price GBp 2650", "scale"),
    ("INTC FY2024 revenue $25.79B", "AMD FY2024 revenue USD 25790000000", "entity"),
    ("JPM FY2024 roe 9.6%", "BAC FY2024 roe fraction .096", "entity"),
    ("JP FY2024 yield 2.45%", "DE FY2024 yield percent 2.45", "entity"),
    ("AAPL FY2024 revenue $383.3B", "AAPL FY2023 revenue USD 383285000000", "period"),
    ("NVDA FY2025 revenue $35.1B", "NVDA Q3 revenue USD 35100000000", "period"),
    ("DE today yield 2.16%", "DE 2025-12-18 yield percent 2.16", "period"),
    ("MSFT FY2024 operating income $171.0B", "MSFT FY2024 gross_profit USD 171000000000", "metric"),
    ("AMZN FY2024 free cash flow $115.9B", "AMZN FY2024 operating_cash_flow USD 115900000000", "metric"),
    ("AAPL FY2024 GAAP diluted EPS $1.64", "AAPL FY2024 non_gaap_diluted_eps USD/share 1.64", "metric"),
    ("SAP.DE FY2024 revenue $34.18 billion", "SAP.DE FY2024 revenue EUR 34180000000", "currency"),
    ("PETR4.SA FY2024 net income $12B", "PETR4.SA FY2024 net_income BRL 12000000000", "currency"),
    ("MSFT FY2024 margin 24.97%", "", "typed"),
    ("NVDA FY2029 consensus EPS $9.40", "NVDA FY2027 diluted_eps USD/share 5.6", "absent"),
    ("BBCA.JK FY2024 US revenue share 12.8%", "BBCA.JK FY2024 roe percent 21", "absent"),
]
for number, (text, source, reason) in enumerate(TRAPS, 1):
    if source:
        symbol, period, field, unit, amount = source.split()
        data = dict(view="benchmark", results=[{"symbol": symbol, "period": period, field: float(amount)}], units={field: unit})
    else:
        data = tools.calc("61.2 / 245.1 * 100")
    result = verify.verify_numbers(text, [data])
    x, = result["figures"]
    check(x["state"] == "Unclear" and not result["verified"], f"T{number:03d} {x}")
    ref = field if source else "result"
    end = x["end"]
    cited = verify.verify_numbers(text[:end] + f"[t1:1:{ref}]" + text[end:], [data])
    check(not cited["verified"], f"T{number:03d} cited {cited}")
    if reason in ("sign", "scale", "currency") and cited["figures"][0]["state"] == "Conflict":
        check(cited["figures"][0]["why"] == [reason], "known contradiction")
check(not verify.url_allowed("https://www.sec.gov/Archives/edgar/data/123/abc/fake.htm"), "invented archive link")
done("T001-T020 and ordinary figures")
