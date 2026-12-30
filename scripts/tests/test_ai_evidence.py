"""Offline claim checks against frozen rows. No network or model."""
from _common import check, done
from ai import tools, verify

INTEL = "https://www.sec.gov/Archives/edgar/data/50863/000005086325000009/intc-20241228.htm"
ROW = dict(symbol="INTC", period="FY2024", currency="USD", filing_url=INTEL, cik="50863",
           NetIncomeLoss=-18756000000, ProfitLoss=-19233000000, revenue=53101000000)
DATA = dict(tool_call_id="t1", view="financials", results=[ROW], as_of="2024-12-28", sources=[{"name": "SEC"}])


def claim(text, data=DATA):
    result = verify.verify_numbers(text, [data])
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
    result = claim(text)
    check(result["state"] == verdict, f"{text} {result}")
    if verdict == "Matched to source":
        check(result["fact"]["filing_url"] == INTEL and result["fact"]["value"] < 0, "signed row and document")

check(claim("INTC FY2024 revenue $53.1 million")["why"] == ["scale"], "millions vs billions")
check(claim("MSFT FY2024 margin 24.97%", tools.calc("61.2 / 245.1 * 100"))["state"] == "Unclear", "typed input")
done("ai evidence")
