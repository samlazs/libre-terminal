"""Offline claim checks against frozen rows. No network or model."""
from _common import check, done
from ai import tools, verify

INTEL = "https://www.sec.gov/Archives/edgar/data/50863/000005086325000009/intc-20241228.htm"
ROW = dict(symbol="INTC", period="FY2024", currency="USD", filing_url=INTEL, cik="50863",
           NetIncomeLoss=-18756000000, ProfitLoss=-19233000000, revenue=53101000000)
DATA = dict(tool_call_id="t1", view="financials", results=[ROW], as_of="2024-12-28", sources=[{"name": "SEC"}])


def claim(text, data=DATA, field="revenue"):
    end = verify.extract_numbers(text)[0]["end"]
    result = verify.verify_numbers(text[:end] + f"[t1:1:{field}]" + text[end:], [data])
    check(result["checked"] == 1, text)
    return result["figures"][0]


for scope, value, verdict in [
    ("attributable to Intel", "19.233", "Conflict"),
    ("including noncontrolling interests", "18.756", "Conflict"),
    ("attributable to Intel", "18.756", "Matched to source"),
    ("including noncontrolling interests", "19.233", "Matched to source"),
    ("", "18.756", "Unclear"),
]:
    text = f"INTC FY2024 net loss {scope} was ${value} billion."
    result = claim(text, field="ProfitLoss" if value == "19.233" else "NetIncomeLoss")
    check(result["state"] == verdict, f"{text} {result}")
    if verdict == "Matched to source":
        check(result["fact"]["filing_url"] == INTEL and result["fact"]["value"] < 0, "signed row and document")

check(claim("INTC FY2024 revenue $53.1 million")["why"] == ["scale"], "millions vs billions")
check(claim("MSFT FY2024 margin 24.97%", tools.calc("61.2 / 245.1 * 100"), "result")["state"] == "Unclear", "typed input")


# Failure controls outside the named traps. A positive requires the entire claim.
BAD = [
    "INTC FY2024 revenue $53.1B per share", "INTC FY2024 revenue $53.100B",
    "INTC FY2024 revenue $53.1B in Canada", "INTC FY2024 revenue ($53.1B)",
    "INTC FY2024 revenue $-53.1B", "INTC FY2024 revenue -$-53.1B",
    "INTC FY2024 revenue $53.1B%", "INTC FY2024 revenue $53.1B EUR",
    "INTC FY2024 revenue $53.1B adjusted", "INTC FY2024 revenue $53.1B/sh",
    "INTC FY2024 revenue $53.1B excluding tax", "INTC FY2024 revenue $53.1B projected",
    "INTC FY2024 net loss attributable to AMD $18.756B", "INTC FY2024 net loss attributable to Intel +$18.756B",
    "INTC FY2024 net income including noncontrolling interests $19.233B",
    "INTC FY2024 net loss attributable to Intel $19.233B", "INTC FY2024 net loss $18.756B",
    "INTC FY2024 revenue $53.1B to $60B", "INTC FY2024 revenue $53.1B (estimate)",
    "INTC FY2024 revenue $53.1B instead of $53.101B",
]
for text in BAD:
    r = verify.verify_numbers(text, [DATA])
    check(r["checked"] and not r["verified"], text)
    end = verify.extract_numbers(text)[0]["end"]
    for field in ("revenue", "NetIncomeLoss", "ProfitLoss"):
        cited = text[:end] + f"[t1:1:{field}]" + text[end:]
        check(not verify.verify_numbers(cited, [DATA])["verified"], cited)
for key in ("basic_eps", "diluted_eps", "eps"):
    data = dict(DATA, results=[dict(ROW, **{key: 1.639})])
    for basis in ("basic", "diluted"):
        x = claim(f"INTC FY2024 {basis} EPS $1.64", data, key)
        check(x["state"] == ("Unclear" if key == "eps" else "Matched to source" if key.startswith(basis) else "Conflict"),
              f"{key} {basis} {x}")
for data in [dict(DATA, results=[dict(ROW, basis="ytd")]), dict(DATA, results=[ROW, ROW])]:
    check(claim("INTC FY2024 revenue $53.1B", data)["state"] not in ("Matched to source", "Calculated"), "no silent choice")
check(claim("INTC FY2024 net loss attributable to Intel ($18.756B)", field="NetIncomeLoss")["state"] == "Matched to source", "never negate twice")
check(claim("INTC FY2024 revenue $53.101B", dict(DATA, results=[dict(ROW, cik="123")]))["fact"]["filing_url"] is None,
      "different CIK cannot acquire the link")
check(claim("INTC FY2024 revenue $53.101B", dict(DATA, results=[ROW, dict(ROW, period="FY2023", revenue=42000000000)]))["fact"]["row"] == 0,
      "period selected")

translated = dict(DATA, results=[dict(ROW, reported_currency="EUR", presentation_currency="USD")])
check(claim("INTC FY2024 revenue €53.101B", translated)["state"] == "Conflict", "reported currency cannot label translated amounts")
check(claim("INTC FY2024 revenue $53.101B", translated)["fact"]["context"]["presentation_currency"] == "USD", "shown currency retained")
rate = dict(DATA, results=[dict(ROW, margin=.125)], units={"margin": "fraction"})
for mixed in ("12.5% USD", "12.5% shares", "12.5% points"):
    check(claim(f"INTC FY2024 margin {mixed}", rate, "margin")["state"] == "Unclear", "conflicting suffix")
for basis in ("YTD", "year-to-date", "nine months", "quarterly"):
    subset = dict(DATA, results=[dict(ROW, basis=basis)])
    check(not verify.verify_numbers("INTC FY2024 revenue $53.101B[t1:1:revenue]", [subset])["verified"], "interim figures are not annual")

from ai import datasets  # noqa: E402
ctx = tools.TurnContext("evidence", None)
rows = [dict(ROW, period=f"FY{year}", date=f"{year}-12-31", revenue=year*1000) for year in range(2000, 2025)]
ds = datasets.build("t1", rows, DATA, {"tool": "company_financials", "args": {"symbol": "INTC"}})
ctx.store.put(ds)
preview = dict(datasets.digest(ds), tool_call_id="t1")
ctx.record("t1", "company_financials", {}, preview, False, shown=False)
ctx.note_shown("company_financials", preview, 1000, False)
hidden = "INTC FY2011 revenue $2,011,000[t2:1:revenue]"
check(not verify.verify_numbers(hidden, ctx.payloads())["verified"], "not in the sample")
ctx.id_base = 1
_, page, error = tools.execute("data_read", {"dataset": "t1", "match": {"period": "FY2011"}, "columns": ["revenue"]}, ctx)
check(not error, str(page))
found = verify.verify_numbers(hidden, ctx.payloads())["figures"][0]
check(found["state"] == "Matched to source" and found["fact"]["id"] == "t1:11:revenue" and found["fact"]["filing_url"] == INTEL,
      f"narrow read keeps source row {found}")
done("ai evidence")
