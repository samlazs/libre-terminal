
"""Recorded inputs for the financial calculation rules. No provider calls."""
from unittest.mock import patch
from _common import check, done
import composite as C


# Lloyds FY25 20-F and Dec 17 RNS. HSBC FY25 20-F and Dec 29 buyback.
for unit, major in (("GBp", "GBP"), ("GBX", "GBP"), ("GBx", "GBP"), ("ZAc", "ZAR"),
                    ("ZAC", "ZAR"), ("ILA", "ILS"), ("ILX", "ILS")):
    raw = dict(currency=major, price_to_book=113, book_value=47668/59790)
    r = C._ev_parts(raw, unit, {unit: .01}, "LLOY.L")
    check(r["pb"] is None and "minor" in r["note"], f"{unit} cannot verify Yahoo P/B without a price")
    r = C._ev_parts(dict(raw, current_price=90.09), unit, {unit: .01})
    check(round(r["pb"], 2) == 1.13, f"{unit} in major book units")
hsbc = dict(currency="USD", price_to_book=105.43, book_value=198225e6/17096522367)
check(C._ev_parts(hsbc, "GBp", {"GBp": .01*1.0662/.83415, "USD": 1})["pb"] is None, "HSBC no verified price")






# BP FY25 20-F distribution and HSBC Dec 29 6-K price, paired as a unit test.
for quote, close, cash, amount in [("GBp", 1222.35, "GBP", .24509), ("GBP", 12.2235, "GBp", 24.509)]:
    tr = C.total_return([("a", close), ("b", close)], {"a": amount, "b": amount}, quote_ccy=quote, div_ccy=cash)
    check(round(100*(tr[1][1]/tr[0][1]-1), 2) == 2.01, "only ex date after base, same units")


def bars(values, units):
    rows = [dict(date=f"2026-12-{21+i}", close=v, currency=u) for i, (v, u) in enumerate(zip(values, units))]
    with patch.object(C, "api", return_value=rows):
        return C._fetch_history(["TEST"], "2026-12-21", "1d", False)["TEST"]


check(bars([2650, 26.5], ["GBp", "GBP"])[0][1] == 26.5, "declared transition")
check(not bars([2650, 26.5], [None, "GBP"]), "unknown transition")
check(not bars([2650, 26.5, 2650], [None]*3), "alternating unmarked unit jumps")
check(C._ret(bars([26.5, .265], ["GBP"]*2), "1D") == -.99, "single real loss survives")



# SEC annual revenues, local tags first.
facts = [dict(symbol=s, unit=u, form="20-F" if s != "NVDA" else "10-K", span="annual",
              period_ending=d, value=v*1e9) for s, u, d, v in [
    ("TSM", "TWD", "2024-12-31", 2894.3077), ("TSM", "USD", "2024-12-31", 88.268),
    ("NVDA", "USD", "2025-01-26", 130.497), ("NVDA", "USD", "2026-01-25", 215.938),
    ("TM", "JPY", "2025-03-31", 48036.704), ("NVO", "DKK", "2025-12-31", 309.064)]]
with patch.object(C, "api", return_value=facts), patch.object(C, "cached_disk", side_effect=lambda k, ttl, fn: fn()) as disk:
    chart = C.compare(symbols="TSM,NVDA,TM,NVO", fact="revenue", period="annual")
    check([q["y"] for q in chart["data"]] == [[88.268], [130.497, 215.938]], "USD only before tag preference")
    check(all(u in str(chart["layout"]) for u in ("JPY", "DKK")), "foreign units disclosed")
    check("facts8_" not in disk.call_args.args[0], "do not serve old SEC units")

done("number_rules")
