"""Hand-computed SEC N-PORT overlap checks, with no network or disk cache."""

from unittest.mock import patch

from _common import check, done

import etfs


def lot(name, weight, cusip=None, isin=None):
    return {"name": name, "weight": weight, "cusip": cusip, "isin": isin}


for token in ("Class", "Cl"):
    goog = lot(f"Alphabet Inc {token} C", 6)
    googl = lot(f"Alphabet Inc {token} A", 4)
    check(etfs.overlap([goog], [googl]) == ([], 0, 0), f"GOOG and GOOGL retain {token} tokens without identifiers")

for left, right in (
    (lot("Issuer", 3, "111111111"), lot("Issuer", 4, "222222222")),
    (lot("Issuer", 3, isin="US1111111111"), lot("Issuer", 4, isin="US2222222222")),
    (lot("Issuer", 3, "111111111", "US1111111111"), lot("Issuer", 4, "222222222", "US1111111111")),
    (lot("Issuer", 3, "111111111", "US1111111111"), lot("Issuer", 4, "111111111", "US2222222222")),
    (lot("Issuer", 3, "111111111"), lot("Issuer", 4, isin="US2222222222")),
    (lot(None, 3), lot(None, 4)),
):
    check(etfs.overlap([left], [right]) == ([], 0, 0), f"no match across conflicting or missing identity: {left}, {right}")

ambiguous = [lot("Issuer", 2, "111111111", "US1111111111"), lot("Issuer", 3, "111111111", "US2222222222")]
check(etfs.overlap(ambiguous, [lot("Issuer", 4, "111111111")]) == ([], 0, 0), "no guessing between ambiguous ISINs")
check(etfs.overlap(ambiguous, [ambiguous[1]])[1:] == (3, 1), "exact ID pair wins despite a conflicting lot")

# A holds 7 + 5 + 3 common and 8 unmatched. B holds 6 + 8 + 2 common and 4 unmatched.
# The larger weight on a shared holding is not an unmatched security. Neither portfolio sums to 100.
a = [lot("Alpha", 2, " 123456ab9 "), lot("Alpha sleeve", 5, "123456AB9", "US123456AB91"),
     lot("Beta", 5, isin="US1111111111"), lot("Other Inc", 1), lot("Other Corp", 2), lot("A only", 8)]
b = [lot("Renamed", 6, isin="us123456ab91"), lot("Beta", 3, isin="US1111111111"),
     lot("Beta sleeve", 5, isin="US1111111111"), lot("OTHER", 2), lot("B only", 4)]
rows, weight, count = etfs.overlap(a, b)
check((weight, count) == (13, 3), "sum of minima after aggregating both sides is 6 + 5 + 2")
check([r[1:] for r in rows] == [(7, 6), (5, 8), (3, 2)], "CUSIP, ISIN and name-only lots aggregated before ranking")
check(etfs.overlap(b[::-1], a[::-1])[1:] == (13, 3), "independent of lot and fund order")
check(a[0]["weight"] == 2 and b[1]["weight"] == 3, "cached rows unchanged")

funds = {"SPY": {"rows": a, "meta": {"period_ending": "2026-03-31"}},
         "QQQ": {"rows": b, "meta": {"period_ending": "2026-06-30"}}}
with patch.object(etfs, "holdings", side_effect=funds.__getitem__):
    result = etfs.etf_overlap()
    meta = result["metadata"]
    check((meta["unmatched_weight_a_pct"], meta["unmatched_weight_b_pct"]) == (8, 4), "sum only unmatched reported weights")
    check(meta["date_delta_days"] == 91 and result["as_of"] == "2026-06-30", "signed date gap and newer as_of")
    check(etfs.etf_overlap("QQQ", "SPY")["metadata"]["date_delta_days"] == -91, "reversing funds reverses date gap")
    check(all(t in result["convention"].lower() for t in ("13.0%", "3 common", "75%", "unmatched", "spy 8.0%", "qqq 4.0%",
                                                        "91 days", "2026-03-31", "2026-06-30", "derivatives", "cash")),
          "unique counts, unmatched weights, both reporting dates and exposure limits visible")
    funds["QQQ"]["meta"]["period_ending"] = "2026-03-31"
    check(etfs.etf_overlap()["metadata"]["date_delta_days"] == 0, "same reporting date")
    funds["QQQ"]["meta"]["period_ending"] = None
    result = etfs.etf_overlap()
    check(result["metadata"]["date_delta_days"] is None and "None" not in result["convention"], "missing date is unknown")

done("test_etfs")
