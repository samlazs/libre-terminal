"""The lines read out of the filings themselves (terminal/composite/equity/filed_lines.py), offline. Figures in USD millions as the filings give them.

AMD, EV/EBITDA at each year end of the page: market value = close x diluted average shares of the latest quarter filed by then; EV = market value + debt - cash of that balance
sheet; EBITDA = operating income + all depreciation and amortization of the twelve months: last annual report + year to date - the same of a year before.
  FY2025  214.99 x 1641 = 352,799; debt 3,220, cash 4,808; EBITDA 1,900 + 1,942 - 1,029 + 3,064 + 2,253 - 2,309 = 5,821: 351,211 / 5,821 = 60.34
          depreciation of 2024 is 671 + 2,393 (other + acquired intangibles) = 3,064 in the 10-K of February 2025, which splits in two what one line of 3,453 held a year before
  FY2022  64.77 x 1625 = 105,251; debt 2,466, cash 3,398; EBITDA 3,648 + 1,413 - 2,441 + 407 + 2,954 - 289 = 5,692: 104,319 / 5,692 = 18.33
Microsoft split its depreciation line anew in 2026: nine months to March 2025 were 22,950 as filed and 20,116 a year later. The year 34,153 of July 2025 holds the 22,950:
  twelve months to March 2026 = 34,153 + 27,512 - 22,950 = 38,715, not 41,549; EBITDA 148,957 + 38,715 = 187,672; EV 373.02 x 7,445 + 40,262 - 32,105 = 2,785,291: 14.84
3M spun Solventum off on 1 April 2024: revenue of 2023 is 32,681 in the 10-K of February 2024 and 24,610 in the next. Year + half year - half year of a year before
  (32,681 + 12,271 - 12,338) would hold health care in one part and not in the others."""

import datetime as dt
import json
import re
from unittest.mock import patch

from _common import check, done

import composite as C
from composite.equity import filed_lines as L
from composite.equity import ratio_valuation as W
from composite.equity import ratios as R

M = 1e6
NAMES = {"rev": "RevenueFromContractWithCustomerExcludingAssessedTax", "revs": "Revenues", "op": "OperatingIncomeLoss", "da": "DepreciationDepletionAndAmortization", "rest": "OtherDepreciationAndAmortization",
         "dep": "Depreciation", "amort": "AmortizationOfIntangibleAssets", "adj": "AdjustmentForAmortization", "pre": L.PRETAX[1], "gains": L.GAINS, "int": "InterestExpense", "ocf": L.OCF, "ocfk": L.OCF_KEPT, "ocfs": L.OCF_SOLD,
         "capex": "PaymentsToAcquirePropertyPlantAndEquipment", "util": "RegulatedAndUnregulatedOperatingRevenue", "ni": "NetIncomeLoss", "nis": L.NI_SOLD[0], "assets": "Assets", "cash": "CashAndCashEquivalentsAtCarryingValue", "intx": "InterestExpenseNonoperating", "intd": "InterestExpenseDebt", "debt": "DebtLongtermAndShorttermCombinedAmount",
         "later": "LongTermDebtNoncurrent", "part": "LongTermDebtCurrent", "whole": "LongTermDebt", "short": "ShortTermBorrowings", "paper": "CommercialPaper", "due": "DebtCurrent", "leases": "FinanceLeaseLiability",
         "lease1": "FinanceLeaseLiabilityCurrent", "lease2": "FinanceLeaseLiabilityNoncurrent", "later_l": "LongTermDebtAndCapitalLeaseObligations", "part_l": "LongTermDebtAndCapitalLeaseObligationsCurrent",
         "whole_l": "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities", "bank": "ShortTermBankLoansAndNotesPayable", "goods": "InventoryNetOfAllowancesCustomerAdvancesAndProgressBillings", "works": L.CAPEX_OTHER, "land": L.LAND, "held": "AssetsOfDisposalGroupIncludingDiscontinuedOperationCurrent"}


def book(*filings, pages=None):
    """Filed of (form, filed, start, end, flows, start and flows of the comparative or None, balance). pages: {(day filed, kind): statement as the SEC shows it}."""
    got = {"filings": {}, "rows": {}, "stock": True, "cik": 1 if pages is not None else None, "of": {}}
    for i, (form, filed, start, end, now, was, sheet) in enumerate(filings):
        accn = f"{i:04}"
        got["filings"][accn] = [filed, form]
        for a, b, lines in ((start, end, now), *([was] if was else []), ("", end, {"assets": 1e6} | sheet)):
            for k, v in lines.items():
                got["rows"].setdefault(NAMES[k], []).append([a, b, v * M, accn])
    out = L.Filed(got)
    out.page = lambda r, kind: (pages or {}).get((r.filed, kind), {})
    return out


def mn(v):
    return None if v is None else round(v / M, 3)


def ev_ebitda(filed, day, end, close, shares):
    known, debt, cash = filed.as_known(day, end, filed.basis()), filed.debt(end)[0], filed.cash(end)
    return round((close * shares * M + debt - cash) / (known["operating_income"] + known["da"]), 2)


# ---------------------------------------------------------------- AMD, every year of the page
AMD = book(
    ("10-K", "2021-01-29", "2019-12-29", "2020-12-26", dict(rev=9763, op=1369, rest=312, dep=217, ocf=1071, capex=294, ni=2490), None, dict(cash=1595, whole=330, later=330)),
    ("10-Q", "2021-10-27", "2020-12-27", "2021-09-25", dict(rev=11608, op=2441, rest=289, ocf=2699, capex=215, ni=2188), ("2019-12-29", "2020-09-26", dict(rev=6519, op=799, rest=222, ocf=517, capex=220, ni=709)), dict(cash=2440, debt=313, later=1, short=312)),
    ("10-K", "2022-02-03", "2020-12-27", "2021-12-25", dict(rev=16434, op=3648, rest=407, dep=296, ocf=3521, capex=301, ni=3162), None, dict(cash=2535, debt=313, whole=1, later=1, short=312)),
    ("10-Q", "2022-11-02", "2021-12-26", "2022-09-24", dict(rev=18002, op=1413, rest=2954, ocf=2998, capex=326, ni=1299), ("2020-12-27", "2021-09-25", dict(rev=11608, op=2441, rest=289, ocf=2699, capex=215, ni=2188)), dict(cash=3398, debt=2466, later=2466, short=0)),
    ("10-K", "2023-02-27", "2021-12-26", "2022-12-31", dict(rev=23601, op=1264, rest=4174, dep=439, ocf=3565, capex=450, ni=1320), None, dict(cash=4835, debt=2467, later=2467, short=0)),
    ("10-Q", "2023-11-01", "2023-01-01", "2023-09-30", dict(rev=16512, op=59, da=2654, amort=2200, ocf=1286, capex=407, ni=187), ("2021-12-26", "2022-09-24", dict(rev=18002, op=1413, da=2954, amort=2500, ocf=2998, capex=326, ni=1299)), dict(cash=3561, debt=2467, part=750, later=1715, short=752)),
    ("10-K", "2024-01-31", "2023-01-01", "2023-12-30", dict(rev=22680, op=401, rest=3453, dep=441, ocf=1667, capex=546, ni=854), None, dict(cash=3933, debt=2468, later=1717, short=751)),
    ("10-Q", "2024-10-30", "2023-12-31", "2024-09-28", dict(rev=18127, op=1029, rest=2309, ocf=1742, capex=428, ni=1159), ("2023-01-01", "2023-09-30", dict(rev=16512, op=59, rest=2654, ocf=1286, capex=407, ni=187)), dict(cash=3897, debt=1720, part=0, later=1720, short=0)),
    ("10-K", "2025-02-05", "2023-12-31", "2024-12-28", dict(rev=25785, op=1900, rest=671, dep=454, amort=2400, adj=2393, ocf=3041, capex=636, ni=1641),
     ("2023-01-01", "2023-12-30", dict(rev=22680, op=401, rest=642, dep=441, amort=2800, adj=2811, ocf=1667, capex=546, ni=854)), dict(cash=3787, debt=1721, part=0, later=1721, short=0)),
    ("10-Q", "2025-11-05", "2024-12-29", "2025-09-27", dict(rev=24369, op=1942, rest=556, amort=1697, ocf=5109, ocfk=4189, ocfs=920, capex=752, ni=2824, nis=175),
     ("2023-12-31", "2024-09-28", dict(rev=18127, op=1029, rest=499, amort=1810, ocf=1742, ocfk=1742, capex=428, ni=1159)), dict(cash=4808, debt=3220, part=873, later=2347)),
    ("10-K", "2026-02-04", "2024-12-29", "2025-12-27", dict(rev=34639, op=3694, rest=750, dep=521, amort=2300, adj=2254, ocf=7709, ocfk=6493, ocfs=1216, capex=974, ni=4335, nis=66),
     ("2023-12-31", "2024-12-28", dict(rev=25785, op=1900, rest=671, dep=454, amort=2400, adj=2393, ocf=3041, ocfk=3041, capex=636, ni=1641)), dict(cash=5539, debt=3222, part=874, later=2348, short=874)),
    ("10-Q", "2026-11-04", "2025-12-28", "2026-09-26", dict(rev=35166, op=6298, rest=666, amort=1629, ocf=6523, ocfk=6523, ocfs=0, capex=1845, ni=6108, nis=3),
     ("2024-12-29", "2025-09-27", dict(rev=24369, op=1942, rest=556, amort=1697, ocf=5109, ocfk=4189, ocfs=920, capex=752, ni=2824, nis=175)), dict(cash=7404, debt=7079, part=0, later=7079)),
)
got = [ev_ebitda(AMD, *x) for x in (("2026-12-22", "2026-09-26", 475.64, 1661), ("2025-12-26", "2025-09-27", 214.99, 1641), ("2024-12-27", "2024-09-28", 125.19, 1636), ("2023-12-29", "2023-09-30", 147.41, 1629),
                                    ("2022-12-30", "2022-09-24", 64.77, 1625), ("2021-12-23", "2021-09-25", 146.14, 1230))]
check(got == [71.17, 60.34, 45.24, 63.17, 18.33, 52.4], f"AMD: EV/EBITDA of the latest close and of the five fiscal years, by hand from the filings ({got})")
got = {e: mn(AMD.period("da", e, r * M)) for e, r in (("2025-12-27", 34639), ("2024-12-28", 25785), ("2023-12-30", 22680), ("2022-12-31", 23601), ("2021-12-25", 16434))}
check(got == {"2025-12-27": 3004, "2024-12-28": 3064, "2023-12-30": 3453, "2022-12-31": 4174, "2021-12-25": 407}, f"all depreciation and amortization of the year, one line or two ({got}); depreciation alone was 439 in 2022")
check((mn(AMD.period("ocf", "2025-12-27", 34639 * M)), mn(AMD.period("ocf_whole", "2025-12-27", 34639 * M)), mn(AMD.period("ni_kept", "2025-12-27", 34639 * M))) == (6493, 7709, 4269),
      "2025: cash flow and profit of the business that goes on, 1,216 and 66 of the one sold left out as revenue has none of it")
check([mn(x) for x in AMD.growth("ocf", "2025-12-27", False, 34639 * M)[:2]] == [6493, 3041], "both years of a growth rate from one filing")
check(AMD.as_known("2025-11-04", "2025-09-27") is None and AMD.as_known("2025-11-05", "2025-09-27")["revenue"] == (25785 + 24369 - 18127) * M, "a filing counts from the day it was filed")
check(AMD.period("da", "2025-12-27", 30000 * M) is None and AMD.period("da", "2019-12-28", 6731 * M) is None, "no figure beside another revenue, none for a year no filing has")


# ---------------------------------------------------------------- Microsoft: a line of its own name, split anew
def flows_page(n, day, before, now, was):
    return {"title": "CASH FLOWS STATEMENTS", "columns": [(n, day), (n, before)], "n": 6, "rows": [("Net income", "us-gaap_NetIncomeLoss", [9e9, 9e9]), ("Depreciation, amortization, and other", "msft_DepreciationAmortizationAndOther", [now * M, was * M]),
            ("Amortization of debt discount", "msft_X", [5e9, 5e9]), ("Net cash from operations", "us-gaap_NetCashProvidedByUsedInOperatingActivities", [1e9, 1e9]), ("Depreciation of what comes later", "us-gaap_Y", [7e9, 7e9])]}


def bal_page(day, part, later):
    return {"title": "BALANCE SHEETS - USD ($)", "columns": [(0, day)], "n": 4, "rows": [
        ("Total assets", "us-gaap_Assets", [(part + later + 100000) * M]), ("Accounts payable", "us-gaap_AccountsPayableCurrent", [50000 * M]),
        ("Current portion of long-term debt", "us-gaap_LongTermDebtCurrent", [part * M]), ("Long-term debt", "us-gaap_LongTermDebtNoncurrent", [later * M]),
        ("Total liabilities", "us-gaap_Liabilities", [(part + later + 50000) * M])]}


MSFT = book(
    ("10-K", "2024-07-30", "2023-07-01", "2024-06-30", dict(rev=245122, op=109433), None, {}),
    ("10-Q", "2025-04-30", "2024-07-01", "2025-03-31", dict(rev=205283, op=94205), ("2023-07-01", "2024-03-31", dict(rev=180395, op=81508)), dict(cash=28828, paper=0, whole=42881, part=2999, later=39882, leases=39214)),
    ("10-K", "2025-07-30", "2024-07-01", "2025-06-30", dict(rev=281724, op=128528), ("2023-07-01", "2024-06-30", dict(rev=245122, op=109433)), dict(cash=30242, paper=0, whole=43151, part=2999, later=40152, leases=46172)),
    ("10-Q", "2025-10-29", "2025-07-01", "2025-09-30", dict(rev=77673, op=37961), ("2024-07-01", "2024-09-30", dict(rev=65585, op=30552)), {}),
    ("10-Q", "2026-04-29", "2025-07-01", "2026-03-31", dict(rev=241832, op=114634), ("2024-07-01", "2025-03-31", dict(rev=205283, op=94205)), dict(cash=32105, whole=40262, part=8839, later=31423, leases=62932)),
    ("10-K", "2026-07-29", "2025-07-01", "2026-06-30", dict(rev=331839, op=155237), ("2024-07-01", "2025-06-30", dict(rev=281724, op=128528)), dict(cash=20935, whole=40294, part=9227, later=31067, leases=66594)),
    ("10-Q", "2026-10-28", "2026-07-01", "2026-09-30", dict(rev=92279, op=45915), ("2025-07-01", "2025-09-30", dict(rev=77673, op=37961)), dict(cash=20281, whole=35481, part=4391, later=31090, leases=70973)),
    pages={("2024-07-30", "cash"): flows_page(12, "2024-06-30", "2023-06-30", 22287, 13861), ("2025-04-30", "cash"): flows_page(9, "2025-03-31", "2024-03-31", 22950, 15907),
           ("2025-07-30", "cash"): flows_page(12, "2025-06-30", "2024-06-30", 34153, 22287), ("2025-10-29", "cash"): flows_page(3, "2025-09-30", "2024-09-30", 13061, 7383),
           ("2026-04-29", "cash"): flows_page(9, "2026-03-31", "2025-03-31", 27512, 20116), ("2026-07-29", "cash"): flows_page(12, "2026-06-30", "2025-06-30", 38534, 29433),
           ("2026-10-28", "cash"): flows_page(3, "2026-09-30", "2025-09-30", 11744, 8147),
           ("2026-04-29", "balance"): bal_page("2026-03-31", 8839, 31423), ("2026-10-28", "balance"): bal_page("2026-09-30", 4391, 31090)})
check((mn(MSFT.as_known("2026-06-30", "2026-03-31")["da"]), ev_ebitda(MSFT, "2026-06-30", "2026-03-31", 373.02, 7445)) == (38715, 14.84), "Microsoft, June 2026: nine months of a year before as they were filed with that year")
check((mn(MSFT.as_known("2026-12-22", "2026-09-30")["da"]), ev_ebitda(MSFT, "2026-12-22", "2026-09-30", 458.91, 7446)) == (38534 + 11744 - 8147, 16.72), "today: the year of July 2026 is on the new split, so is the quarter that comes off it")
check(MSFT.debt("2026-03-31") == (40262 * M, False, None), "debt without the 62,932 of finance leases")

# Its 10-Q of January 2026 gives the quarter in a column of its own: 9,198. The six months on the new split less the first quarter on the old would be 17,345 - 13,061 = 4,284
half = flows_page(6, "2025-12-31", "2024-12-31", 17345, 11993)
half |= {"columns": [(3, "2025-12-31"), (3, "2024-12-31"), *half["columns"]], "rows": [(n, t, [v[0] if t != "msft_DepreciationAmortizationAndOther" else x * M, v[0], *v]) for n, t, v in half["rows"] for x in (9198,)]}
QTR = book(("10-Q", "2025-10-29", "2025-07-01", "2025-09-30", dict(rev=77673, op=37961, ocf=45057), None, {}),
           ("10-Q", "2026-01-28", "2025-10-01", "2025-12-31", dict(rev=81273, op=38275, ocf=35758), ("2025-07-01", "2025-12-31", dict(rev=158946, op=76236, ocf=80815)), {}),
           pages={("2025-10-29", "cash"): flows_page(3, "2025-09-30", "2024-09-30", 13061, 7383), ("2026-01-28", "cash"): half})
check(mn(QTR.period("da", "2025-12-31", 81273 * M, True)) == 9198, "the quarter the filing gives, before one worked out of two filings")


# ---------------------------------------------------------------- General Electric: plant and equipment 863 and intangible assets 357 on two lines, the first with the name of a total
def two(n, day, *rows):
    return {"title": "STATEMENT OF CASH FLOWS", "columns": [(n, day)], "n": 6, "rows": [(label, tag, [v * M]) for label, tag, v in rows] + [("Cash from operating activities", "us-gaap_NetCashProvidedByUsedInOperatingActivities", [1e9])]}


NAMES["dda"] = "DepreciationAmortizationAndAccretionNet"
PLANT, GOODWILL = ("Depreciation and amortization of property, plant and equipment", "us-gaap_DepreciationAmortizationAndAccretionNet"), ("Amortization of intangible assets", "us-gaap_AmortizationOfIntangibleAssets")
GE = book(("10-K", "2025-02-03", "2024-01-01", "2024-12-31", dict(revs=38702, dda=1184, amort=350), None, {}), ("10-K", "2026-01-29", "2025-01-01", "2025-12-31", dict(revs=45855, dda=863, amort=357), None, {}),
          pages={("2025-02-03", "cash"): two(12, "2024-12-31", ("Depreciation and amortization", PLANT[1], 1184)), ("2026-01-29", "cash"): two(12, "2025-12-31", (*PLANT, 863), (*GOODWILL, 357), ("Inventory step-up amortization", "ge_X", 80))})
check([mn(GE.period("da", f"{y}-12-31", r * M)) for y, r in ((2025, 45855), (2024, 38702))] == [1220, 1184], "both lines; in a filing with one line, that one holds both and the 350 of its notes are in it")
step = L.worn(two(12, "2022-12-31", ("Depreciation and amortization of property, plant and equipment", "us-gaap_DepreciationDepletionAndAmortization", 369.7), (*GOODWILL, 202.5), ("Inventory step-up amortization", "swk_X", 80.0)))
check(mn(step[(12, "2022-12-31")]) == 572.2, f"Stanley 2022: the step-up of inventory is a cost of what was sold ({step})")

# Broadcom 2022: 4,455 for intangible and right-of-use assets on one line, 529 of depreciation; the 529 alone made EBITDA 14,754
AVGO = book(("10-K", "2022-12-16", "2021-11-01", "2022-10-30", dict(rev=33203, op=14225, dep=529), None, {}), pages={("2022-12-16", "cash"): two(12, "2022-10-30", ("Amortization of intangible and right-of-use assets", "avgo_X", 4455), ("Depreciation", "us-gaap_Depreciation", 529))})
check(AVGO.period("da", "2022-10-30", 33203 * M) is None, "a line that holds two things: blank, not the rest alone")
check(mn(L.worn(two(12, "2025-12-31", ("Depreciation and amortization", "us-gaap_X", 2500), ("Amortization of above and below market leases and lease intangibles", "o_Y", -126)))[(12, "2025-12-31")]) == 2500, "a landlord's rents are no such line")

# Cisco: the 700 and 800 under the name of a total are of plant alone, in a note. Its cash flow statement has 2,507 and 1,957 on a line of its own name. The latest year can agree and an older one not
CSCO = book(("10-K", "2022-09-08", "2021-08-01", "2022-07-30", dict(rev=51557, da=800, amort=313), None, {}), ("10-K", "2025-09-03", "2024-07-28", "2025-07-26", dict(rev=56654, da=2811), None, {}),
            pages={("2022-09-08", "cash"): two(12, "2022-07-30", ("Depreciation, amortization, and other", "csco_X", 1957)), ("2025-09-03", "cash"): two(12, "2025-07-26", ("Depreciation, amortization, and other", "csco_X", 2811))})
check([mn(CSCO.period("da", e, r * M)) for e, r in (("2025-07-26", 56654), ("2022-07-30", 51557))] == [2811, 1957], "every line is held against the cash flow statement")
check(CSCO.own["2022-07-30"].da_tagged(("2021-08-01", "2022-07-30")) == 800 * M, "which the names alone do not tell")

# Stanley's 10-Q of October 2024 names plant (327.3) and intangibles (122.6); from 2025 on it names their total too. That the latest agrees says nothing of the older kind
NAMES["both"] = "DepreciationAndAmortization"
STAN = book(("10-Q", "2024-10-29", "2023-12-31", "2024-09-28", dict(rev=11645.2, da=327.3, amort=122.6), None, {}), ("10-Q", "2025-11-04", "2024-12-29", "2025-09-27", dict(rev=11400, da=274, amort=111, both=385), None, {}),
            pages={(d, "cash"): two(9, e, ("Depreciation and amortization of property, plant and equipment", "us-gaap_X", a), (*GOODWILL, b)) for d, e, a, b in (("2024-10-29", "2024-09-28", 327.3, 122.6), ("2025-11-04", "2025-09-27", 274, 111))})
check([mn(STAN.own[e].da(STAN.own[e].spans(e)[0])) for e in ("2025-09-27", "2024-09-28")] == [385, 449.9], "each kind of filing is checked")
# Simon Property charges 1,265.3 in its income statement; the 1,359.9 of its cash flow statement have financing costs in them
SPG2 = book(("10-K", "2025-02-21", "2024-01-01", "2024-12-31", dict(revs=5963.8, da=1265.3), None, {}), pages={("2025-02-21", "cash"): two(12, "2024-12-31", ("Depreciation and amortization", "spg_X", 1359.9)),
            ("2025-02-21", "income"): {"title": "Operations", "columns": [(12, "2024-12-31")], "rows": [("Depreciation and amortization", "us-gaap_Y", [1265.3 * M])]}})
check(mn(SPG2.period("da", "2024-12-31", 5963.8 * M)) == 1265.3, "what was taken off operating income is what is added back")
check(mn(L.worn(two(12, "2025-12-31", ("Depreciation and tooling amortization (Note 12)", "f_X", 7834), ("Other amortization", "f_Y", -1839), ("EV asset impairment/program cancellation asset write-downs (including depreciation)", "f_Z", 9435)))[(12, "2025-12-31")]) == 7834,
      "Ford 2025: no write-down, and no income spread over years")
check([bool(L.PAGES["income"].search(x)) for x in ("Consolidated Statements of Operations and Comprehensive Income - USD ($)", "Consolidated Statements of Income", "Consolidated Statements of Comprehensive Income - USD ($)", "Consolidated Statements of Cash Flows", "Statements of Changes in Equity")]
      == [True, True, False, False, False], "which page is the income statement")

# ---------------------------------------------------------------- Intel: a loss after next to nothing
check(R.growth(-4.48, 0.02, R.WILD) == R.NM and round(R.growth(-4.38, 0.4), 1) == -1195.0 and R.growth(-4.38, 0.4, R.WILD) == R.NM and round(R.growth(0.4, 1.94, R.WILD), 2) == -79.38,
      "Intel: EPS from 0.40 to -4.38 is a change of -1,195%, which says nothing; from 1.94 to 0.40 it does")
INTC = book(("10-K", "2025-01-31", "2023-12-31", "2024-12-28", dict(rev=53101, op=-11678, dep=9951, amort=1428, ni=-18756), None, dict(cash=8249, paper=0, due=3729, whole=50011, part=3729, later=46282)))
check(mn(INTC.period("da", "2024-12-28", 53101 * M)) == 11379 and INTC.debt("2024-12-28")[0] == 50011 * M, "Intel 2024: depreciation 9,951 and amortization 1,428 on two lines; debt 46,282 + 3,729")

# ---------------------------------------------------------------- a bank and an insurer: which line is all revenue
JPM = book(("10-K", "2026-02-13", "2025-01-01", "2025-12-31", dict(revs=182447, ni=57048), None, dict(whole_l=435206, short=64776)))
check(mn(JPM.as_known("2026-02-13", "2025-12-31", like=182447 * M)["revenue"]) == 182447 and round(57048 / 182447 * 100, 2) == 31.27, "JPMorgan 2025: net margin 31.27%")
MET = book(("10-K", "2026-02-19", "2025-01-01", "2025-12-31", dict(rev=2436, revs=77084, ni=3379), None, dict(short=355, whole_l=14467)),
           ("10-Q", "2026-11-06", "2026-01-01", "2026-09-30", dict(rev=2187, revs=58750, ni=4318), ("2025-01-01", "2025-09-30", dict(rev=1836, revs=53270, ni=2570)), dict(short=289, whole_l=14301)))
check([mn(MET.as_known("2026-12-22", "2026-09-30", like=x)["revenue"]) for x in (82564 * M, None)] == [82564, 82564], "MetLife: 77,084 + 58,750 - 53,270, not the 2,787 of fees under the usual name of revenue (P/S 0.70, not 20.8)")
check(MET.growth("revenue", "2025-12-31", False, 77084 * M) is None or MET.growth("revenue", "2025-12-31", False, 77084 * M)[0] == 77084 * M, "nor in a growth rate")

# NVIDIA went from one name of revenue to another within a year; its comparatives of a year before are the figures of then
NVDA = book(("10-Q", "2020-11-19", "2020-01-27", "2020-10-25", dict(rev=11672, da=810), None, {}), ("10-K", "2021-02-26", "2020-01-27", "2021-01-31", dict(rev=16675, da=1098), None, {}),
            ("10-Q", "2021-11-22", "2021-02-01", "2021-10-31", dict(revs=19271, da=865), ("2020-01-27", "2020-10-25", dict(revs=11672, da=810)), {}))
known = NVDA.as_known("2022-01-28", "2021-10-31")
check(not NVDA.restated("2021-10-31") and (mn(known["revenue"]), mn(known["da"])) == (24274, 1153), f"16,675 + 19,271 - 11,672 and 1,098 + 865 - 810 ({known})")
# NextEra: the standard statements give revenue under contracts with customers, a line in the notes; its income statement has 27,412
NEE = book(("10-K", "2026-02-13", "2025-01-01", "2025-12-31", dict(rev=25800, util=27412, op=8280, da=6580), None, {}))
check(mn(NEE.all_revenue("2025-12-31", False, 25800 * M)) == 27412 and mn(NEE.all_revenue("2025-12-31", False, 20000 * M)) == 20000 and mn(NVDA.all_revenue("2021-01-31", False, 16675 * M)) == 16675, "all operating revenue of a utility, any other revenue as it is")
# NextEra's last quarter of 2025: 27,412 less the 20,912 of nine months. The source has 6,000, a figure of the notes in billions
LOSS = book(("10-K", "2023-02-17", "2022-01-01", "2022-12-31", dict(rev=23000, util=20956), ("2021-01-01", "2021-12-31", dict(rev=18800, util=17069)), {}))
check([mn(LOSS.all_revenue(f"{y}-12-31", False, r * M)) for y, r in ((2022, 23000), (2021, 18800))] == [20956, 17069], "NextEra 2021 and 2022: less than under contracts, as its hedges lost")
NEQ = book(("10-Q", "2025-10-28", "2025-01-01", "2025-09-30", dict(rev=0, util=20912), None, {}), ("10-K", "2026-02-13", "2025-01-01", "2025-12-31", dict(util=27412), None, {}))
check(mn(NEQ.all_revenue("2025-12-31", True, 6000 * M)) == 6500 and mn(NEQ.all_revenue("2025-12-31", True, 3000 * M)) == 3000, "the year less nine months; a figure far from it is something else")
# CoreWeave had no annual report before 2025: 2024 stands in the first one beside it
CRWV = book(("10-K", "2026-03-02", "2025-01-01", "2025-12-31", dict(rev=5131, da=2454), ("2024-01-01", "2024-12-31", dict(rev=1915, da=863)), {}))
check(mn(CRWV.year("da", "2024-12-31", 1915 * M)) == 863 and CRWV.sale("2024-12-31", 1915 * M, year=True) == (True, False), "a year known from the comparative of the next")

# ---------------------------------------------------------------- a REIT
SPG = book(("10-K", "2025-02-21", "2024-01-01", "2024-12-31", dict(revs=5963.8, op=3092.8, da=1265.3), None, {}),
           ("10-Q", "2025-11-06", "2025-01-01", "2025-09-30", dict(revs=4573.0, op=2284.7, da=1005.7), ("2024-01-01", "2024-09-30", dict(revs=4381.6, op=2257.1, da=937.7)), dict(cash=553.1, whole=25900.0)))
known = SPG.as_known("2025-12-31", "2025-09-30")
check((mn(known["operating_income"] + known["da"]), mn(SPG.debt("2025-09-30")[0])) == (4453.7, 25900), f"Simon Property: 3,092.8 + 2,284.7 - 2,257.1 and 1,265.3 + 1,005.7 - 937.7; one line for all debt ({known})")

# ---------------------------------------------------------------- 3M: a real spin-off
MMM = book(
    ("10-Q", "2023-07-25", "2023-01-01", "2023-06-30", dict(revs=16356, op=-7717, da=915, ocf=2784, ni=-5865), ("2022-01-01", "2022-06-30", dict(revs=17531, op=1751, da=921, ocf=2138, ni=1377)), {}),
    ("10-K", "2024-02-07", "2023-01-01", "2023-12-31", dict(revs=32681, op=-9128, da=1987, ocf=6680, ni=-6995), ("2022-01-01", "2022-12-31", dict(revs=34229, op=6539, da=1831, ocf=5591, ni=5777)), {}),
    ("10-Q", "2024-07-26", "2024-01-01", "2024-06-30", dict(revs=12271, op=2421, da=731, ocf=1788, ni=2073, nis=164), ("2023-01-01", "2023-06-30", dict(revs=12338, op=-8492, da=915, ocf=2784, ni=-5865, nis=644)), {}),
    ("10-K", "2025-02-05", "2024-01-01", "2024-12-31", dict(revs=24575, op=4822, da=1363, ocf=1819, ni=4173, nis=164), ("2023-01-01", "2023-12-31", dict(revs=24610, op=-10689, da=1987, ocf=6680, ni=-6995, nis=1407)), {}))
check(MMM.restated("2024-06-30") and MMM.as_known("2024-12-31", "2024-06-30") is None, "3M, June 2024: the year has Solventum and the half years have not, no twelve months")
check([mn(x) for x in MMM.growth("revenue", "2024-12-31", False, 24575 * M)[:2]] == [24575, 24610], "revenue growth of 2024 on 2023 as the same filing states it: -0.14%, not -24.8% against 32,681")
check(MMM.period("ocf", "2024-12-31", 24575 * M) is None and MMM.period("da", "2024-12-31", 24575 * M) is None and mn(MMM.period("ocf_whole", "2024-12-31", 24575 * M)) == 1819,
      "its cash flows of 2024 have a quarter of Solventum and do not tell it apart: neither cash flow nor depreciation is that of 3M alone")
check(MMM.sale("2024-12-31", 24575 * M) == (True, True) and MMM.sale("2023-12-31", 32681 * M) == (True, False), "which filing names a business sold")
f = R.flows("sec", {"total_revenue": 24575 * M, "net_income": 4189 * M, "net_income_to_noncontrolling_interest": 16 * M}, {"net_cash_from_operating_activities": 1819 * M, "purchase_of_plant_property_and_equipment": -1181 * M},
            {"ni": 4173 * M, "ni_kept": 4009 * M, "ni_sold": 164 * M, "da": None, "ocf": None, "told": True, "names_sale": True})
check({"fcf_margin", "capex_revenue", "ebitda_margin"} & R.sold(f, {}) == {"fcf_margin", "capex_revenue"} and f["ebitda"] is None and round(R.column(f, {}, f, {}, {})["net_margin"], 2) == 16.31,
      "so no free cash flow margin and no EBITDA, and a net margin of what goes on: 4,009 / 24,575")

# ---------------------------------------------------------------- Baxter: held for sale is not gone
BAX = book(("10-K", "2024-02-08", "2023-01-01", "2023-12-31", dict(rev=14813, op=390, da=1263, ni=2656), None, dict(assets=28276, held=0)),
           ("10-Q", "2024-11-12", "2024-01-01", "2024-09-30", dict(rev=7883, op=449, da=752, ni=-137, nis=-299, ocf=531), ("2023-01-01", "2023-09-30", dict(rev=7634, op=403, da=720, ni=2411, nis=2449)), dict(assets=26676, held=2892)))
check(BAX.held("2024-09-30") and not BAX.held("2023-12-31") and BAX.held_out("2024-09-30", 15000 * M) and not BAX.held_out("2024-09-30", 100000 * M), "Baxter, September 2024: kidney care, 2,892 of 26,676, is still on its balance sheet and out of revenue")
st = type("S", (), {"filed": BAX, "ends": [], "provider": "sec"})()
SWK = book(("10-K", "2021-02-18", "2019-12-29", "2021-01-02", dict(rev=14534.6), None, {}), ("10-K", "2022-02-22", "2021-01-03", "2022-01-01", dict(rev=15617.2, nis=94.3), ("2019-12-29", "2021-01-02", dict(rev=13057.7, nis=100.0)), dict(assets=28180.1, held=3000)))
check(round(SWK.apart("2022-01-01"), 3) == 0.106, "Stanley, end of 2021: the security business earned 0.6% of revenue, and revenue of the year before is stated again without it")
NEM = book(("10-K", "2024-02-29", "2023-01-01", "2023-12-31", dict(rev=11812), None, {}), ("10-K", "2025-02-21", "2024-01-01", "2024-12-31", dict(rev=18682, nis=68), ("2023-01-01", "2023-12-31", dict(rev=11812, nis=27)), dict(assets=56349, held=4600)))
check(NEM.apart("2024-12-31") == 0.0, "Newmont: mines held for sale whose revenue is still in")
check(W.Restated.leaves.__doc__ is not None and st.filed.held("2024-09-30"), "so it was not spun off by then")

# ---------------------------------------------------------------- interest: one line in every period
MMM25 = book(("10-K", "2025-02-05", "2024-01-01", "2024-12-31", dict(rev=24575, op=4822, intd=472, intx=1191), None, {}),
             ("10-Q", "2025-10-21", "2025-01-01", "2025-09-30", dict(rev=18815, op=3833, intd=340, intx=724), ("2024-01-01", "2024-09-30", dict(rev=18565, op=3737, intx=939)), {}))
check(mn(MMM25.year("interest", "2024-12-31", 24575 * M)) == 1191 and mn(MMM25.year("interest", "2025-09-30", (24575 + 18815 - 18565) * M)) == 1191 + 724 - 939 and MMM25.interest_line()[0] == NAMES["intx"] and not MMM25.interest_line()[2],
      "3M 2024: 4,822 / 1,191 of interest expense is 4.05x; the 472 on debt alone would make it 10.2x")
LIN = book(("10-K", "2025-02-26", "2024-01-01", "2024-12-31", dict(rev=33005, op=8635, intd=555, intx=256), None, {}), ("10-K", "2026-02-25", "2025-01-01", "2025-12-31", dict(rev=33986, op=8923, intd=575, intx=255), None, {}),
           ("10-Q", "2026-10-29", "2026-01-01", "2026-09-30", dict(rev=27474, op=7143, intx=194), ("2025-01-01", "2025-09-30", dict(rev=25222, op=6905, intx=191)), {}))
check(mn(LIN.year("interest", "2025-12-31", 33986 * M)) == 255 and LIN.interest_line()[2], "Linde: its quarters give interest after interest earned only, so every period is on that and says so")

# Berkshire states no operating income: 108,535 before tax in 2024 has 52,799 of gains on its shares
BRK = book(("10-K", "2025-02-24", "2024-01-01", "2024-12-31", dict(revs=371433, pre=108535, gains=52799, int=5200), None, {}), ("10-K", "2026-03-02", "2025-01-01", "2025-12-31", dict(revs=371444, pre=92049, gains=39078, int=5069), None, {}))
check(BRK.basis() == "ebit_core" and mn(BRK.year(BRK.basis(), "2024-12-31", 371433 * M)) == 60936 and BRK.basis() in W.EBIT, "108,535 - 52,799 + 5,200 = 60,936, 16.4% of revenue")

# ---------------------------------------------------------------- the debt lines of one balance sheet
for name, lines, want in (
        ("AT&T 2025: the total without its leases", dict(paper=0, due=9011, leases=1382, whole=134718, later_l=127089, part_l=9011, whole_l=136100), (134718, False)),
        ("IBM 2025: only with finance leases; the current part stands on two lines", dict(leases=1153, later_l=54836, part_l=6424, whole_l=61259, later=54836, short=6424), (61260, True)),
        ("Chevron 2025: 10,918 due within a year in the notes and 977 on the balance sheet, which settles it (below)", dict(paper=4642, due=10918, leases=1445, later_l=39781, whole_l=39781, part=2345, bank=96, short=977), (None, False)),
        ("Occidental 2025", dict(leases=999, whole=21397, later_l=20623, part_l=1773, whole_l=22396), (21397, False)),
        ("CoreWeave 2025", dict(lease1=38, lease2=216, whole=21373, part=6708, later=14665, leases=254), (21373, False)),
        ("Stanley Black & Decker 2025", dict(whole=5258.1, part=554.8, later=4703.3, short=605.6), (5863.7, False)),
        ("one figure for all long-term debt and for what is due after a year", dict(whole=900, later=900, part=100), (None, False)),
        ("no line for long-term debt", dict(part=100, short=50), (None, False)),
        ("no line of debt at all is not nil", {}, (None, False))):
    out = L.debt_of({NAMES[k]: v * M for k, v in lines.items()})
    check((mn(out[0]), out[1]) == want and (out[0] is not None or out[2]), f"{name}: {out}")

# ---------------------------------------------------------------- the statement as the SEC shows it
PAGE = """<table class="report"><tr><th class="tl" colspan="1" rowspan="2"><div><strong>CONSOLIDATED BALANCE SHEETS - USD ($)<br> $ in Millions</strong></div></th><th class="th" colspan="2"><div>Dec. 31, 2025</div></th><th class="th"><div>Dec. 31, 2024</div></th></tr>
<tr class="re"><td class="pl"><a onclick="Show.showAR( this, 'defref_us-gaap_Assets', window );">Total assets</a></td><td class="nump">$ 1,000<span></span></td><td class="fn"><sup>[1]</sup></td><td class="nump">$ 900</td></tr>
<tr class="re"><td class="pl"><a onclick="Show.showAR( this, 'defref_x_Other', window );">Other</a></td><td class="num">(5)</td><td class="fn"></td><td class="text">&#160;</td></tr>
<tr><td class="fn">[1]</td><td>In 2025 there were 7 of them</td></tr></table>"""
sheet = L.sheet(PAGE)
check([c[1] for c in sheet["columns"] if c][0] == "2025-12-31" and sheet["rows"][0][:2] == ["Total assets", "us-gaap_Assets"] and sheet["rows"][0][2][0] == 1000 * M and sheet["rows"][1][2][0] == -5 * M and len(sheet["rows"]) == 2, f"a statement read by its lines, footnotes left out ({sheet})")
BRK_TITLE = "Consolidated Balance Sheets - USD ($)<br> € in Millions, £ in Millions, $ in Millions, ¥ in Billions"
check([L.sheet(PAGE.replace("CONSOLIDATED BALANCE SHEETS - USD ($)<br> $ in Millions", t))["rows"][0][2][0] for t in (BRK_TITLE, "X - USD ($)<br> $ in Thousands, shares in Millions", "X - USD ($)<br> shares in Millions", "X - EUR (€)<br> € in Millions")]
      == [1000 * M, 1e6, 1000.0, 1000 * M], "the scale of the dollars, not of Berkshire's yen or of the shares")
face = [("Total assets", 1000.0), ("Accounts payable", 100.0), ("Accrued liabilities", 60.0), ("Total current liabilities", 160.0), ("Deferred revenue", 40.0), ("Total liabilities", 200.0), ("Total equity", 800.0)]
check(L.debt_on_face(face) == (0.0, False), "the liabilities add up to their total without a line of debt: none (Palantir)")
check(L.debt_on_face([*face[:5], ("Total liabilities", 260.0), face[6]]) == (None, False), "60 are missing: unknown, not nil")
check(L.debt_on_face([*face[:5], ("Senior notes", 60.0), ("Total liabilities", 260.0), face[6]]) == (60.0, False), "the line that makes the total")
check(L.debt_on_face([*face[:5], ("Short-term debt", 10.0), ("Long-term debt and finance leases", 50.0), ("Total liabilities", 260.0), face[6]]) == (60.0, True), "with leases where a line says so")
check(L.debt_on_face([*face[:5], ("Repurchase agreements", 600.0), ("Total liabilities", 800.0), face[6]]) == (600.0, False), "a mortgage REIT borrows against its securities")
cat = [("Total assets", 80907.0), ("Short-term borrowings:", None), ("Accounts payable", 8260.0), ("Accrued expenses", 4013.0), ("Accrued wages, salaries and employee benefits", 2204.0), ("Customer advances", 1831.0), ("Dividends payable", 0.0),
       ("Other current liabilities", 2878.0), ("Long-term debt due within one year:", None), ("Total current liabilities", 30202.0), ("Liability for postemployment benefits", 5038.0), ("Other liabilities", 4536.0), ("Total liabilities", 65285.0),
       ("Total shareholders' equity", 15622.0), ("Machinery, Energy & Transportation", None), ("Short-term borrowings", 3.0), ("Long-term debt due within one year", 120.0), ("Long-term debt due after one year", 9479.0),
       ("Financial Products", None), ("Short-term borrowings", 4199.0), ("Long-term debt due within one year", 6694.0), ("Long-term debt due after one year", 16030.0)]
check(L.debt_on_face(cat) == (36525.0, False), "Caterpillar, September 2022: 9,602 of machinery and 26,923 of its finance arm, as 65,285 less the other liabilities")
brk = [("Total assets", 1000.0), ("Payable for purchases of Treasury Bills", 205.0), ("Total liabilities", 505.0), ("Total shareholders' equity", 495.0), ("Insurance", None), ("Liabilities:", None), ("Unpaid losses", 100.0), ("Payable for purchases of Treasury Bills", 204.0),
       ("Notes payable and other borrowings", 90.0), ("Railroad", None), ("Liabilities:", None), ("Accounts payable", 30.0), ("Notes payable and other borrowings", 80.0)]
check(L.debt_on_face(brk) == (170.0, False), "a line given for the group is not added again from its parts (Berkshire)")

# ---------------------------------------------------------------- what trim() keeps of the SEC's company facts
# a page saved to disk comes back from JSON after a restart: the same page as when it was read
one = book(("10-K", "2026-02-24", "2025-01-01", "2025-12-31", dict(revs=5700), None, {}))
one.cik = 1
with patch.object(L, "_paced", lambda url: PAGE), patch.object(C, "cached_disk", lambda _n, _t, run: json.loads(json.dumps(run()))), patch.object(L, "PAGES", {"any": re.compile("")}):
    again = L.Filed.page(one, one.own["2025-12-31"], "any")
check(again["columns"] == sheet["columns"] and all(isinstance(c, tuple) for c in again["columns"]) and again["rows"] == sheet["rows"], f"columns are keys: {again['columns']}")


def fact(v, end, start=None, accn="1", form="10-K", filed="2026-02-02"):
    return {"val": v, "end": end, "accn": accn, "form": form, "filed": filed} | ({"start": start} if start else {})


kept = L.trim({"facts": {"us-gaap": {NAMES["goods"]: {"units": {"USD": [fact(84679 * M, "2025-12-31")]}}, "InventoryWriteDown": {"units": {"USD": [fact(3 * M, "2025-12-31", "2025-01-01")]}},
                                     "NetIncomeLoss": {"units": {"USD": [fact(1 * M, "2025-12-31", "2025-01-01"), fact(9 * M, "2025-12-31", "2025-01-01", form="8-K"), fact(5 * M, "2009-12-31", "2009-01-01")]}}}}}, "2013-01-01")
check(kept["stock"] and kept["rows"][NAMES["goods"]] == [["", "2025-12-31", 84679 * M, "1"]] and [r[2] for r in kept["rows"]["NetIncomeLoss"]] == [1 * M], f"Boeing's inventory is kept and says that it has one; annual and quarterly reports of the years asked for only ({kept})")
VFC = book(("10-K", "2026-05-20", "2025-03-30", "2026-03-28", dict(rev=9600, ocf=700, works=115), None, dict(goods=1700)))
REIT = book(("10-K", "2026-02-24", "2025-01-01", "2025-12-31", dict(revs=5700, ocf=4000, works=132), None, dict(land=53414)))
check(mn(VFC.year("capex", "2026-03-28", 9600 * M)) == 115 and REIT.year("capex", "2025-12-31", 5700 * M) is None and mn(VFC.goods("2026-03-28")) == 1700, "V.F. Corporation's capital expenditure under another name; at a landlord that name leaves out the buildings bought: blank")

# V.F. sold Supreme on 1 October 2024. The quarter to June 2024, 1,907 as first filed, stands as 1,769 in the 10-Q of July 2025. The 10-Q of October 2024 led there: 4,527 - 2,758.
# So at the end of June 2025 no business had just left: the figures public then, from May, were without Supreme
HALF = book(("10-Q", "2024-08-07", "2024-03-31", "2024-06-29", dict(rev=1907), None, {}), ("10-Q", "2024-10-30", "2024-06-30", "2024-09-28", dict(rev=2758), ("2024-03-31", "2024-09-28", dict(rev=4527)), {}),
            ("10-Q", "2025-01-29", "2024-09-29", "2024-12-28", dict(rev=2834), ("2024-03-31", "2024-12-28", dict(rev=7361)), {}))
check([HALF.led_to("2024-06-29", day, v * M) for day, v in (("2025-05-22", 1769), ("2024-10-29", 1769), ("2025-05-22", 1600))] == [True, False, False], "from the day of that 10-Q, and only to the figure it leads to")
check(HALF.led_to("2024-09-28", "2025-05-22", 2758 * M) and not HALF.led_to("2024-09-28", "2025-05-22", 2500 * M), "a second quarter: 7,361 - 2,834 less the 1,769 before it")

# ---------------------------------------------------------------- EPS and share counts: a filer of 20-Fs, and one whose count has lost its scale
abroad = {"facts": {"ifrs-full": {"DilutedEarningsLossPerShare": {"units": {"TWD/shares": [fact(44.67, "2024-12-31", "2024-01-01", form="20-F")], "USD/shares": [fact(1.36, "2024-12-31", "2024-01-01", form="20-F")]}},
                                  "AdjustedWeightedAverageShares": {"units": {"shares": [fact(25929700000, "2024-12-31", "2024-01-01", form="20-F")]}}}}}
with patch.object(L.sec_events, "cik_for", lambda s: 1046179), patch.object(L.sec_events, "_get", lambda *_a, **_k: abroad), patch.object(C, "cached_disk", lambda _n, _t, run: run()):
    got = L.per_share_abroad("TSM", "TWD")
    check(got == {("2024-12-31", "annual"): (44.67, 25929700000, "2026-02-02")}, f"TSMC's 20-F, in the currency of its statements ({got})")
    yahoo = {"provider": "yfinance", "currency": "TWD", "annual": {"income": [{"period_ending": "2024-12-31", "net_income": 1158380.2 * M}]}, "interim": {"income": [{"period_ending": "2024-12-31", "net_income": 374680 * M}]}}
    full = R._with_shares("TSM", yahoo)
    check(R.flows("yfinance", full["annual"]["income"][0], {})["eps"] == 44.67 and full["interim"]["income"] == yahoo["interim"]["income"], "1,158,380 / 25,929.7 = 44.67 to the year, nothing to its last quarter")
f = R.flows("sec", {"total_revenue": 332238 * M, "net_income": 29764 * M, "net_income_to_noncontrolling_interest": 920 * M, "net_income_to_common": 28844 * M, "diluted_eps": 6.7, "basic_eps": 6.7, "weighted_ave_basic_shares_os": 4305e9}, {})
check((f["eps"], f["shares"]) == (6.7, 4305e6), f"Exxon 2025: 28,844 / 4,305 = 6.70; one count for both, given in thousands of millions ({f['eps']}, {f['shares']})")

# ---------------------------------------------------------------- third review: a part of the cost of sales, net income with the minority's out already, loans, EPS, Ford's debt
NAMES |= {"explore": "ExplorationExpense", "epsk": "IncomeLossFromContinuingOperationsPerDilutedShare", "cogs": "CostOfGoodsAndServicesSold"}
OXY = book(("10-K", "2024-02-14", "2023-01-01", "2023-12-31", dict(revs=28257, cogs=3116, explore=441), None, {}), pages={("2024-02-14", "income"): {"rows": [["Net sales", "", [28257 * M]], ["Oil and gas lease operating expense", "", [4677 * M]],
    ["Chemical and midstream cost of sales", "", [3116 * M]], ["Purchased commodities", "", [2009 * M]], ["Exploration expense", "", [441 * M]]]}})
own = {"part_cost": OXY.part_cost()}
f = R.flows("sec", {"total_revenue": 28257 * M, "total_cost_of_revenue": 3116 * M, "total_gross_profit": 25141 * M}, {}, own)
check(own["part_cost"][0] == "production" and f["gross"] is None and f["cogs"] is None and "bought for resale" in R.why_blank("gross_margin", {"now": f}),
      "Occidental 2023: 3,116 is what chemicals and midstream cost; lease operating 4,677, transport 1,481 and purchased commodities 2,009 stand beside it: no gross margin of 89%")
ford_income = {"rows": [["Total revenues (Note 4)", "", [184992 * M]], ["Cost of sales (Note 13)", "", [158434 * M]], ["Selling, administrative, and other expenses", "", [10287 * M]],
                        ["Ford Credit interest, operating, and other expenses", "", [11052 * M]], ["Total costs and expenses", "", [179773 * M]]]}
check(round(L.financing(ford_income), 4) == 0.0597 and L.financing({"rows": ford_income["rows"][:3]}) == 0.0 and L.financing({}) == 0.0, "Ford 2024: 11,052 of Ford Credit is 6.0% of 184,992")
FORD = book(("10-K", "2025-02-06", "2024-01-01", "2024-12-31", dict(rev=184992, cogs=158434), None, {}), pages={("2025-02-06", "income"): ford_income})
row = {"total_revenue": 184992 * M, "total_cost_of_revenue": 158434 * M, "total_gross_profit": 26558 * M}
f = R.flows("sec", row, {}, {"part_cost": FORD.part_cost()})
check(f["gross"] is None and f["cogs"] == 158434 * M and "finance arm" in R.why_blank("gross_margin", {"now": f}), "14.4% would leave the costs of Ford Credit out; against the inventory the cost of sales is right")
f = R.flows("sec", {"total_revenue": 64809 * M, "total_cost_of_revenue": 40199 * M, "total_gross_profit": 24610 * M}, {}, {"part_cost": ("finance", 1286 / 64809)})
check(f["gross"] == 24610 * M and "finance arm" in R.marked({"now": f, "bal": {}, "end": "2024-12-31"}, "operating_income")["gross_margin"], "Caterpillar 2024: 1,286 of its finance arm is 2.0% of revenue: shown, and said")
f = R.flows("sec", {"total_revenue": 156735 * M, "total_cost_of_revenue": -1 * M, "total_gross_profit": 156736 * M}, {})
check(f["gross"] is None and f["cogs"] is None, "General Motors 2022: a cost of -1 is what rounding leaves, no gross margin of 100%")

COPPER = book(("10-K", "2026-02-27", "2025-01-01", "2025-12-31", dict(rev=13420, cogs=5359.2, explore=52.8), None, {}), pages={("2026-02-27", "income"): {"rows": [["Net sales", "", [13420 * M]],
    ["Cost of sales (exclusive of items shown separately below)", "", [5359.2 * M]], ["Exploration", "", [52.8 * M]]]}})
f = R.flows("sec", {"total_revenue": 13420 * M, "total_cost_of_revenue": 5359.2 * M, "total_gross_profit": 8060.8 * M}, {}, {"part_cost": COPPER.part_cost()})
check(f["gross"] == 8060.8 * M and "without depreciation" in R.marked({"now": f, "bal": {}, "end": "2025-12-31"}, "operating_income")["gross_margin"], f"Southern Copper 2025 looks for ore too, and its cost of sales has production in it: 60.1%, marked ({COPPER.part_cost()})")
FREEPORT = book(("10-K", "2026-02-13", "2025-01-01", "2025-12-31", dict(revs=25915, explore=192), None, {}), pages={("2026-02-13", "income"): {"rows": [["Revenues", "", [25915 * M]], ["Production and delivery", "", [16374 * M]],
    ["Depreciation, depletion and amortization", "", [2244 * M]], ["Total cost of sales", "", [18618 * M]], ["Exploration Expense", "", [192 * M]]]}})
check(FREEPORT.part_cost() == (None, 0.0), "Freeport 2025: 18,618 is all of it")
paccar = {"rows": [["Revenues", "", [28444.8 * M]], ["Cost of sales and revenues", "", [22736.7 * M]], ["Interest and other borrowing expenses", "", [783 * M]], ["Depreciation and other expenses", "", [657.6 * M]],
                   ["Provision for losses on receivables", "", [124.5 * M]], ["Financial Services", "", [None]], ["Interest and other borrowing expenses", "", [783 * M]]]}
check(round(L.financing(paccar), 4) == 0.055, "Paccar 2025: 783 + 657.6 + 124.5 of its finance arm, each once, is 5.5% of 28,444.8")

wells = {"total_revenue": 82296 * M, "net_income": 19722 * M, "net_income_to_noncontrolling_interest": 243 * M, "net_income_to_common": 18606 * M}
check(R.flows("sec", wells, {}, {"ni": 19722 * M})["ni"] == 19722 * M, "Wells Fargo 2024: 19,722 is its shareholders' already; less the minority's 243 once more it was 19,479")
check(R.flows("sec", wells, {}, {"unread": True, "da": None})["ni"] is None, "without the filings which of the two it is cannot be told")
exxon = {"total_revenue": 332238 * M, "net_income": 29764 * M, "net_income_to_noncontrolling_interest": 920 * M, "net_income_to_common": 28844 * M}
check([R.flows("sec", exxon, {}, own)["ni"] for own in ({"ni": 28844 * M}, {"unread": True})] == [28844 * M] * 2, "Exxon 2025: 29,764 less the minority's 920, with the filings and without")

BANK = book(("10-K", "2026-02-24", "2025-01-01", "2025-12-31", dict(revs=83699, ni=21338), None, {}), pages={("2026-02-24", "balance"): {"columns": [(0, "2025-12-31")], "rows": [
    ["Loans held for sale", "", [9000 * M]], ["Total loans", "", [986167 * M]], ["Allowance for loan losses", "", [-13797 * M]], ["Net loans", "", [972370 * M]], ["Total assets", "", [2148631 * M]]]}})
check(BANK.loans("2025-12-31") == 972370 * M and BANK.loans("2024-12-31") is None, "Wells Fargo names its loans itself: 986,167 less the allowance of 13,797")
HALL = book(("10-K", "2026-02-06", "2025-01-01", "2025-12-31", dict(revs=22184, ni=1283, epsk=1.50), None, {}))
check(HALL.eps_kept("2025-12-31", 22184 * M, False) == 1.5 * M and HALL.eps_kept("2025-12-31", 20000 * M, False) is None, "Halliburton 2025 gives 1.50 from continuing operations, and no other diluted EPS")
hall = {"total_revenue": 22184 * M, "net_income": 1283 * M, "weighted_ave_diluted_shares_os": 855 * M}
check(R.flows("sec", hall, {}, {"eps_kept": 1.5})["eps"] == 1.5 and R.flows("sec", hall, {}, {"eps_kept": 1.9})["eps"] is None, "1,283 / 855 = 1.50: it is all of net income. One that is not stays out")
check(R.flows("sec", hall, {}, {"eps_kept": 1500000.0})["eps"] == 1.5 and R.flows("sec", hall | {"weighted_ave_diluted_shares_os": 855.0}, {}, {"eps_kept": 1500000.0})["eps"] is None,
      "its annual reports of 2022 to 2024 have it a million times too large in the SEC's data; without a whole share count to hold it against it stays out")
check(R.flows("sec", {"total_revenue": 9000 * M, "net_income": 1000 * M, "weighted_ave_diluted_shares_os": 500 * M}, {}, {"eps_kept": 1.98, "ni_sold": 10 * M})["eps"] is None, "nor where the filing alone names the business sold")
hall |= {"net_income_continuing": 1183 * M, "net_income_discontinued": 100 * M}
check(R.flows("sec", hall, {}, {"eps_kept": 1.5})["eps"] is None, "nor with a business sold in net income")

ford = [("Total assets", 285196.0), ("Payables", 24128.0), ("Other liabilities and deferred revenue", 27782.0), ("Total current liabilities", 106859.0), ("Other liabilities and deferred revenue", 28832.0), ("Deferred income taxes", 1074.0),
        ("Total liabilities", 240338.0), ("Total equity", 44858.0), ("Operating Segments | Ford Credit", None), ("Cash and cash equivalents", 9272.0), ("Total assets", 157534.0), ("Total debt payable within one year", 53193.0),
        ("Long-term Debt and Lease Obligation", 84675.0), ("Operating Segments | Company excluding Ford Credit", None), ("Total debt payable within one year", 1756.0), ("Long-term Debt and Lease Obligation", 18898.0)]
check(L.debt_on_face(ford) == (158522.0, True), f"Ford 2024: 53,193 + 84,675 + 1,756 + 18,898, what the other liabilities leave of 240,338 ({L.debt_on_face(ford)})")

check(R.flows("sec", {"total_revenue": 9000 * M, "net_income": 10 * M, "weighted_ave_diluted_shares_os": 500 * M}, {}, {"eps_kept": 0.50})["eps"] is None, "0.50 against 10 / 500 = 0.02 is not 0.0000005")


def owing(sheet, face, other=None):
    """debt() of a day whose balance sheet has these lines, by names and on its face; other: the lines of a filing before it."""
    page = {"columns": [(0, "2025-12-31")], "rows": [[n, t, [None if v is None else v * M]] for n, t, v in face]}
    before = [("10-Q", "2025-11-01", "2025-07-01", "2025-09-30", dict(rev=1), None, other)] if other else []
    got = book(*before, ("10-K", "2026-02-13", "2025-01-01", "2025-12-31", dict(rev=4), None, sheet), pages={("2026-02-13", "balance"): page}).debt("2025-12-31")
    return mn(got[0]), got[1]


NAMES |= {"conv": "ConvertibleLongTermNotesPayable", "both": "DebtLongtermAndShorttermCombinedAmount"}
cat = [("Total assets", "", 98585), ("Accounts payable", "", 34000), ("Long-term debt due within one year:", "", None), ("Total liabilities", "", 77330), ("Short-term borrowings", "", 5514), ("Machinery | Long-term debt due within one year", "", 35),
       ("Machinery | Long-term debt due after one year", "", 10678), ("Financial Products | Long-term debt due within one year", "", 7085), ("Financial Products | Long-term debt due after one year", "", 20018)]
check(owing({"short": 5514, "later": 30696}, cat, {"part": 7000})[0] == 43330, "Caterpillar 2025: 5,514 + 35 + 7,085 + 10,678 + 20,018, and not 36,210 without the part due within a year")
check(owing({"short": 5514, "later": 30696}, cat[:-1], {"part": 7000})[0] is None, "a balance sheet that does not add up leaves it open")
check("could not be read" in book(("10-Q", "2025-11-01", "2025-07-01", "2025-09-30", dict(rev=1), None, {"part": 7000}), ("10-K", "2026-02-13", "2025-01-01", "2025-12-31", dict(rev=4), None, {"short": 5514, "later": 30696}), pages={}).debt("2025-12-31")[2],
      "without its page it is said to be missing, not the filing's silence")
adobe = [("Total assets", "", 29000), ("Trade payables", "", 11000), ("Debt", "", 1597), ("Debt", "", 4766), ("Total liabilities", "", 17363)]
check(owing({"whole": 4766, "due": 1597}, adobe)[0] == 6363, "Adobe, August 2026: 1,597 + 4,766")
micro = [("Total assets", "", 20000), ("Accounts payable", "", 3000), ("Lines of credit and term loans, current", "", 2039.774), ("Lines of credit and term loans, non-current", "", 2016.374), ("Convertible notes", "", 4664.139), ("Total liabilities", "", 11720.287)]
check(owing({"conv": 4664.139, "both": 4056.148}, micro)[0] == 8720.287, "Super Micro, June 2026: 2,040 + 2,016 of loans beside 4,664 of notes")
adobe_leased = [("Total assets", "", 29000), ("Trade payables", "", 11000), ("Debt", "", 1597), ("Debt and finance leases", "", 4766), ("Total liabilities", "", 17363)]
check(owing({"whole": 4766, "leases": 600}, adobe, {"part": 5}) == (6363, False) and owing({"whole": 5800, "leases": 600}, adobe, {"part": 5}) == (6363, False)
      and owing({"whole": 5763, "leases": 600}, adobe_leased) == (5763, False) and owing({"whole": 5700, "leases": 600}, adobe_leased) == (6363, True),
      "finance leases are subtracted only when bundled on the face and reconciled to ex-lease debt")

# Balance sheets with totals under other names, subtotals under any name, or a line that names debt otherwise (in millions, each as filed)
TOTAL, OWES, BOTH, EQUITY = ("us-gaap_Assets", "us-gaap_Liabilities", "us-gaap_LiabilitiesAndStockholdersEquity", "us-gaap_StockholdersEquity")
WHOLE_EQUITY = EQUITY + "IncludingPortionAttributableToNoncontrollingInterest"
DUE = {"part": 1}                       # another filing names debt due within a year
NAMES |= {"secured": "SecuredDebt", "senior": "SeniorNotes"}
tesla = [("Total assets", TOTAL, 82338), ("Accounts payable", "", 15255), ("Accrued liabilities and other", "", 7142), ("Deferred revenue", "", 1747), ("Customer deposits", "", 1063), ("Current portion of debt and finance leases", "tsla_X", 1502),
         ("Total current liabilities", "", 26709), ("Debt and finance leases, net of current portion", "tsla_Y", 1597), ("Deferred revenue, net of current portion", "", 2804), ("Other long-term liabilities", "", 5330), ("Total liabilities", OWES, 36440)]
check(owing({"due": 1016, "whole": 1029, "leases": 1054}, tesla) == (2045, False), "Tesla 2022: 1,502 + 1,597 less 1,054 of finance leases is the 1,016 + 1,029 of its debt")
check(owing({"due": 1016, "whole": 1029}, tesla) == (3099, True), "without the leases it is marked as with them")
deere = [("Total Assets", TOTAL, 84114), ("Short-term borrowings", "us-gaap_DebtCurrent", 10919), ("Short-term securitization borrowings", "us-gaap_SecuredDebt", 4605), ("Payables to unconsolidated affiliates", "", 143),
         ("Accounts payable and accrued expenses", "", 12205), ("Deferred income taxes", "", 576), ("Long-term borrowings", "us-gaap_LongTermDebtNoncurrent", 32888), ("Retirement benefits and other liabilities", "", 4344), ("Total liabilities", OWES, 65680)]
check(owing({"due": 10919, "later": 32888, "secured": 4605}, deere)[0] == 48412, "Deere, October 2021: 10,919 + 4,605 + 32,888")
oreilly = [("Total assets", TOTAL, 16538.25), ("Liabilities and shareholders' deficit", "", None), ("Accounts payable", "", 7103.68), ("Other current liabilities", "", 1672.13), ("Total current liabilities", "", 8775.82), ("Long-term debt", "", 6016.90),
           ("Operating lease liabilities, less current portion", "", 2034.69), ("Deferred income taxes", "", 211.21), ("Other liabilities", "", 262.98), ("Shareholders' equity (deficit):", "", None), ("Common stock", "", 8.42), ("Retained deficit", "", -2328.82),
           ("Total shareholders' (deficit) equity", EQUITY, -763.35), ("Total liabilities and shareholders' deficit", BOTH, 16538.25)]
check(owing({"later": 6016.9}, oreilly, DUE) == (6016.9, False), "O'Reilly 2025: no line for all liabilities, and a heading that names the deficit before them")
targa = [("Total assets", TOTAL, 25218.4), ("Accounts payable", "", 2776.7), ("Current debt obligations", "trgp_X", 770.1), ("Total current liabilities", "", 3546.8), ("Long-term debt", "", 16662.4), ("Deferred income taxes, net", "", 1393.5), ("Other long-term liabilities", "", 417.5),
         ("Targa Resources Corp. stockholders' equity:", "", None), ("Total Targa Resources Corp. stockholders' equity", EQUITY, 3067.9), ("Noncontrolling interests", "", 130.3), ("Total owners' equity", WHOLE_EQUITY, 3198.2), ("Total liabilities and owners' equity", BOTH, 25218.4)]
check(owing({"later": 16662.4}, targa, DUE)[0] == 17432.5, "Targa 2025: 770.1 + 16,662.4; the equity of all owners, not that of the company alone")
carey = [("Total assets", TOTAL, 17990.23), ("Senior unsecured notes, net", "", 6950.26), ("Unsecured term loans, net", "", 1196.37), ("Unsecured revolving credit facility", "", 435.42), ("Non-recourse mortgages, net", "", 140.65), ("Debt, net", "", 8722.69),
         ("Accounts payable, accrued expenses and other liabilities", "", 670.04), ("Below-market rent intangible liabilities, net", "", 104.06), ("Deferred income taxes", "", 151.82), ("Dividends payable", "", 207.49), ("Total liabilities", OWES, 9856.09)]
check(owing({"debt": 8722.69}, carey, DUE)[0] == 8722.69 and round(L.debt_on_face([(n, v) for n, _, v in carey])[0], 1) == 8722.7, "W. P. Carey 2025: the sum of its four lines is no fifth one")
paychex = [("Total assets", TOTAL, 9635.2), ("Accounts payable", "", 1014.5), ("Short-term borrowings", "", 8.7), ("Deferred revenue", "", 38.4), ("Other current liabilities", "", 388.4), ("Current liabilities before client fund obligations", "", 1450.0),
           ("Client fund obligations", "", 3819.2), ("Total current liabilities", "", 5269.2), ("Long-term borrowings, net of debt issuance costs", "", 797.7), ("Other long-term liabilities", "", 483.1), ("Total liabilities", OWES, 6550.0)]
check(round(L.debt_on_face([(n, v) for n, _, v in paychex])[0], 1) == 806.4, "Paychex, May 2022: a sum in the middle that does not say so, with a line of debt in it")
segment = [(n.replace("Total assets", "Segment assets").replace("Total liabilities", "SPC liabilities in consolidated statement"), {"Total assets": TOTAL, "Total liabilities": OWES}.get(n, t), v) for n, t, v in cat]
check(owing({"short": 5514, "later": 30696}, segment, {"part": 7000})[0] == 43330, "Caterpillar 2022 calls its totals Segment assets and SPC liabilities")
space = [("Total assets", TOTAL, 12167.46), ("Notes payable, net", "us-gaap_OtherNotesPayable", 1288.56), ("Unsecured term loans, net", "", 2340.12), ("Unsecured senior notes, net", "", 2757.79), ("Revolving lines of credit", "us-gaap_LineOfCredit", 945.0), ("Operating lease liabilities", "", 229.03),
         ("Cash distributions in unconsolidated real estate ventures", "", 67.35), ("Accounts payable and accrued expenses", "", 171.68), ("Other liabilities", "", 289.65), ("Total liabilities", OWES, 8089.18)]
check(round(owing({"senior": 2757.79}, space)[0], 1) == 7331.5, "Extra Space 2022: with 945 of revolving lines of credit")
check(round(owing({"senior": 2757.79}, [(n.replace("Revolving lines of credit", "Drawn from banks"), t, v) for n, t, v in space])[0], 1) == 7331.5, "the taxonomy's name tells a line of debt whose label does not")
textron = [("Total assets", TOTAL, 16856), ("Liabilities", "", None), ("Total liabilities", OWES, 9869), ("Total shareholders' equity", EQUITY, 6987), ("Manufacturing group", "", None), ("Liabilities", "", None), ("Current portion of long-term debt", "", 357), ("Accounts payable", "", 1023),
           ("Other current liabilities", "", 2998), ("Total current liabilities", "", 4378), ("Other liabilities", "", 1904), ("Long-term debt", "", 3169), ("Debt", "", 3526), ("Total liabilities", OWES, 9451), ("Finance group", "", None), ("Liabilities", "", None), ("Other liabilities", "", 70), ("Debt", "", 348), ("Total liabilities", OWES, 418)]
check(owing({}, textron)[0] == 3874, "Textron 2023: 3,526 of its manufacturing group, once, and 348 of its finance group")
gatx = [("Total assets", TOTAL, 10072.0), ("Accounts Payable and Accrued Expenses", "", 202.2), ("Debt", "", None), ("Commercial paper and borrowings under bank credit facilities", "", 17.3), ("Recourse", "", 6431.5), ("Debt, Long-term and Short-term, Combined Amount", "", 6448.8),
        ("Operating Lease, Liability", "", 257.9), ("Deferred Income Taxes", "", 1031.5), ("Other Liabilities", "", 102.0), ("Total liabilities", OWES, 8042.4)]
check(L.debt_on_face([(n, v) for n, _, v in gatx])[0] == 6448.8, "GATX 2022: what makes the sum of its debt is debt, also 6,431.5 named Recourse")
humana = [("Total assets", TOTAL, 25413), ("Benefits payable", "", 4862), ("Trade accounts payable and accrued expenses", "", 3067), ("Book overdraft", "us-gaap_OtherShortTermBorrowings", 171), ("Unearned revenues", "", 283), ("Short-term debt", "us-gaap_ShortTermBorrowings", 1694),
          ("Total current liabilities", "", 10077), ("Long-term debt", "us-gaap_LongTermDebtNoncurrent", 4375), ("Future policy benefits payable", "", 219), ("Other long-term liabilities", "", 581), ("Total liabilities", OWES, 15252)]
check(owing({"short": 1694, "later": 4375}, humana, DUE)[0] == 6069, "Humana 2018: a book overdraft is no debt")
parts = lambda a, b: [("Machinery, Energy & Transportation", "", a), ("Financial Products", "", b)]
older = [("Total assets", TOTAL, 78453), ("Short-term borrowings:", "", None), *parts(5, 5161), ("Accounts payable", "", 5957), ("Other current liabilities", "", 9288), ("Long-term debt due within one year:", "", None), *parts(16, 6194), ("Total current liabilities", "", 26621),
         ("Long-term debt due after one year:", "", None), *parts(9141, 17140), ("Liability for postemployment benefits", "", 6599), ("Other liabilities", "", 4323), ("Total liabilities", OWES, 63824)]
check(owing({"short": 5166, "later": 26281}, older, DUE)[0] == 37657, "Caterpillar 2019: 5,166 + 6,210 + 26,281, the parts under each heading")
check("could not be told" in L.Filed.debt(book(("10-K", "2026-02-13", "2025-01-01", "2025-12-31", dict(rev=4), None, {}), pages={("2026-02-13", "balance"): {"columns": [(0, "2025-12-31")], "rows": [["Total assets", TOTAL, [44336 * M]], ["Term notes", "", [10647 * M]], ["Total liabilities", OWES, [25072 * M]]]}}), "2025-12-31")[2],
      "Paccar: its balance sheet does name debt")

# ---------------------------------------------------------------- Yahoo's depreciation of a quarter against that of the year
def yahoo_set(year, quarters, line="reconciled_depreciation"):
    ends = ["2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"][-len(quarters):]
    return {"provider": "yfinance", "standard": "IFRS", "annual": {"income": [{"period_ending": year[0], "total_revenue": 100.0, line: year[1]}], "cash": [], "balance": []},
            "interim": {"income": [{"period_ending": e, "total_revenue": 100.0, "total_operating_income_as_reported": 40.0, line: v} for e, v in zip(ends, quarters)], "cash": [], "balance": []}}


ali = R.Statements(yahoo_set(("2026-03-31", 47118.0), [826.0, 841.0, 2605.0, 665.0, 656.0]))
check([ali.quarter(e)["da"] for e in sorted(ali.quarters["income"])] == [None] * 5 and ali.year("2026-09-30").get("da") is None and "only a part of it" in R.why_blank("ebitda_margin", {"now": ali.year("2026-09-30")}),
      "Alibaba: 4,767 over four quarters is the amortization of the income statement, the year to March 2026 has 47,118")
novo = R.Statements(yahoo_set(("2025-12-31", 14666.0), [7757.0, -1754.0, 3536.0, 10304.0, 14372.0]))
check([novo.quarter(e)["da"] for e in sorted(novo.quarters["income"])] == [None, None, 3536.0, None, None] and novo.year("2025-12-31")["da"] == 14666.0, "Novo Nordisk: 14,666 without write-downs less 16,420 with them is no last quarter")
tsm = R.Statements(yahoo_set(("2025-12-31", 688096.0), [162787.0, 162112.0, 165450.0, 198538.0, 220204.0]))
check(tsm.year("2026-09-30")["da"] == 162112.0 + 165450.0 + 198538.0 + 220204.0, "TSMC's quarters go with its year")

check(R.column({}, {}, {"ni": 4226.0}, {"equity": -3270.0, "assets": 135000.0}, {"equity": 3325.0, "assets": 135161.0})["roe"] == R.NM, "AbbVie 2025: average equity of 27 beside assets of 135,000: a return of 15,367% says nothing")
check(R.why_blank("eps", {"no_year": True}).startswith("The filings do not make up twelve months"), "FedEx after its change of year end")

# ---------------------------------------------------------------- a source that does not answer, one that has no figures
with patch.object(L.sec_events, "cik_for", lambda s: None):
    check(L.load("XX") is None, "no company of the SEC")


def refuse(*_a, **_k):
    raise C.CompositeError("SEC EDGAR did not answer", kind="upstream")


st = type("S", (), {"provider": "sec", "standard": "US GAAP"})()
said = []
with patch.object(L, "load", refuse), patch.object(C, "partial_from", lambda e, what: said.append(what)):
    check(R._filings("XX", st) is None and said == ["SEC EDGAR filed figures"] and st.unread, "without the filings the standard statements stand alone, and it is said")
check(dt.date.fromisoformat(max(AMD.own)) == dt.date(2026, 9, 26), "the newest balance sheet")

# ---------------------------------------------------------------- Fail-closed face-first debt engine: 15 non-bank truth-table cases & fail-closed boundaries
NAMES |= {"liab": "Liabilities", "eq": "StockholdersEquity", "cap_l": "CapitalLeaseObligations"}


def truth_debt(day, filed_on, face, sheet=None, want_scale=True):
    """Build a single-filing Filed with a real balance-sheet face (in USD millions) and return (debt_M, leased, why)."""
    page = {"columns": [(0, day)], "rows": [[n, t, [None if v is None else v * M]] for n, t, v in face]}
    bs = dict(sheet or {})
    if want_scale:
        tl = next((v for n, t, v in face if t == OWES and v is not None), None)
        if tl is not None:
            bs.setdefault("liab", tl)
    f = book(("10-K", filed_on, f"{int(day[:4]) - 1}-01-01", day, dict(rev=100), None, bs), pages={(filed_on, "balance"): page})
    d, leased, why = f.debt(day)
    return (None if d is None else round(d / M, 2)), leased, why


# 1. HST FY25: 3986 + 996 + 95 = 5077 (footnote LongTermDebt=1274 ignored)
hst = [("Total assets", TOTAL, 13000), ("Senior notes", "", 3986), ("Credit facility", "", 996), ("Mortgage and other debt", "", 95),
       ("Total debt", "us-gaap_DebtLongtermAndShorttermCombinedAmount", 5077), ("Lease liabilities", "us-gaap_OperatingLeaseLiability", 563),
       ("Accounts payable and accrued expenses", "", 677), ("Total liabilities", OWES, 6317)]
check(truth_debt("2025-12-31", "2026-02-25", hst, {"whole": 1274})[:2] == (5077.0, False), "HST FY25: 5,077M, not footnote 1,274M")

# 2. PHM FY25: 532.34 + 1631.10 = 2163.44 (book overdrafts in AP & op leases excluded; footnote LongTermDebt=43.90 ignored)
phm = [("Total assets", TOTAL, 18048.42), ("Accounts payable", "", 640.00), ("Book overdrafts", "us-gaap_BankOverdrafts", 78.61),
       ("Operating lease liabilities", "us-gaap_OperatingLeaseLiability", 133.24), ("Accrued and other liabilities", "", 2047.69),
       ("Financial Services debt", "phm_FinancialServicesDebt", 532.34), ("Notes payable", "us-gaap_NotesPayable", 1631.10),
       ("Total liabilities", OWES, 5062.98)]
check(truth_debt("2025-12-31", "2026-02-04", phm, {"whole": 43.90})[:2] == (2163.44, False), "PHM FY25: 2,163.44M, not footnote 43.90M")

# 3. AAL FY25: no Total liabilities line (Current 20686 + Noncurrent 46529 = 67215), fuel financing on DebtInstrumentAxis, fin leases 727 cleanly subtracted
aal = [("Total assets", TOTAL, 63488), ("Current maturities of long-term debt and finance leases", "us-gaap_LongTermDebtAndCapitalLeaseObligationsCurrent", 3753),
       ("Accounts payable and accrued", "", 15000), ("Operating lease liabilities, current", "us-gaap_OperatingLeaseLiabilityCurrent", 1933),
       ("Total current liabilities", "us-gaap_LiabilitiesCurrent", 20686),
       ("Long-term debt and finance leases, net of current maturities", "us-gaap_LongTermDebtAndCapitalLeaseObligations", 25254),
       ("Operating lease liabilities", "us-gaap_OperatingLeaseLiabilityNoncurrent", 5030), ("Other noncurrent liabilities", "", 15331),
       ("Total noncurrent liabilities", "us-gaap_LiabilitiesNoncurrent", 46529), ("Total stockholders' deficit", EQUITY, -3727),
       ("Total liabilities and stockholders' equity", BOTH, 63488),
       ("Fuel Financing | Short-term borrowings", "us-gaap_DebtInstrumentAxis", None), ("Fuel financing", "us-gaap_OtherShortTermBorrowings", 914)]
check(truth_debt("2025-12-31", "2026-02-18", aal, {"part": 3641, "later": 24639, "leases": 727, "liab": 67215})[:2] == (29194.0, False),
      "AAL FY25: 3,753 + 25,254 + 914 - 727 = 29,194M")

# 4. KMX FY26: includes $15.8B non-recourse notes payable
kmx = [("Total assets", TOTAL, 26367.91), ("Current portion of long-term debt", "us-gaap_LongTermDebtCurrent", 217.32),
       ("Current portion of non-recourse notes payable", "us-gaap_SecuredDebtCurrent", 544.65),
       ("Accounts payable and accrued", "", 1934.49), ("Operating lease liabilities", "us-gaap_OperatingLeaseLiability", 522.04),
       ("Long-term debt, excluding current portion", "us-gaap_LongTermDebtNoncurrent", 2006.22),
       ("Non-recourse notes payable, excluding current portion", "us-gaap_SecuredDebt", 15254.33),
       ("Total liabilities", OWES, 20479.05)]
check(truth_debt("2026-02-28", "2026-04-15", kmx, {"whole": 2223.54})[:2] == (18022.52, False), "KMX FY26: 18,022.52M including non-recourse notes")

# 5. VNO FY25: includes $4.92B mortgages payable (footnote LongTermDebt=2264.96 ignored)
vno = [("Total assets", TOTAL, 14703.32), ("Mortgages payable, net", "us-gaap_SecuredDebt", 4920.67),
       ("Senior unsecured notes, net", "us-gaap_SeniorNotes", 747.20), ("Unsecured term loan, net", "us-gaap_UnsecuredDebt", 797.34),
       ("Unsecured revolving credit facilities", "us-gaap_LineOfCredit", 720.42), ("Operating lease liabilities", "us-gaap_OperatingLeaseLiability", 699.64),
       ("Other liabilities", "", 831.33), ("Total liabilities", OWES, 8716.59)]
check(truth_debt("2025-12-31", "2026-02-09", vno, {"whole": 2264.96})[:2] == (7185.63, False), "VNO FY25: 7,185.63M including mortgages")

# 6. SLG FY25: trust preferred debentures 100M included; CMBS ServicingLiability & standalone leases excluded
slg = [("Total assets", TOTAL, 10400.68), ("Mortgages and other loans payable, net", "us-gaap_SecuredDebt", 2146.05),
       ("Revolving credit facility, net", "us-gaap_LineOfCredit", 637.80), ("Unsecured term loans, net", "us-gaap_UnsecuredDebt", 1147.59),
       ("Unsecured notes, net", "us-gaap_SeniorNotes", 0.0), ("Junior subordinated deferrable interest debentures held by trusts that issued trust preferred securities", "us-gaap_JuniorSubordinatedDebentureOwedToUnconsolidatedSubsidiaryTrust", 100.00),
       ("Senior obligations of consolidated securitization vehicles", "us-gaap_ServicingLiability", 1023.88),
       ("Finance lease liabilities", "us-gaap_FinanceLeaseLiability", 108.18), ("Operating lease liabilities", "us-gaap_OperatingLeaseLiability", 805.19),
       ("Accounts payable and accrued expenses", "", 760.83), ("Total liabilities", OWES, 6729.52)]
check(truth_debt("2025-12-31", "2026-02-17", slg)[:2] == (4031.44, False), "SLG FY25: 4,031.44M with trust preferred debentures, excluding CMBS & leases")

# 7. KIM FY25: notes + mortgages, co-registrant OP balance sheet under dei_LegalEntityAxis truncated
kim = [("Total assets", TOTAL, 19512.21), ("Notes payable, net", "us-gaap_SeniorNotes", 7718.73), ("Mortgages payable, net", "us-gaap_SecuredDebt", 467.20),
       ("Operating lease liabilities", "us-gaap_OperatingLeaseLiability", 120.08), ("Other liabilities", "", 814.36), ("Total liabilities", OWES, 9120.37),
       ("Total equity", EQUITY, 10391.84), ("Total liabilities and equity", BOTH, 19512.21),
       ("Kimco Realty OP, LLC [Member]", "dei_LegalEntityAxis", None), ("Notes payable, net", "us-gaap_SeniorNotes", 7718.73), ("Mortgages payable, net", "us-gaap_SecuredDebt", 467.20)]
check(truth_debt("2025-12-31", "2026-02-20", kim, {"whole": 7718.70})[:2] == (8185.93, False), "KIM FY25: 8,185.93M, OP co-registrant excluded")

# 8. BXP FY25 & FY21: fin leases separate; FY21 footnote LongTermDebt=3300 ignored
bxp25 = [("Total assets", TOTAL, 23621.11), ("Mortgage notes payable, net", "", 4280.07), ("Unsecured senior notes, net", "", 9806.10),
         ("Unsecured exchangeable senior notes, net", "", 976.26), ("Unsecured line of credit", "", 0.0), ("Unsecured term loans, net", "", 797.05),
         ("Commercial paper", "", 750.00), ("Finance lease liabilities", "us-gaap_FinanceLeaseLiability", 360.04), ("Other liabilities", "", 1504.40),
         ("Total liabilities", OWES, 18473.92)]
bxp21 = [("Total assets", TOTAL, 20156.48), ("Mortgage notes payable, net", "", 3267.914), ("Unsecured senior notes, net", "", 9483.693),
         ("Unsecured line of credit", "", 145.00), ("Unsecured term loan", "", 0.0), ("Finance lease liabilities", "us-gaap_FinanceLeaseLiability", 244.42),
         ("Other liabilities", "", 1181.433), ("Total liabilities", OWES, 14322.46)]
check(truth_debt("2025-12-31", "2026-02-27", bxp25)[:2] == (16609.48, False) and truth_debt("2021-12-31", "2022-02-25", bxp21, {"whole": 3300})[:2] == (12896.61, False),
      "BXP FY25 (16,609.48M) & FY21 (12,896.61M, not 3,300M)")

# 9. EQIX FY25 & FY24: both mortgages/loans and senior notes included; standalone fin leases excluded
eqix25 = [("Total assets", TOTAL, 40119), ("Current portion of mortgage and loans payable", "", 17), ("Current portion of senior notes", "", 1299),
          ("Mortgage and loans payable", "", 686), ("Senior notes", "", 16910), ("Finance lease liabilities", "us-gaap_FinanceLeaseLiability", 2355),
          ("Other liabilities", "", 4696), ("Total liabilities", OWES, 25963)]
eqix24 = [("Total assets", TOTAL, 35061), ("Current portion of mortgage and loans payable", "", 5), ("Current portion of senior notes", "", 1199),
          ("Mortgage and loans payable", "", 644), ("Senior notes", "", 13363), ("Finance lease liabilities", "us-gaap_FinanceLeaseLiability", 2275),
          ("Other liabilities", "", 4047), ("Total liabilities", OWES, 21533)]
check(truth_debt("2025-12-31", "2026-02-11", eqix25, {"whole": 18209})[:2] == (18912.0, False) and truth_debt("2024-12-31", "2025-02-12", eqix24, {"whole": 1843})[:2] == (15211.0, False),
      "EQIX FY25 (18,912M) & FY24 (15,211M)")

# 10. TSLA FY25 & FY17: fin leases & pre-ASC-842 CapitalLeaseObligations cleanly subtracted when reconciled
tsla25 = [("Total assets", TOTAL, 130000), ("Current portion of debt and finance leases", "tsla_Curr", 1640),
          ("Debt and finance leases, net of current portion", "tsla_LT", 6736), ("Other liabilities", "", 39487), ("Total liabilities", OWES, 47863)]
tsla17 = [("Total assets", TOTAL, 28655.37), ("Current portion of long-term debt and capital leases", "tsla_Curr17", 796.55),
          ("Long-term debt and capital leases, net of current portion", "tsla_LT17", 9415.70),
          ("Convertible senior notes issued to related parties", "", 2.52), ("Other liabilities", "", 14103.26), ("Total liabilities", OWES, 24418.13),
          ("Total equity", EQUITY, 4237.24), ("Total liabilities and equity", BOTH, 28655.37),
          ("Solar Bonds | Related Party", "us-gaap_DebtInstrumentAxis", None), ("Solar bonds issued to related parties, current", "", 100.00),
          ("Solar bonds issued to related parties, noncurrent", "", 0.10)]
check(truth_debt("2025-12-31", "2026-01-29", tsla25, {"due": 1569, "whole": 6584, "leases": 223})[:2] == (8153.0, False)
      and truth_debt("2017-12-31", "2018-02-23", tsla17, {"due": 799.85, "whole": 8828.99, "cap_l": 686.03})[:2] == (9628.84, False),
      "TSLA FY25 (8,153M) & FY17 (9,628.84M with CapitalLeaseObligations subtracted)")

# 11. AMAT FY26: ST 1299 + LT 5233 = 6532 (footnote LongTermDebtCurrent=1200 not double-counted)
amat = [("Total assets", TOTAL, 45400), ("Short-term debt", "us-gaap_ShortTermBorrowings", 1299), ("Long-term debt", "us-gaap_LongTermDebtNoncurrent", 5233),
        ("Other liabilities", "", 12762), ("Total liabilities", OWES, 19294)]
check(truth_debt("2026-10-25", "2026-12-11", amat, {"short": 1299, "part": 1200, "later": 5233})[:2] == (6532.0, False), "AMAT FY26: 6,532M, not 7,732M")

# 12. ADI FY26: no Total liabilities line (Curr 3648.61 + Noncurr 13969.40 = 17618.01), STBorrowings=1680.59 not double-counted
adi = [("Total assets", TOTAL, 51526.68), ("Debt, current", "us-gaap_LongTermDebtCurrent", 1343.02), ("Commercial paper notes", "us-gaap_CommercialPaper", 340.38),
       ("Other current liabilities", "", 1965.21), ("Total current liabilities", "us-gaap_LiabilitiesCurrent", 3648.61),
       ("Long-term debt", "us-gaap_LongTermDebtNoncurrent", 9743.89), ("Other noncurrent liabilities", "", 4225.51),
       ("Total noncurrent liabilities", "us-gaap_LiabilitiesNoncurrent", 13969.40), ("Total equity", EQUITY, 33908.67), ("Total liabilities and equity", BOTH, 51526.68)]
check(truth_debt("2026-10-31", "2026-11-24", adi, {"short": 1680.59, "part": 1343.02, "later": 9743.89, "liab": 17618.01})[:2] == (11427.29, False),
      "ADI FY26: 11,427.29M, not 12,767.50M")

# 13. STWD FY25 & FY24: repo/secured + securitized/CLO + senior notes; CMBS VIE liabilities excluded
stwd25 = [("Total assets", TOTAL, 62489.37), ("Secured financing agreements, net", "us-gaap_SecuredDebt", 12678.95),
          ("Securitized financing, net", "us-gaap_CollateralizedFinancings", 5131.45), ("Unsecured senior notes, net", "us-gaap_SeniorNotes", 4283.84),
          ("VIE liabilities, at fair value", "", 32803.81), ("Accounts payable and other", "", 795.80), ("Total liabilities", OWES, 55693.85)]
stwd24 = [("Total assets", TOTAL, 61800.14), ("Secured financing agreements, net", "us-gaap_SecuredDebt", 11151.56),
          ("Collateralized loan obligations and SASB, net", "us-gaap_CollateralizedFinancings", 3196.43), ("Unsecured senior notes, net", "us-gaap_SeniorNotes", 2994.68),
          ("VIE liabilities, at fair value", "", 37000.00), ("Accounts payable and other", "", 1020.36), ("Total liabilities", OWES, 55363.03)]
check(truth_debt("2025-12-31", "2026-02-25", stwd25)[:2] == (22094.24, False) and truth_debt("2024-12-31", "2025-02-27", stwd24)[:2] == (17342.67, False),
      "STWD FY25 (22,094.24M) & FY24 (17,342.67M with CLOs, excluding CMBS VIEs)")

# 14. CAT FY25: segment debt tagged with capital lease obligations, no separate lease disclosure -> flagged leased=True
cat25 = [("Total assets", TOTAL, 98585), ("Short-term borrowings", "us-gaap_ShortTermBorrowings", 5514), ("Other liabilities", "", 33937),
         ("Total liabilities", OWES, 77267), ("Total equity", EQUITY, 21318), ("Total liabilities and equity", BOTH, 98585),
         ("Machinery | Long-term debt due within one year", "us-gaap_LongTermDebtAndCapitalLeaseObligationsCurrent", 35),
         ("Machinery | Long-term debt due after one year", "us-gaap_LongTermDebtAndCapitalLeaseObligations", 10678),
         ("Financial Products | Long-term debt due within one year", "us-gaap_LongTermDebtAndCapitalLeaseObligationsCurrent", 7085),
         ("Financial Products | Long-term debt due after one year", "us-gaap_LongTermDebtAndCapitalLeaseObligations", 20018)]
check(truth_debt("2025-12-31", "2026-02-13", cat25)[:2] == (43330.0, True), "CAT FY25: 43,330M flagged leased=True")

# 15. AAPL FY26: clean control case
aapl26 = [("Total assets", TOTAL, 404548), ("Commercial paper", "us-gaap_CommercialPaper", 1997), ("Term debt, current", "us-gaap_LongTermDebtCurrent", 9906),
          ("Term debt, noncurrent", "us-gaap_LongTermDebtNoncurrent", 68208), ("Other liabilities", "", 212344), ("Total liabilities", OWES, 292455)]
check(truth_debt("2026-09-26", "2026-11-03", aapl26, {"paper": 1997, "part": 9906, "later": 68208})[:2] == (80111.0, False), "AAPL FY26: 80,111M control case")

# Fail-closed boundaries: missing page, missing column, scale mismatch, unreconciled control total, consolidated-entity duplicate axis
no_page = book(("10-K", "2026-02-25", "2025-01-01", "2025-12-31", dict(rev=100), None, {"whole": 5000, "liab": 6000}), pages={})
check(no_page.debt("2025-12-31")[0] is None and "could not be read" in no_page.debt("2025-12-31")[2], "missing balance-sheet page fails closed (no XBRL fallback)")
wrong_col = book(("10-K", "2026-02-25", "2025-01-01", "2025-12-31", dict(rev=100), None, {"whole": 5000, "liab": 6000}),
                 pages={("2026-02-25", "balance"): {"columns": [(0, "2024-12-31")], "rows": [[n, t, [v * M]] for n, t, v in aapl26]}})
check(wrong_col.debt("2025-12-31")[0] is None and "column for that day" in wrong_col.debt("2025-12-31")[2], "missing target period column fails closed")
bad_scale = truth_debt("2026-09-26", "2026-11-03", aapl26, {"liab": 292455 * 1000}, want_scale=False)
check(bad_scale[0] is None and "scale" in bad_scale[2], f"scale mismatch vs XBRL Liabilities fails closed ({bad_scale})")
bad_ctrl = truth_debt("2026-09-26", "2026-11-03", [("Total assets", TOTAL, 404548), ("Term debt", "", 80111), ("Other liabilities", "", 100000), ("Total liabilities", OWES, 292455)])
check(bad_ctrl[0] is None and "could not be told" in bad_ctrl[2], f"unreconciled control total fails closed ({bad_ctrl})")
dup_ent = [*aapl26, ("Total equity", EQUITY, 112093), ("Total liabilities and equity", BOTH, 404548),
           ("Consolidated Subsidiaries [Member]", "srt_ConsolidatedEntitiesAxis", None), ("Term debt", "", 50000)]
check(truth_debt("2026-09-26", "2026-11-03", dup_ent)[:2] == (80111.0, False), "srt_ConsolidatedEntitiesAxis duplicate debt is truncated")
# Regression: Nonredeemable NCI inside Total equity must not be double-subtracted (WMT), and standalone "Total lease liabilities" is not stripped (HST FY22)
wmt26 = [("Total assets", TOTAL, 284668), ("Short-term borrowings", "us-gaap_ShortTermBorrowings", 6596), ("Accounts payable", "", 63061),
         ("Accrued liabilities", "", 31187), ("Accrued income taxes", "", 596), ("Long-term debt due within one year", "us-gaap_LongTermDebtCurrent", 3542),
         ("Operating lease obligations due within one year", "us-gaap_OperatingLeaseLiabilityCurrent", 1631),
         ("Finance lease obligations due within one year", "us-gaap_FinanceLeaseLiabilityCurrent", 856),
         ("Total current liabilities", "us-gaap_LiabilitiesCurrent", 107469), ("Long-term debt", "us-gaap_LongTermDebtNoncurrent", 34624),
         ("Long-term operating lease obligations", "us-gaap_OperatingLeaseLiabilityNoncurrent", 13941),
         ("Long-term finance lease obligations", "us-gaap_FinanceLeaseLiabilityNoncurrent", 5905),
         ("Deferred income taxes and other", "", 16549), ("Redeemable noncontrolling interest", "", 293),
         ("Shareholders' equity:", "", None), ("Total Walmart shareholders' equity", EQUITY, 99617),
         ("Nonredeemable noncontrolling interest", "", 6270), ("Total shareholders' equity", WHOLE_EQUITY, 105887),
         ("Total liabilities, redeemable noncontrolling interest, and equity", BOTH, 284668)]
check(truth_debt("2026-01-31", "2026-03-19", wmt26)[:2] == (44762.0, False), "WMT FY26: Nonredeemable NCI is not double-subtracted (44,762M)")
hst22 = [("Total assets", TOTAL, 12269), ("Senior notes", "", 3115), ("Credit facility", "", 994), ("Mortgage and other debt", "", 106),
         ("Total debt", "", 4215), ("Total lease liabilities", "us-gaap_OperatingLeaseLiability", 568), ("Accounts payable", "", 372),
         ("Due to managers", "", 67), ("Other", "", 168), ("Total liabilities", OWES, 5390)]
check(truth_debt("2022-12-31", "2023-02-22", hst22)[:2] == (4215.0, False), "HST FY22: standalone Total lease liabilities is preserved for control total (4,215M)")
# Review R1 S1: DAL FY25 Fuel card obligation (ShortTermNonBankLoansAndNotesPayable=1,100M) + bundled debt & fin leases (1,605 + 12,507) - fin leases (805) = 14,407M
NAMES |= {"nonbank": "ShortTermNonBankLoansAndNotesPayable", "other_st": "OtherShortTermBorrowings"}
dal25 = [("Total assets", TOTAL, 81317), ("Current maturities of debt and finance leases", "us-gaap_LongTermDebtAndCapitalLeaseObligationsCurrent", 1605),
         ("Current maturities of operating leases", "us-gaap_OperatingLeaseLiabilityCurrent", 809),
         ("Fuel card obligation", "us-gaap_ShortTermNonBankLoansAndNotesPayable", 1100), ("Other current liabilities", "", 24110),
         ("Total current liabilities", "us-gaap_LiabilitiesCurrent", 27624),
         ("Debt and finance leases", "us-gaap_LongTermDebtAndCapitalLeaseObligations", 12507),
         ("Noncurrent operating leases", "us-gaap_OperatingLeaseLiabilityNoncurrent", 5353), ("Other noncurrent liabilities", "", 14980),
         ("Total noncurrent liabilities", "us-gaap_LiabilitiesNoncurrent", 32840), ("Total stockholders' equity", EQUITY, 20853),
         ("Total liabilities and stockholders' equity", BOTH, 81317)]
check(truth_debt("2025-12-31", "2026-02-11", dal25, {"whole": 13308, "leases": 805, "nonbank": 1100, "liab": 60464})[:2] == (14407.0, False),
      "DAL FY25: 1,605 + 12,507 + 1,100 - 805 = 14,407M (ShortTermNonBankLoansAndNotesPayable included, fin leases subtracted)")
# Reconciling bundled debt + short-term nonbank debt against LongTermDebt + ShortTermNonBankLoansAndNotesPayable when on one bundled line
dal_one = [("Total assets", TOTAL, 81317), ("Debt, fuel card and finance leases", "us-gaap_DebtAndCapitalLeaseObligations", 15212),
           ("Other liabilities", "", 45252), ("Total liabilities", OWES, 60464)]
check(truth_debt("2025-12-31", "2026-02-11", dal_one, {"whole": 13308, "leases": 805, "nonbank": 1100})[:2] == (14407.0, False),
      "_unleased reconciles bundled debt against LongTermDebt + ShortTermNonBankLoansAndNotesPayable")
# Review R1 S2: debt-free balance sheet with a $50M book overdraft tagged OtherShortTermBorrowings returns 0.0 (never leaks XBRL stock tag)
debt_free = [("Total assets", TOTAL, 5000), ("Accounts payable", "", 800), ("Book overdraft", "us-gaap_OtherShortTermBorrowings", 50),
             ("Accrued expenses", "", 350), ("Total liabilities", OWES, 1200)]
check(truth_debt("2025-12-31", "2026-02-20", debt_free, {"other_st": 50}) == (0.0, False, None),
      "debt-free reconciled balance sheet with book overdraft returns 0.0 without leaking OtherShortTermBorrowings")
# Review R2 S1: "Total long-term liabilities" + axis-disaggregated Long-term debt (TMUS Q3'26: 6,343 + 77,323 = 83,666M)
tmus_q3 = [("Total assets", TOTAL, 213104), ("Accounts payable and accrued liabilities", "", 8624),
           ("Short-term debt", "us-gaap_ShortTermBorrowings", 6343), ("Deferred revenue", "", 1407),
           ("Short-term operating lease liabilities", "us-gaap_OperatingLeaseLiabilityCurrent", 3644),
           ("Short-term financing lease liabilities", "us-gaap_FinanceLeaseLiabilityCurrent", 1158),
           ("Other current liabilities", "", 2815), ("Total current liabilities", "us-gaap_LiabilitiesCurrent", 23991),
           ("Tower obligations", "", 3419), ("Deferred tax liabilities", "", 21715),
           ("Operating lease liabilities", "us-gaap_OperatingLeaseLiabilityNoncurrent", 25017),
           ("Financing lease liabilities", "us-gaap_FinanceLeaseLiabilityNoncurrent", 1136),
           ("Other long-term liabilities", "", 4196), ("Total long-term liabilities", "us-gaap_LiabilitiesNoncurrent", 132806),
           ("Total stockholders' equity", EQUITY, 56307), ("Total liabilities and stockholders' equity", BOTH, 213104),
           ("Long-term debt", "us-gaap_LongTermDebtNoncurrent", 77323), ("Long-term debt", "us-gaap_LongTermDebtNoncurrent", 0)]
check(truth_debt("2026-09-30", "2026-10-28", tmus_q3, {"short": 6343, "later": 77323, "liab": 156797})[:2] == (83666.0, False),
      "TMUS Q3'26: Total long-term liabilities stripped and axis-disaggregated LT debt included (6,343 + 77,323 = 83,666M)")
# Review R2 Minor #1: _unleased reconciles bundled debt against LongTermDebt + sum of two distinct SHORT tags
two_short = [("Total assets", TOTAL, 50000), ("Debt, commercial paper, fuel card and finance leases", "us-gaap_DebtAndCapitalLeaseObligations", 16000),
             ("Other liabilities", "", 20000), ("Total liabilities", OWES, 36000)]
check(truth_debt("2025-12-31", "2026-02-20", two_short, {"whole": 13500, "leases": 800, "paper": 600, "nonbank": 1100})[:2] == (15200.0, False),
      "_unleased reconciles bundled debt against LongTermDebt + sum of multiple SHORT tags (13,500 + 600 + 1,100 = 15,200M)")
# Review R3 S1a: KMI-style single debt heading + custom-tagged "Outstanding" + "Total long-term debt" subtotal (FY25: 1,226 + 30,597 + 180 = 32,003M)
kmi25 = [("Total Assets", TOTAL, 72748), ("Current portion of debt", "us-gaap_DebtCurrent", 1226), ("Accounts payable", "", 1500),
         ("Other current liabilities", "", 2000), ("Total current liabilities", "us-gaap_LiabilitiesCurrent", 4726),
         ("Long-term debt", "us-gaap_LongTermDebtNoncurrentAbstract", None),
         ("Outstanding", "kmi_DebtInstrumentCarryingAmountOfLongTermDebt", 30597),
         ("Debt fair value adjustments", "kmi_DebtFairValueAdjustments", 180),
         ("Total long-term debt", "us-gaap_LongTermDebtNoncurrent", 30777),
         ("Deferred income taxes", "", 2500), ("Other long-term liabilities and deferred credits", "", 2296),
         ("Total long-term liabilities and deferred credits", "us-gaap_LiabilitiesNoncurrent", 35573),
         ("Total Liabilities", OWES, 40299)]
check(truth_debt("2025-12-31", "2026-02-11", kmi25)[:2] == (32003.0, False),
      "KMI FY25: debt heading + Outstanding + Debt fair value adjustments -> Total long-term debt recovers 32,003M")
# Review R3 S1b: structural face debt floor fails closed if an OWED-tagged face debt line/subtotal materially exceeds seen
floor_fail = [("Total Assets", TOTAL, 72748), ("Current portion of debt", "us-gaap_DebtCurrent", 1226),
              ("Other liabilities", "", 8296), ("Unrecognized obligation", "", 30777),
              ("Total long-term debt", "us-gaap_LongTermDebtNoncurrent", 30777),
              ("Total Liabilities", OWES, 40299)]
check(truth_debt("2025-12-31", "2026-02-11", floor_fail)[0] is None and "could not be told" in truth_debt("2025-12-31", "2026-02-11", floor_fail)[2],
      "structural face OWED-tagged debt floor fails closed when LongTermDebtNoncurrent materially exceeds seen")
# Review R4 #1: AEP FY25 securitized receivables debt (900 + 608 = 1,508 + 3,194 + 44,128 = 48,830M)
aep25 = [("Total Assets", TOTAL, 114488), ("Short-term Debt:", "us-gaap_ShortTermBorrowingsAbstract", None),
         ("Securitized Debt for Receivables – AEP Credit", "us-gaap_TransfersAccountedForAsSecuredBorrowingsAssociatedLiabilitiesCarryingAmount", 900),
         ("Other Short-term Debt", "us-gaap_ShortTermBankLoansAndNotesPayable", 608),
         ("Total Short-term Debt", "us-gaap_ShortTermBorrowings", 1508),
         ("Long-term Debt Due Within One Year", "us-gaap_LongTermDebtCurrent", 3194),
         ("Other Current Liabilities", "", 7500), ("TOTAL CURRENT LIABILITIES", "us-gaap_LiabilitiesCurrent", 12202),
         ("Long-term Debt", "us-gaap_LongTermDebtNoncurrent", 44128),
         ("Other Noncurrent Liabilities", "", 27020), ("TOTAL NONCURRENT LIABILITIES", "us-gaap_LiabilitiesNoncurrent", 71148),
         ("TOTAL LIABILITIES", OWES, 83350)]
check(truth_debt("2025-12-31", "2026-02-12", aep25)[:2] == (48830.0, False),
      "AEP FY25: Securitized Debt for Receivables (900) + Other ST (608) + LT Due 1Y (3,194) + LT Debt (44,128) = 48,830M")
# Review R4 #2: verified debt subtotal block bundling a NOT_MONEY child (operating lease) fails closed instead of silently dropping it
poison_blk = [("Total Assets", TOTAL, 114488), ("Short-term Debt:", "us-gaap_ShortTermBorrowingsAbstract", None),
              ("Operating lease liabilities, current", "us-gaap_OperatingLeaseLiabilityCurrent", 900),
              ("Other Short-term Debt", "us-gaap_ShortTermBankLoansAndNotesPayable", 608),
              ("Total Short-term Debt", "us-gaap_ShortTermBorrowings", 1508),
              ("Long-term Debt Due Within One Year", "us-gaap_LongTermDebtCurrent", 3194),
              ("Other Current Liabilities", "", 7500), ("TOTAL CURRENT LIABILITIES", "us-gaap_LiabilitiesCurrent", 12202),
              ("Long-term Debt", "us-gaap_LongTermDebtNoncurrent", 44128),
              ("Other Noncurrent Liabilities", "", 27020), ("TOTAL NONCURRENT LIABILITIES", "us-gaap_LiabilitiesNoncurrent", 71148),
              ("TOTAL LIABILITIES", OWES, 83350)]
check(truth_debt("2025-12-31", "2026-02-12", poison_blk)[0] is None and "could not be told" in truth_debt("2025-12-31", "2026-02-12", poison_blk)[2],
      "debt-heading subtotal block containing an excluded child (operating lease) fails closed")
# Review R4 #3: 3-way disjoint SHORT + DUE + NONCUR face debt floor fails closed when short-term debt is dropped
floor_3way = [("Total Assets", TOTAL, 114488), ("Unrecognized ST facility", "", 1508),
              ("Total Short-term Debt", "us-gaap_ShortTermBorrowings", 1508),
              ("Long-term Debt Due Within One Year", "us-gaap_LongTermDebtCurrent", 3194),
              ("Other Current Liabilities", "", 7500), ("TOTAL CURRENT LIABILITIES", "us-gaap_LiabilitiesCurrent", 12202),
              ("Long-term Debt", "us-gaap_LongTermDebtNoncurrent", 44128),
              ("Other Noncurrent Liabilities", "", 27020), ("TOTAL NONCURRENT LIABILITIES", "us-gaap_LiabilitiesNoncurrent", 71148),
              ("TOTAL LIABILITIES", OWES, 83350)]
check(truth_debt("2025-12-31", "2026-02-12", floor_3way)[0] is None and "could not be told" in truth_debt("2025-12-31", "2026-02-12", floor_3way)[2],
      "3-way disjoint ShortTermBorrowings + LongTermDebtCurrent + LongTermDebtNoncurrent face floor fails closed")
done("test_filed_lines")
