"""Treasury maturity wall (MSPD) and foreign holders (TIC), composite/rates/treasury_supply.py, offline.

Every expected number below is worked out by hand from the fixture rows, not by the code under test."""

from _common import check, check_as_of, done, refused
from _fixtures import no_retry_delays, serve

import composite as C
import xwidgets
from composite.core import contract as K
from composite.rates import treasury_supply as ts
from dashboards import layouts as L


def near(a, b, eps=1e-9):
    return a is not None and abs(a - b) <= eps


def fresh():
    for d in (C._cache, C._neg, C._backoff):
        d.clear()
    for f in C.CACHE_DIR.glob("*.json"):
        f.unlink()
    C.reset_outbound()


def failed(fn, *a, **kw):
    """(error kind, message) of a call that must be refused with a plain error."""
    try:
        fn(*a, **kw)
    except C.CompositeError as e:
        return K.kind_of(e), str(e)
    return None, "answered"


# ================================================================ 1. MSPD maturity wall
NOTES, BONDS, BILLS, TIPS, FRN = "Notes", "Bonds", "Bills Maturity Value", "Inflation-Protected Securities", "Floating Rate Notes"


def row(cls, line, due, amt, rate="null", yld="null", date="2026-11-30"):
    return {"record_date": date, "security_type_desc": "Marketable", "security_class1_desc": cls, "security_class2_desc": line,
            "maturity_date": due, "outstanding_amt": amt, "interest_rate_pct": rate, "yield_pct": yld}


# Statement of 2026-11-30, USD mn. Days left: 12-30 = 30, 12-31 = 31, 02-28 = 90, 03-01 = 91, 2027-11-30 = 365, 12-01 = 366;
# 2028 is a leap year, so 2028-11-29 = 730, 11-30 = 731, 2031-11-29 = 1825 and 2031-11-30 = 1826.
SECURITIES = [
    row(BILLS, "BILL30", "2026-12-30", "1000", yld="3.6"), row(BILLS, "BILL30", "2026-12-30", "null", yld="3.9"),      # reopening
    row(BILLS, "BILL31", "2026-12-31", "500", yld="3.7"),
    row(NOTES, "NOTE90", "2027-02-28", "2000", "4", "4.05"), row(NOTES, "NOTE90", "2027-02-28", "null", "4", "3.8"),  # reopening
    row(NOTES, "NOTE90", "2027-02-28", "null", "4", "3.7"),                                                             # reopened twice
    row(TIPS, "TIPS91", "2027-03-01", "300", "0.125", "0.2"),
    row(FRN, "FRN365", "2027-11-30", "200", yld="0.098"),
    row(NOTES, "NOTE366", "2027-12-01", "1000", "2", "2.1"),
    row(NOTES, "NOTE730", "2028-11-29", "400", "3", "3.1"),
    row(NOTES, "NOTE731", "2028-11-30", "600", "1", "1.1"),
    row(NOTES, "NOTE1825", "2031-11-29", "100", "5", "5.1"),
    row(BONDS, "BOND1826", "2031-11-30", "900", "4.5", "4.6"),
]
SUBTOTALS = [
    row(BILLS, "Total Unmatured Treasury Bills", "null", "1500"), row(BILLS, "Total Matured Treasury Bills", "null", "*"),
    row(BILLS, "Total Treasury Bills", "null", "1500.4"),
    row(NOTES, "Total Unmatured Treasury Notes", "null", "4100"), row(NOTES, "Total Matured Treasury Notes", "null", "30"),
    row(NOTES, "Total Treasury Notes", "null", "4130"),
    row(BONDS, "Total Unmatured Treasury Bonds", "null", "900"), row(BONDS, "Total Matured Treasury Bonds", "null", "20"),
    row(BONDS, "Total Treasury Bonds", "null", "920"),
    row(TIPS, "Total Treasury TIPS", "null", "300"), row(FRN, "Total Treasury Floating Rate Notes", "null", "200"),
    row("Federal Financing Bank", "null", "null", "50"), row("Total Marketable", "null", "null", "7100.4"),
]
ROWS = SECURITIES + SUBTOTALS

lad = ts.build_ladder(ROWS, "2026-11-30")
# bucket edges, one security on each side of every edge: 1000 | 500+2000 | 300+200 | 1000+400 | 600+100 | 900
check([ts.bucket_of(d) for d in (0, 30, 31, 90, 91, 365, 366, 730, 731, 1825, 1826)]
      == ["≤30d", "≤30d", "31–90d", "31–90d", "91d–1Y", "91d–1Y", "1–2Y", "1–2Y", "2–5Y", "2–5Y", "5Y+"], "bucket edges do not overlap")
check(lad["bucket_totals_bn"] == [1.0, 2.5, 0.5, 1.4, 0.7, 0.9], f"buckets in USD bn = mn / 1,000 ({lad['bucket_totals_bn']})")
check(lad["cells"] == {"Bills": [1.0, 0.5, 0, 0, 0, 0], "Notes": [0, 2.0, 0, 1.4, 0.7, 0], "Bonds": [0, 0, 0, 0, 0, 0.9],
                       "TIPS": [0, 0, 0.3, 0, 0, 0], "FRNs": [0, 0, 0.2, 0, 0, 0]}, f"each security in one bucket of its own class ({lad['cells']})")
# (a) 13 subtotal rows and 3 empty reopening rows add nothing: 1500 + 4100 + 900 + 300 + 200 = 7000
check(lad["total_unmatured_bn"] == 7.0 and near(sum(lad["bucket_totals_bn"]), 7.0), "the six buckets add up to unmatured marketable debt")
check(lad["cusips"] == 10, f"ten CUSIPs, each once ({lad['cusips']})")
check(ts.build_ladder([r for r in ROWS if r["outstanding_amt"] != "null"], "2026-11-30") == lad, "reopening rows without an amount change nothing")
check(lad["class_shares_pct"] == {"Bills": 21.43, "Notes": 58.57, "Bonds": 12.86, "TIPS": 4.29, "FRNs": 2.86}, f"shares of 7000 ({lad['class_shares_pct']})")
# matured: bills 0.4 (printed as *, so total - unmatured), notes 30, bonds 20 = 50.4; 7000 + 50.4 + 50 (FFB) = 7100.4
check(lad["reconciliation"] == {"unmatured_bn": 7.0, "matured_bn": 0.05, "federal_financing_bank_bn": 0.05, "total_marketable_bn": 7.1,
                                "difference_bn": 0.0, "classes_unchecked": []}, f"reconciled to Total Marketable ({lad['reconciliation']})")
# (b) WAM: 1000x30 + 500x31 + 2000x90 + 300x91 + 200x365 + 1000x366 + 400x730 + 600x731 + 100x1825 + 900x1826 = 3,248,300 mn-days
#     / 7000 = 464.0429 days / 365.25 = 1.2705 years
check(lad["wam_years"] == 1.27, f"WAM 1.270 years ({lad['wam_years']})")
# WAC: (2000x4 + 1000x2 + 400x3 + 600x1 + 100x5 + 900x4.5) / 5000 = 16,350 / 5000 = 3.27%
check(lad["wac_pct"] == 3.27 and lad["wac_base_bn"] == 5.0, f"WAC 3.27% over 5.0 bn of Notes and Bonds ({lad['wac_pct']}, {lad['wac_base_bn']})")
wild = [dict(r, yield_pct="99", interest_rate_pct="99") if r["security_class1_desc"] in (BILLS, TIPS, FRN) else dict(r, yield_pct="77") for r in ROWS]
check(ts.build_ladder(wild, "2026-11-30")["wac_pct"] == 3.27, "rates of Bills, TIPS and FRNs, and auction yields, never reach the WAC")
gap = ts.build_ladder([dict(r, interest_rate_pct="null") if r["security_class2_desc"] == "NOTE731" else r for r in ROWS], "2026-11-30")
check(gap["wac_pct"] is None and gap["no_coupon"] == 1 and gap["total_unmatured_bn"] == 7.0, "a Note without a coupon blanks the WAC, never counts as 0%")

# multi-lot funded CUSIP (e.g. live 2025-08-31 912797PM3): split BILL30 (1000) into two funded lots (400 + 600), still 10 CUSIPs and reconciles
split_rows = [row(BILLS, "BILL30", "2026-12-30", "400", yld="3.6"), row(BILLS, "BILL30", "2026-12-30", "600", yld="3.9")] + [
    r for r in ROWS if r["security_class2_desc"] != "BILL30"]
check(ts.build_ladder(split_rows, "2026-11-30") == lad, "two funded lots of one CUSIP sum and reconcile cleanly")

# subtotal row carrying a stray non-null maturity_date is still excluded from securities and used as subtotal
dated_sub = [dict(r, maturity_date="2026-12-30") if r["security_class2_desc"] == "Total Unmatured Treasury Notes" else r for r in ROWS]
check(ts.build_ladder(dated_sub, "2026-11-30") == lad, "a dated subtotal row never double-counts as a security")

# matured securities still listed are not part of the wall (due before the statement date)
old = ts.build_ladder([row(NOTES, "PAID", "2026-11-15", "30", "2")] + ROWS, "2026-11-30")
check(old["total_unmatured_bn"] == 7.0 and old["bucket_totals_bn"][0] == 1.0, "a matured note is not in the first bucket")
# an incomplete month, true double-count, mixed record_date, partial subtotals, unknown class, empty month: all refused
kind, msg = failed(ts.build_ladder, [r for r in ROWS if r["security_class2_desc"] != "NOTE366"], "2026-11-30")
check(kind == "upstream" and "$3.1 bn" in msg and "$4.1 bn" in msg, f"an incomplete month is refused ({kind}: {msg})")
kind, msg = failed(ts.build_ladder, ROWS + [row(NOTES, "NOTE366", "2027-12-01", "1000", "2")], "2026-11-30")
check(kind == "upstream" and "$5.1 bn" in msg and "$4.1 bn" in msg, f"an unreconciled duplicate lot is refused ({kind}: {msg})")
kind, msg = failed(ts.build_ladder, [dict(r, record_date="2026-10-31") if r["security_class2_desc"] == "BOND1826" else r for r in ROWS], "2026-11-30")
check(kind == "upstream" and "2026-10-31" in msg, f"mixed statement dates are refused ({kind}: {msg})")
kind, msg = failed(ts.build_ladder, [r for r in ROWS if r["security_class2_desc"] != "Total Treasury TIPS"], "2026-11-30")
check(kind == "upstream" and "TIPS" in msg, f"partial subtotals missing one class are refused ({kind}: {msg})")
kind, msg = failed(ts.build_ladder, [r for r in ROWS if r["security_class1_desc"] != BONDS], "2026-11-30")
check(kind == "upstream" and "Bonds" in msg, f"dropping an entire class + its subtotal is refused ({kind}: {msg})")
kind, msg = failed(ts.build_ladder, [dict(r, outstanding_amt="7800.4") if r["security_class1_desc"] == "Total Marketable" else r for r in ROWS], "2026-11-30")
check(kind == "upstream" and "Total Marketable" in msg, f"an unreconciled Total Marketable gap is refused ({kind}: {msg})")
kind, msg = failed(ts.build_ladder, ROWS + [row("Perpetuals", "P1", "2099-01-01", "5")], "2026-11-30")
check(kind == "upstream" and "Perpetuals" in msg, f"an unknown class is not dropped silently ({kind}: {msg})")
check(failed(ts.build_ladder, SUBTOTALS, "2026-11-30")[0] == "upstream", "subtotals alone are not securities")
bare = ts.build_ladder(SECURITIES, "2026-11-30")
check(bare["total_unmatured_bn"] == 7.0 and bare["reconciliation"]["difference_bn"] is None and len(bare["reconciliation"]["classes_unchecked"]) == 5,
      "without any statement totals the sum stands, marked as not reconciled")


def mspd(date, rows, split, total_count=None):
    """Fiscal Data: the newest rows, then the statement of that date in two pages."""
    def answer(url):
        if "sort=-record_date" in url:
            return {"data": [{"record_date": date}], "meta": {"total-pages": 90}}
        assert f"record_date:eq:{date}" in url, url
        part = rows[split:] if "page[number]=2" in url else rows[:split]
        meta = {"total-pages": 2, "total-count": len(rows) if total_count is None else total_count}
        return {"data": [dict(r, record_date=date) for r in part], "meta": meta}
    return {r"mspd_table_3_market": answer}


fresh()
with serve(mspd("2026-11-30", ROWS, 6)) as rec:
    out = C.dispatch("treasury_maturity_wall", {})
    check(rec.calls == 3, f"latest date, then both pages ({rec.calls} calls)")
check_as_of("treasury_maturity_wall", out, "2026-11-30", "statement of November")
check([s["name"] for s in out["sources"]] == ["U.S. Treasury Fiscal Data"] and out["status"] == "ok", "source named, status ok")
check([t["name"].split("  ")[0] for t in out["data"]] == ["Bills", "Notes", "Bonds", "TIPS", "FRNs"] and out["layout"]["barmode"] == "stack",
      "five classes stacked")
check([sum(t["y"][i] for t in out["data"]) for i in range(6)] == [1.0, 2.5, 0.5, 1.4, 0.7, 0.9], "the drawn bars add up to the buckets, page 2 included")
m = out["metrics"]
check(m["total_unmatured_bn"] == 7.0 and m["wam_years"] == 1.27 and m["wac_pct"] == 3.27 and m["as_of"] == "2026-11-30", f"headline metrics ({m})")
text = " ".join(out["notes"])
check("no future issuance or refinancing" in text and "Federal Financing Bank" in text and "TIPS (real coupon)" in text, "static schedule, FFB and WAC scope disclosed")
check(out["units"]["outstanding"] == "usd_bn" and out["units"]["wac"] == "%" and out["units"]["wam"] == "years", "units declared")

# truncated page count (total-count mismatch) is refused, never cached as complete
fresh()
with serve(mspd("2026-11-30", ROWS, 6, total_count=len(ROWS) + 5)):
    kind, msg = failed(C.dispatch, "treasury_maturity_wall", {})
check(kind == "upstream" and "expected rows" in msg, f"truncated MSPD pagination refused ({kind}: {msg})")

fresh()
oct_rows = [r for r in ROWS if r["security_class2_desc"] != "BILL30" and not r["security_class1_desc"].startswith("Bills") and r["security_class1_desc"] != "Total Marketable"] + [
    row(BILLS, "BILLO", "2026-10-31", "800"), row(BILLS, "Total Unmatured Treasury Bills", "null", "800"), row(BILLS, "Total Treasury Bills", "null", "800"),
    row("Total Marketable", "null", "null", "6400.0")]
with serve(mspd("2026-10-31", oct_rows, 5)):
    out = C.dispatch("treasury_maturity_wall", {})
check_as_of("treasury_maturity_wall", out, "2026-10-31", "statement of October")
check(out["metrics"]["total_unmatured_bn"] == 6.3 and out["reconciliation"]["difference_bn"] == 0.0, "reconciled October statement")

for body, what in (("html_body", "a web page"), ({"error": "Invalid Query Param"}, "an error object"), ({"data": []}, "no rows"), ("http5xx", "HTTP 5xx")):
    fresh()
    with no_retry_delays(), serve({r"mspd_table_3_market": body}):
        kind, msg = failed(C.dispatch, "treasury_maturity_wall", {})
    check(kind in K.RETRYABLE_KINDS and "Traceback" not in msg, f"MSPD answering {what}: an upstream error ({kind}: {msg[:80]})")
refused("treasury_maturity_wall", {"bogus": "1"}, "input")


# ================================================================ 2. TIC foreign holders
def tsv(*lines):
    return "\r\n".join("\t".join(c for c in ln) for ln in lines) + "\r\n"


T5_HEAD = [("Table 5: Major Foreign Holders of Treasury Securities",), ("Holdings at end of time period",), ("Billions of dollars",), ("Link: x",), ("",)]
T5_ROWS = [("Country", "2026-10", "2026-09", "2025-10"), ("Japan", "1094.0", "1063.1", "1200.0"), ("United Kingdom 1/", "944.9", "985.8", "875.5"),
           ("China, Mainland", "558.7", "n.a.", "687.7"), ("Belgium*", "503.4", "507.9", "*"), ("All Other", "1880.0", "1846.0", "1835.2"),
           ("Grand Total", "9326.0", "9241.2", "9231.4"), ("Of Which: Foreign Official*", "3700.7", "3674.7", "3866.4"),
           ("Of Which: Foreign Official Treasury Bills", "277.7", "288.5", "386.0"), ("",), ("Notes:",), ("Japan", "1", "2", "3")]
T5 = tsv(*T5_HEAD, *T5_ROWS)
T3_HEAD = [("Table 3: U.S. Treasury Securities Held by Foreign Residents 1/",), ("Millions of dollars",), ("",),
           ("Country", "Country Code", "Date", "Holdings"), ("country", "country_code", "date") + ts.TIC3_FIELDS]
T3_ROWS = [
    ("Japan", "42609", "2026-10", "1094000", "11365", "1065079", "14817", "17690", "28921", "-3452"),
    ("Nippon", "42609", "2026-09", "1063100", "1", "2", "3", "4", "5", "6"),                                # renamed prior month, same code 42609
    ("Japan", "42609", "2025-10", "1199967", "8655", "1064882", "6747", "560", "135085", "1908"),
    ("Japan", "42609", "2025-09", "999999", "1", "2", "3", "4", "5", "6"),                                  # 13 months back: not used
    ("United Kingdom", "13005", "2026-10", "944946", "-15659", "830524", "-24514", "16354", "114422", "8855"),
    ("China, Mainland", "41408", "2026-10", "558694", "-12299", "534899", "-10871", "7582", "23795", "-1428"),
    ("Belgium", "10251", "2026-10", "503387", "-10208", "428570", "-5114", "6751", "74817", "-5094"),
    ("Poland", "15768", "2026-10", "n.a.", "n.a.", "58063", "512", "1106", "n.a.", ""),
    ("Total Europe", "19992", "2026-10", "3748048", "47737", "3207238", "30219", "56064", "540810", "17518"),
    ("Memo: Euro Area", "16713", "2026-10", "2045488", "38798", "1705137", "27974", "28567", "340351", "10824"),
    ("All Countries", "69995", "2026-10", "9242772", "-11020", "7832034", "-23424", "124450", "1410738", "12404"),
    ("International", "72907", "2026-10", "59252", "-429", "48927", "1057", "526", "10325", "-1486"),
    ("Total IROs", "79995", "2026-10", "83241", "-2314", "63711", "642", "940", "19530", "-2956"),
    ("Grand Total (relabeled)", "99996", "2026-10", "9326013", "-13334", "7895745", "-22782", "125390", "1430268", "9448"),
    ("Of Which: Foreign Official", "99990", "2026-10", "3700721", "-13273", "3422973", "-2506", "45560", "277748", "-10767"),
    ("Of Which: Foreign Non-Official", "99991", "2026-10", "5625292", "-61", "4472772", "-20276", "79830", "1152520", "20215"),
    ("",), ("Column definitions:",), ("for_treas_pos: 1 + 5 + for_st_treas_pos",)]
T3 = tsv(*T3_HEAD, *T3_ROWS)
BOTH = {r"slt_table5\.txt": T5, r"slt_table3\.txt": T3}

check([ts.tic_num(x) for x in ("n.a.", "", "*", " ", None, "0", "-13334", "1,094.0")] == [None, None, None, None, None, 0.0, -13334.0, 1094.0],
      "n.a., blank and * are None, a reported 0 stays 0")
check([ts.months_before("2026-10", n) for n in (1, 9, 10, 12)] == ["2026-09", "2026-01", "2025-12", "2025-10"], "calendar months back, across a year end")

fresh()
with serve(BOTH):
    out = C.dispatch("tic_foreign_holders", {})
check_as_of("tic_foreign_holders", out, "2026-10", "major holders")
check(out["status"] == "ok" and [s["url"].rsplit("/", 1)[-1] for s in out["sources"]] == ["slt_table5.txt", "slt_table3.txt"], "both tables named")
by = {r["country"]: r for r in out["results"]}
check(list(by) == ["Japan", "United Kingdom", "China, Mainland", "Belgium"], f"holders only, largest first; no totals, footnotes or stars ({list(by)})")
jp = by["Japan"]
# 1094.0 / 9326.0 = 11.7306%; 1094.0 - 1063.1 = +30.9; 1094.0 - 1200.0 = -106.0; flows are USD mn / 1,000
check(jp == {"country": "Japan", "holdings_bn": 1094.0, "share_pct": 11.73, "chg_1m_bn": 30.9, "chg_12m_bn": -106.0, "net_bn": 11.365, "lt_net_bn": 14.817,
             "lt_valchg_bn": 17.69, "st_holdings_bn": 28.921, "st_net_bn": -3.452, "lt_holdings_bn": 1065.079}, f"Japan by hand ({jp})")
check(by["United Kingdom"]["net_bn"] == -15.659, "a footnote mark does not break the join of the two tables")
check(by["China, Mainland"]["chg_1m_bn"] is None and by["China, Mainland"]["chg_12m_bn"] == -129.0, "n.a. a month ago: no change shown; 558.7 - 687.7 = -129.0")
check(by["Belgium"]["chg_12m_bn"] is None and by["Belgium"]["net_bn"] == -10.208 and by["Belgium"]["chg_1m_bn"] == -4.5, "trailing * still joins table 3 while * value stays blank")
summ = {r["country"]: r for r in out["summary"]}
check(list(summ) == ["Grand Total", "All Countries", "Of Which: Foreign Official", "All Other"], f"totals kept apart ({list(summ)})")
check(summ["Grand Total"]["holdings_bn"] == 9326.0 and summ["Grand Total"]["share_pct"] == 100.0 and summ["Grand Total"]["net_bn"] == -13.334
      and summ["All Countries"]["holdings_bn"] == 9242.772 and summ["All Other"]["holdings_bn"] == 1880.0, "totals by hand (matched by code 99996)")
text = " ".join(out["notes"])
check("February 2023" in text and "Form SLT" in text and all(n in text for n in ("Belgium", "Luxembourg", "Cayman Islands", "United Kingdom", "Ireland")),
      "the reporting break and the custodial centers are disclosed")

# view="summary" (Totals tab): returns the 4 summary rows directly with overlap note
fresh()
with serve(BOTH):
    s_out = C.dispatch("tic_foreign_holders", {"view": "summary"})
check_as_of("tic_foreign_holders", s_out, "2026-10", "summary totals")
check([r["country"] for r in s_out["results"]] == ["Grand Total", "All Countries", "Of Which: Foreign Official", "All Other"], "Totals tab shows summary rows")
check(any("Totals overlap" in n for n in s_out["notes"]), "Totals tab discloses overlapping totals")

fresh()
with serve(BOTH) as rec:
    out = C.dispatch("tic_foreign_holders", {"view": "all"})
    check(rec.calls == 1, "every country: table 3 only")
check_as_of("tic_foreign_holders", out, "2026-10", "all countries")
by = {r["country"]: r for r in out["results"]}
check(list(by) == ["Japan", "United Kingdom", "China, Mainland", "Belgium", "Poland"], f"no region, memo, organization or total among the countries ({list(by)})")
# 1,094,000 / 9,326,013 = 11.7306%; 1094.000 - 1199.967 = -105.967 (table 3 is finer than table 5)
check(by["Japan"]["holdings_bn"] == 1094.0 and by["Japan"]["share_pct"] == 11.73 and by["Japan"]["chg_1m_bn"] == 30.9 and by["Japan"]["chg_12m_bn"] == -105.967,
      f"Japan from table 3 ({by['Japan']})")
pl = by["Poland"]
check(all(pl[k] is None for k in ("holdings_bn", "share_pct", "chg_1m_bn", "net_bn", "st_holdings_bn", "st_net_bn")) and pl["lt_net_bn"] == 0.512
      and pl["lt_holdings_bn"] == 58.063, f"n.a. is blank, never 0, and listed last ({pl})")
check([s["url"] for s in out["sources"]] == [ts.TIC3_URL] == [s["url"] for s in C.static_sources("tic_foreign_holders", {"view": "all"})], "source: table 3 only")

# an older month: dated by the data, not by the clock
fresh()
with serve({r"slt_table3\.txt": tsv(*T3_HEAD, *[r for r in T3_ROWS if len(r) > 3 and r[2] < "2026-10"], ("Grand Total", "99996", "2026-09", "9241200") + ("n.a.",) * 6)}):
    out = C.dispatch("tic_foreign_holders", {"view": "ALL"})
check_as_of("tic_foreign_holders", out, "2026-09", "September")
check(out["results"][0]["share_pct"] == 11.5, "1063.1 / 9241.2 = 11.50%")

# table 3 down or a month behind: holdings stay, flows are blank and said so
for body, what in (("http5xx", "down"), (tsv(*T3_HEAD, *[r for r in T3_ROWS if len(r) > 3 and r[2] < "2026-10"]), "a month behind")):
    fresh()
    with no_retry_delays(), serve({r"slt_table5\.txt": T5, r"slt_table3\.txt": body}):
        out = C.dispatch("tic_foreign_holders", {"view": "major"})
    jp = out["results"][0]
    check(jp["holdings_bn"] == 1094.0 and jp["share_pct"] == 11.73 and jp["net_bn"] is None and jp["st_holdings_bn"] is None
          and any(n.startswith("Flows, valuation changes") for n in out["notes"]), f"table 3 {what}: flows blank with a note")
    check(out["status"] == "partial", f"table 3 {what}: status {out['status']}")

# table 5 Grand Total n.a. falls back per-month to table 3 code 99996 in Totals tab; summary with zero aggregates fails
fresh()
with serve({r"slt_table5\.txt": T5.replace("Grand Total\t9326.0", "Grand Total\tn.a."), r"slt_table3\.txt": T3}):
    s_fb = C.dispatch("tic_foreign_holders", {"view": "summary"})
check(s_fb["results"][0]["country"] == "Grand Total" and s_fb["results"][0]["holdings_bn"] == 9326.013, "Totals tab falls back per month to table 3 99996")
fresh()
t5_no_agg = tsv(*T5_HEAD, T5_ROWS[0], T5_ROWS[1])
t3_no_agg = tsv(*T3_HEAD, T3_ROWS[0])
with serve({r"slt_table5\.txt": t5_no_agg, r"slt_table3\.txt": t3_no_agg}):
    kind, _ = failed(C.dispatch, "tic_foreign_holders", {"view": "summary"})
check(kind == "upstream", f"summary with zero aggregate rows refused ({kind})")

# no Grand Total: shares blank; a changed unit or layout, a web page or an outage: an error, never misread figures
fresh()
with serve({r"slt_table5\.txt": T5.replace("Grand Total", "Total"), r"slt_table3\.txt": T3.replace("99996", "99999").replace("Grand Total (relabeled)", "Total")}):
    out = C.dispatch("tic_foreign_holders", {})
check(all(r["share_pct"] is None for r in out["results"]) and "Total" not in [r["country"] for r in out["results"]] and any("Shares are blank" in n for n in out["notes"]),
      f"no Grand Total: no share is guessed ({[r['country'] for r in out['results']]})")
for view, routes, what in (("major", {r"slt_table5\.txt": T5.replace("Billions", "Millions"), r"slt_table3\.txt": T3}, "table 5 in another unit"),
                           ("all", {r"slt_table3\.txt": T3.replace("Millions", "Billions")}, "table 3 in another unit"),
                           ("all", {r"slt_table3\.txt": T3.replace("for_treas_pos\t", "holdings\t")}, "table 3 with a renamed column"),
                           ("major", {r"slt_table5\.txt": "html_body", r"slt_table3\.txt": T3}, "a web page"),
                           ("major", {r"slt_table5\.txt": tsv(*T5_HEAD, *T5_ROWS[:1])}, "a header without rows"),
                           ("all", {r"slt_table3\.txt": "http5xx"}, "HTTP 5xx")):
    fresh()
    with no_retry_delays(), serve(routes):
        kind, msg = failed(C.dispatch, "tic_foreign_holders", {"view": view})
    check(kind in K.RETRYABLE_KINDS and "Traceback" not in msg, f"{what}: an upstream error ({kind}: {msg[:80]})")
fresh()
refused("tic_foreign_holders", {"view": "top5"}, "input")
refused("tic_foreign_holders", {"bogus": "1"}, "input")

# ================================================================ 3. widgets, units and places
xw = xwidgets.widgets()
wall, tic = xw["x_treasury_maturity_wall"], xw["x_tic_foreign_holders"]
check(wall["type"] == "chart" and wall["endpoint"] == "/x/treasury_maturity_wall" and tic["type"] == "table" and tic["endpoint"] == "/x/tic_foreign_holders", "widgets")
cols = {c["field"]: c for c in tic["data"]["table"]["columnsDefs"]}
check(set(cols) == set(jp), f"the table declares exactly the columns of a row ({set(cols) ^ set(jp)})")
check(all(c["unit"] == ("percent" if f == "share_pct" else "USD bn") for f, c in cols.items() if f != "country"), "every number column carries its unit")
check(all(K.column_unit("tic_foreign_holders", f) == K.COLUMNS["tic_foreign_holders"][f] for f in cols if f != "country"), "and its declared convention")
for name in ("treasury_maturity_wall", "tic_foreign_holders"):
    check(all(s["name"] and s["url"].startswith("https://") for s in C.static_sources(name, {})), f"{name}: sources known without fetching")
gov = next(d for d in L.DASHBOARDS if d["id"] == "govfin")
tabs = {t["name"]: [s["ep"] for r in t["rows"] for s in r] + [s["ep"] for s in t["auto"] if isinstance(s, dict)] for t in gov["tabs"]}
check(tabs["Debt & Cash"][-1] == "x:treasury_maturity_wall" and tabs["Fed Holdings & Primary Dealers"][-1] == "x:tic_foreign_holders",
      "placed last on their tabs, so the ids of the cards before them do not move")
done("test_treasury_supply")
