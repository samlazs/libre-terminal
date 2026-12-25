"""Money & Banking (2026-11-19): FDIC failures and bank credit quality views, new curated charts, bank-regulator monitor."""

from unittest.mock import patch

from _common import check, check_as_of, done, refused

import composite as c
import banks
import xwidgets
import news

# ---- FDIC failures: thousands of dollars -> $ millions, M/D/YYYY -> ISO, newest first
raw = [{"NAME": "SMALL BUSINESS BANK", "CITY": "LENEXA", "PSTALP": "KS", "FAILDATE": "7/17/2026", "QBFASSET": 72947, "QBFDEP": 70120, "COST": 5671,
        "BIDNAME": "", "RESTYPE1": "PA"},
       {"NAME": "KENTLAND FS&LA", "CITY": "KENTLAND", "PSTALP": "IN", "FAILDATE": "7/10/2026", "QBFASSET": 3808, "COST": None, "BIDNAME": "first bank"},
       {"NAME": "BROKEN", "FAILDATE": "not a date"}]
rows = banks.failure_rows(raw)
check(len(rows) == 2 and rows[0] == {"failed": "2026-07-17", "bank": "Small Business Bank", "location": "Lenexa, KS", "assets_mn": 72.9, "deposits_mn": 70.1,
                                     "est_loss_mn": 5.7, "acquirer": None, "resolution": "PA"}, "72,947 thousand = $72.9M; cost 5,671 thousand = $5.7M; no acquirer = blank")
check(rows[1]["est_loss_mn"] is None and rows[1]["acquirer"] == "First Bank", "missing cost stays blank, not zero")
saved = c.cached_disk
try:
    c.cached_disk = lambda name, ttl, fn: list(reversed(raw[:2]))
    out = banks.bank_failures()
    check([r["failed"] for r in out["results"]] == ["2026-07-17", "2026-07-10"] and out["sources"][0]["name"] == "FDIC", "newest first, FDIC named")
finally:
    c.cached_disk = saved

# ---- quarterly ratios: YYYYMMDD -> ISO, oldest first, non-numbers skipped
fin = [{"REPDTE": "20260630", "NCLNLSR": 0.7792763, "NTLNLSR": 0.6143, "RBC1AAJ": 7.4947, "ROA": 1.5852},
       {"REPDTE": "20260331", "NCLNLSR": 0.8463, "NTLNLSR": None, "RBC1AAJ": 7.6257, "ROA": 1.4389}]
s = banks.quality_series(fin)
check(s["NCLNLSR"] == [["2026-03-31", 0.846], ["2026-06-30", 0.779]] and s["NTLNLSR"] == [["2026-06-30", 0.614]], "oldest first, rounded to 3, blank skipped")

# ---- ticker -> holding company -> lead bank -> chart; unknown ticker says what to type
saved = c.api, c.cached_disk, banks.lead_bank, banks._fdic
try:
    c.cached_disk = lambda name, ttl, fn: fn()
    c.api = lambda base, path, **kw: [{"rssd_id": "1120754", "legal_name": "WELLS FARGO & COMPANY"}] if kw.get("ticker") == "WFC" else []
    banks.lead_bank = lambda rssd: {"CERT": 3511, "NAME": "Wells Fargo Bank, National Association"} if rssd == "1120754" else None
    banks._fdic = lambda path, **p: fin
    ch = banks.bank_quality(symbol="wfc")
    names = [t["name"] for t in ch["data"]]
    check(names[0] == "Noncurrent loans  0.78%" and len(names) == 4, "legend carries the latest value in percent")
    check([t["visible"] for t in ch["data"]] == [True, True, "legendonly", "legendonly"], "credit lines shown, capital and ROA in the legend")
    check("Wells Fargo Bank, National Association (FDIC cert 3511), the largest bank of WELLS FARGO & COMPANY; quarter ended 2026-06-30" in ch["layout"]["annotations"][0]["text"],
          "the chart names the bank, the holding company and the quarter")
    try:
        banks.bank_quality(symbol="AAPL")
        check(False, "a non-bank ticker must fail")
    except c.CompositeError as e:
        check("No U.S. bank holding company found for 'AAPL'" in str(e), "non-bank ticker: plain message")
finally:
    c.api, c.cached_disk, banks.lead_bank, banks._fdic = saved

# FDIC BankFind financials, 2026-09-30. Dollar fields are in thousands.
key = dict(CERT=17534, NAME="KEYBANK NATIONAL ASSN", REPDTE="20260930", ASSET=190145733,
           SCAF=36315457, SCHA=9612320, SCHF=8794480, SCAA=40245234, RBCT1J=18512524, RBCT2=2642968,
           DEPUNINS=83065378, DEPDOM=158474675, DEPFOR=0, DEP=158474675,
           LNRECONS=2919279, LNREMULT=5473818, LNRENROT=5704615, LNRENROW=3016558)
zions = dict(CERT=2270, NAME="ZIONS BCORP N A", REPDTE="20260930", ASSET=90920537,
             SCAF=8861039, SCHA=8267960, SCHF=7856157, SCAA=10256694, RBCT1J=8334531, RBCT2=1444311,
             DEPUNINS=36697600, DEPDOM=77947756, DEPFOR=None, DEP=77947756,
             LNRECONS=3429879, LNREMULT=3334837, LNRENROT=8377241, LNRENROW=8599629)
# JPM carries $506M of RC 2.c equity securities in SC; AFS fair value (SCAF = 547,189,000) gives -4.39%, not -4.22%.
jpm = dict(CERT=628, NAME="JPMORGAN CHASE BANK NA", REPDTE="20260930", ASSET=4174631000,
           SC=822299000, SCAF=547189000, SCHA=274604000, SCHF=248734000, SCAA=560206000, RBCT1J=296414000, RBCT2=24701000,
           DEPUNINS=1436864000, DEPDOM=2285468000, DEPFOR=615848000, DEP=2901316000,
           LNRECONS=19206000, LNREMULT=109784000, LNRENROT=38940000, LNRENROW=14228000)
expected = {"17534": (-4.42, -21.23, 52.4, 66.6), "2270": (-4.94, -16.75, 47.1, 154.8),
            "628": (-8.73, -4.39, 62.9, 52.3)}
metrics = ("htm_gl_t1_pct", "afs_gl_t1_pct", "uninsured_dom_pct", "noo_cre_totcap_pct")


def reports(path, **params):
    check(path == "financials", "stress uses FDIC financials")
    if params["filters"] == "ASSET:[500000000 TO *]":
        # A single large bank filing next quarter must not replace a full peer period.
        return [{"REPDTE": "20261231"}, {"REPDTE": "20260930"}, {"REPDTE": "20260930"}]
    if params["filters"] == "REPDTE:20260930":
        check(params["sort_by"] == "ASSET" and params["sort_order"] == "DESC", "largest banks first")
        return [jpm, key, zions]
    if params["filters"] == "CERT:17534":
        return [key, dict(key, REPDTE="20260630", SCHF=key["SCHA"]), dict(key, REPDTE="bad"), zions]
    raise AssertionError(params)


with patch.object(c, "cached_disk", side_effect=lambda name, ttl, fn: fn()), patch.object(banks, "_fdic", reports):
    board = c.dispatch("bank_stress_board", {})
    check_as_of("bank_stress_board", board, "2026-09-30", "early next-quarter filing")
    check(board["sources"] == c.static_sources("bank_stress_board") == [banks.FDIC_SRC],
          "peer quarter anchored to major bank filings, FDIC only")
    check("prior quarter" in board["notes"][0], "explain incomplete major bank filings")
    check([r["cert"] for r in board["results"]] == ["628", "17534", "2270"], "FDIC certificate preserved")
    for row in board["results"]:
        values = tuple(round(row[k], n) for k, n in zip(metrics, (2, 2, 1, 1)))
        check(values == expected[row["cert"]], f"Q3 2026 HTM, AFS, uninsured domestic and NOO CRE for {row['cert']}")
    check([r["uninsured_global_pct"] for r in board["results"]] == [70.75, None, None]
          and board["results"][0]["assets_bn"] == 4174.631, "foreign deposits added only for global share, assets in USD bn")
    history = c.dispatch("bank_stress", {"cert": "17534"})
    check_as_of("bank_stress", history, "2026-09-30", "certificate")
    check(history["sources"] == c.static_sources("bank_stress", {"cert": "17534"})
          == [banks.FDIC_SRC], "direct certificate bypasses FFIEC")
    check(history["data"][0]["x"] == ["2026-06-30", "2026-09-30"] and history["data"][0]["y"] == [0, -4.42]
          and history["layout"]["yaxis"]["ticksuffix"] == "%", "chart preserves zero and plots quarter ends in order")
    with patch.object(banks, "holding_company", return_value={"rssd_id": "1"}), patch.object(banks, "lead_bank", return_value=key):
        ticker = c.dispatch("bank_stress", {"symbol": "KEY"})
        check_as_of("bank_stress", ticker, "2026-09-30", "ticker")
        check(ticker["data"] == history["data"] and ticker["sources"] == c.static_sources("bank_stress")
              == [banks.FFIEC_SRC, banks.FDIC_SRC], "ticker resolves to the same insured bank")
    for params in ({"cert": "628 OR *"}, {"cert": "628", "symbol": "KEY"}):
        try:
            c.dispatch("bank_stress", params)
            check(False, "invalid or ambiguous stress lookup")
        except c.CompositeError as exc:
            check(exc.kind == "input", "reject invalid certificate or two identifiers")

with patch.object(c, "cached_disk", side_effect=lambda name, ttl, fn: fn()):
    cohort = [{"REPDTE": "20260930"}] * 8 + [{"REPDTE": "20260630"}] * 9
    with patch.object(banks, "_fdic", side_effect=[cohort, [key]]):
        check_as_of("bank_stress_board", c.dispatch("bank_stress_board", {}), "2026-09-30",
                    "one bank dropping below $500bn allows a new quarter")

    blank = dict(CERT=17534, NAME="NO RATIOS", REPDTE="20261231")
    sparse = [blank, key, dict(blank, REPDTE="20260630"), dict(key, REPDTE="20260331")]
    with patch.object(banks, "_fdic", return_value=sparse):
        chart = banks.bank_stress(cert=17534)
        check(chart["as_of"] == "2026-09-30" and "2026-09-30" in chart["layout"]["annotations"][0]["text"],
              "the most recent plotted quarter dates both the annotation and history")
        check(chart["data"][0]["y"] == [-4.42, None, -4.42, None] and "markers" in chart["data"][0]["mode"],
              "isolated quarters remain visible on both sides of a gap")

    for company in ({}, {"rssd_id": None}, {"rssd_id": " "}):
        with patch.object(banks, "holding_company", return_value=company), patch.object(banks, "lead_bank") as lookup:
            refused("bank_stress", {"symbol": "KEY"}, "upstream")
            check(not lookup.called, "missing RSSD never reaches FDIC")

refused("bank_stress", {"symbol": "7203.T"}, "not_covered")
with patch.object(c, "cached_disk", side_effect=lambda name, ttl, fn: fn()), patch.object(banks, "_fdic", return_value=[]) as empty:
    try:
        c.dispatch("bank_stress_board", {})
        check(False, "a missing major bank quarter must not fall back to an unfiltered date")
    except c.CompositeError as exc:
        check(exc.kind == "upstream" and empty.call_count == 1, "missing major bank reports fail closed")

for changes in (dict(ASSET=999999), dict(DEPUNINS=None), dict(DEPDOM=0, DEP=0)):
    ratios = banks.stress_row(dict(jpm, **changes))
    check(ratios["uninsured_dom_pct"] is None and ratios["uninsured_global_pct"] is None,
          "unreported or undefined uninsured shares are blank")
check(banks.stress_row(dict(key, ASSET=1000000, DEPUNINS=0))["uninsured_dom_pct"] == 0, "zero reported at $1bn is valid")
for changes in (dict(RBCT1J=0, RBCT2=0), dict(SCHA=None, SCAF=None, LNRENROT=None)):
    ratios = banks.stress_row(dict(key, **changes))
    check(all(ratios[k] is None for k in ("htm_gl_t1_pct", "afs_gl_t1_pct", "noo_cre_totcap_pct")),
          "zero capital and incomplete amounts cannot produce a ratio")
# A-S1: SCAF - SCAA must never be contaminated by RC 2.c equity securities or CECL HTM ACL inside SC.
check("SCAF" in banks.STRESS_FIELDS.split(",") and "SC" not in banks.STRESS_FIELDS.split(","),
      "STRESS_FIELDS requests SCAF (RC 2.b AFS fair value) instead of total securities SC")
# Hand-computed AmEx NB sign-flip case: SC - SCHA - SCAA = +38,300 (+0.20%), true SCAF - SCAA = -72,700 (-0.38%).
amex = dict(CERT=27471, NAME="AMERICAN EXPRESS NATIONAL BANK", REPDTE="20260930", ASSET=150000000,
            SC=11500000, SCHA=500000, SCHF=490000, SCAA=10961700, SCAF=10889000, RBCT1J=19130000, RBCT2=0)
amex_row = banks.stress_row(amex)
check(amex_row["afs_gl_t1_pct"] == -0.38 and amex_row["htm_gl_t1_pct"] == -0.05,
      f"AFS uses SCAF - SCAA (-0.38%), not SC - SCHA - SCAA (+0.20%) ({amex_row['afs_gl_t1_pct']})")
# CECL HTM ACL case where SC - SCHA < SCAF: SCAF - SCAA stays exact and independent of SCHA.
cecl = dict(amex, CERT=7213, SC=10000000, SCHA=None, SCHF=None, SCAA=10000000, SCAF=9500000, RBCT1J=10000000)
cecl_row = banks.stress_row(cecl)
check(cecl_row["afs_gl_t1_pct"] == -5.0 and cecl_row["htm_gl_t1_pct"] is None,
      "missing HTM cost blanks only HTM, leaving SCAF - SCAA exact (-5.0%)")
# Bank acronym capitalization in _title()
check(banks._title("JPMORGAN CHASE BANK NA") == "JPMorgan Chase Bank, N.A."
      and banks._title("BANK OF AMERICA, N.A.") == "Bank Of America, N.A."
      and banks._title("AMERICAN EXPRESS NB") == "American Express NB"
      and banks._title("HSBC BANK USA NA") == "HSBC Bank USA, N.A."
      and banks._title("PNC BANK, NA") == "PNC Bank, N.A."
      and banks._title("ZIONS BCORP N A") == "Zions Bcorp, N.A."
      and banks._title("UBS BANK USA") == "UBS Bank USA",
      "bank acronym capitalization preserves JPMorgan, N.A., NB, USA, HSBC, PNC, UBS")
stress_cols = {col["field"]: col for col in xwidgets.widgets()["x_bank_stress_board"]["data"]["table"]["columnsDefs"]}
check(stress_cols["bank"]["renderFnParams"]["groupBy"] == {"paramName": "cert", "valueField": "cert"}
      and all(stress_cols[k]["suffix"] == "%" for k in (*metrics, "uninsured_global_pct"))
      and stress_cols["assets_bn"]["unit"] == "USD bn", "peer drill-down and displayed stress units")

# ---- curated charts: units and scales declared
ms = c.MACRO_SETS
check(ms["charge_offs"][1] == "%" and [x[1] for x in ms["charge_offs"][3]][-1] == "CORALACBS", "charge-offs in percent")
check(ms["bank_funding"][1] == " $tn" and all(x[2] == 1e-3 for x in ms["bank_funding"][3]), "H.8 $bn -> $tn")
check(ms["securitization"][1] == " $tn" and all(x[2] == 1e-6 for x in ms["securitization"][3]), "Z.1 $mn -> $tn")
check([x[1] for x in ms["problem_loans"][3]] == ["QBPLNTLNNCUR", "DRALACBS"], "noncurrent (FDIC) beside delinquent (Fed)")

# ---- bank_rssd: holding company lookup prefers is_bank_holding_company, copies cached dict, unknown ticker fails
saved = c.api, c.cached_disk
try:
    c.cached_disk = lambda name, ttl, fn: fn()
    c.api = lambda base, path, **kw: (
        [{"rssd_id": "999", "legal_name": "SUB BANK", "is_bank_holding_company": False},
         {"rssd_id": "1120754", "legal_name": "WELLS FARGO & COMPANY", "is_bank_holding_company": True}]
        if kw.get("ticker") == "WFC" else []
    )
    r = banks.bank_rssd(symbol="wfc")
    check(r["symbol"] == "WFC" and r["rssd_id"] == "1120754" and r["name"] == "WELLS FARGO & COMPANY"
          and r["sources"] == [banks.FFIEC_SRC], "bank_rssd prefers BHC row and returns FFIEC source")
    try:
        banks.bank_rssd(symbol="AAPL")
        check(False, "non-bank ticker must fail bank_rssd")
    except c.CompositeError as e:
        check("No U.S. bank holding company found for 'AAPL'" in str(e), "bank_rssd non-bank error")
finally:
    c.api, c.cached_disk = saved

# An FDIC certificate belongs to an insured subsidiary, not its top holder.
cols = {col["field"]: col for col in xwidgets.widgets()["x_bank_ndfi_leaders"]["data"]["table"]["columnsDefs"]}
check(cols["bank"]["renderFnParams"]["groupBy"] == {"paramName": "cert", "valueField": "cert"},
      "bank click uses the certificate, never a guessed ticker")
saved = banks._fdic, c.cached_disk
try:
    c.cached_disk = lambda name, ttl, fn: fn()
    record = {"NAME": "Bank, NA", "CERT": 628, "ACTIVE": 1, "FED_RSSD": "852218", "RSSDHCR": "1039502",
              "NAMEHCR": "Holding Co", "ASSET": 2500, "REPDTE": "09/30/2026"}
    banks._fdic = lambda path, **p: [record] if path == "institutions" and p["filters"] == "CERT:628 AND ACTIVE:1" else []
    got = banks.bank_rssd(cert="628")
    check(got["cert"] == "628" and got["rssd_id"] == "852218" and got["holding_rssd_id"] == "1039502" and
          got["entity_type"] == "insured_bank" and got["name"] == "Bank, NA", "subsidiary and holding RSSDs are separate")
    check(got["assets_mn"] == 2.5 and got["as_of"] == "2026-09-30" and got["sources"] == [banks.FDIC_SRC],
          "2,500 thousand dollars = $2.5 million at the reported date")
    check(c.static_sources("bank_rssd", {"cert": "628"}) == [banks.FDIC_SRC], "certificate lookup uses FDIC")
    for changed in ({"CERT": 629}, {"ACTIVE": 0}, {"FED_RSSD": None}, {"FED_RSSD": "0"}):
        banks._fdic = lambda path, **p: [dict(record, **changed)]
        try:
            banks.bank_rssd(cert=628)
            check(False, "a missing or mismatched bank must not resolve to the parent")
        except c.CompositeError:
            check(True, "unverified subsidiary refused")
    for args in ({"cert": "628 OR *"}, {"cert": ""}, {"cert": "628", "symbol": "JPM"}):
        try:
            banks.bank_rssd(**args)
            check(False, "invalid or ambiguous lookup must fail")
        except c.CompositeError as exc:
            check(exc.kind == "input", "invalid or ambiguous identifier is an input error")
finally:
    banks._fdic, c.cached_disk = saved

# ---- bank supervisors' monitor: its own feed set, kept out of the general official monitor, every line shown
check(set(news.BANK_REGULATORS) == {"fed_bankreg", "fed_enforce", "occ", "fsb", "ecb_ssm", "eba"} and not set(news.BANK_REGULATORS) & set(news.OFFICIAL), "regulator feeds")
check(news.REGIONS["banks"][1] == news.BANK_REGULATORS and any(o["value"] == "banks" for o in news.FEED_OPTIONS), "monitor choice offered")
check("bank_failures" in c.ROUTES and "bank_quality" in c.ROUTES and "bank_rssd" in c.ROUTES
      and c.static_sources("bank_quality")[1]["name"] == "FDIC"
      and c.static_sources("bank_rssd")[0]["name"] == "FFIEC NIC", "routes and static sources")
done("test_banks")
