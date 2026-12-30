
"""Recorded inputs for the financial calculation rules. No provider calls."""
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




done("number_rules")
