"""Structured credit (terminal/composite/credit/, terminal/securitized_math.py): pool math against closed forms, every view
on canned source answers with hand-computed figures, the four macro presets, the wiring (routes, providers, contract,
cards, dashboard placement). Offline: every outbound call is answered by a fixture."""

import csv
import datetime as dt
import io
import re
import urllib.parse
import zipfile

from _common import check, check_as_of, done, refused
from _fixtures import no_retry_delays, serve

import composite as C  # noqa: E402
import securitized_math as SM  # noqa: E402
from composite.core import contract as K  # noqa: E402
from composite.core import http as HTTP  # noqa: E402
from composite.credit import bank_ndfi as BN, dealers as DE, holders as HO, pipeline as PI  # noqa: E402

TODAY = "2026-12-13"


def near(a, b, tol=1e-6):
    return a is not None and b is not None and abs(a - b) <= tol


def reset():
    """Forget every cached answer (memory and the disk copies this suite's views write)."""
    C._cache.clear()
    C._backoff.clear()
    C.reset_outbound()
    if C.CACHE_DIR.exists():
        for p in C.CACHE_DIR.glob("*.json"):
            if p.name.startswith(("credit_", "nyfed_pd_")):
                p.unlink()


def run(route, **params):
    reset()
    return C.dispatch(route, {k: str(v) for k, v in params.items()})


def err(route, params):
    reset()
    with serve({}) as rec:
        try:
            C.dispatch(route, dict(params))
        except C.CompositeError as e:
            return K.kind_of(e), str(e), rec.calls
    return None, "", 0


def trace_by(out):
    return {t["name"].split("  ")[0]: t for t in out["data"]}


# ================================================================ pool math (closed forms)
check(near(SM.smm(6), 1 - 0.94 ** (1 / 12), 1e-12) and near(SM.smm(6), 0.005143013, 1e-9), "SMM of 6 CPR = 0.5143%")
check(near(SM.mdr(12), 0.010596241, 1e-9), "MDR of 12 CDR = 1.0596%")
check(SM.psa_cpr(1, 100) == 0.2 and near(SM.psa_cpr(10, 150), 3.0, 1e-12) and SM.psa_cpr(40, 100) == 6.0, "PSA ramp: 0.2% in month 1, 6% from month 30")
check(SM.psa_cpr(0, 100) == 0.0 and SM.psa_cpr(30, 200) == 12.0, "PSA ramp ends at month 30 (200 PSA = 12 CPR)")
check(near(SM.bey_from_monthly(0.01), 12.304030120, 1e-8) and near(SM.monthly_from_bey(12.304030120200027), 0.01, 1e-12), "1%/month = 12.30403% bond-equivalent")

# 12 months at 12% gross, no servicing, no prepayment, no default: level payment 8.884879 per 100; principal of month t is
# pmt x 1.01^-(13-t), WAL 0.551546 years; priced at its own 12.30403% BEY it is worth 100.
pool12 = SM.pool_cashflows(12, 12, 0, 0, 0, 0)
check(len(pool12) == 12 and all(near(m["cf"], 8.884878868, 1e-8) for m in pool12), "level payment 8.884879 per 100 a month")
check(all(near(m["principal"], 8.884878868 * 1.01 ** -(13 - m["month"]), 1e-8) for m in pool12), "principal of month t = pmt x 1.01^-(13-t)")
check(near(SM.wal([m["principal"] for m in pool12]), 0.551545535, 1e-8), "WAL 0.55155 years")
check(near(SM.price_at([m["cf"] for m in pool12], 12.304030120), 100.0, 1e-7), "price 100.000 at 12.30403% BEY")
check(near(SM.yield_at([m["cf"] for m in pool12], 100.0), 12.304030120, 1e-6), "yield 12.30403% at par")
check(SM.wal([0, 0]) is None and SM.window([0, 0]) is None and SM.window([0, 1, 2, 0]) == (2, 3), "WAL / window of no principal is blank")
check(SM.yield_at([0.0, 0.0], 100) is None and SM.yield_at([], 100) is None, "no cash flow, no yield")

# one month, 12 CDR, 40% severity: default 100 x MDR, loss 0.4 x default = 0.42385% of face; principal 100 - loss
one = SM.pool_cashflows(6, 1, 0, 0, 12, 40)
mdr12 = 1 - 0.88 ** (1 / 12)
check(len(one) == 1 and near(one[0]["loss"], 40 * mdr12, 1e-12) and near(one[0]["principal"], 100 - 40 * mdr12, 1e-9), "one-month pool: loss 0.42385, principal 99.57615")
check(near(one[0]["interest"], (100 - 100 * mdr12) * 0.005, 1e-12), "a defaulted loan pays no interest")
tr = SM.tranche_cashflows(one, 10, 6, 0)
check(near(tr["B"]["writedown"][0], 0.423849641, 1e-8) and tr["A"]["writedown"][0] == 0, "losses write Sub B down first")
check(near(tr["A"]["principal"][0], 90.0, 1e-12) and near(tr["B"]["principal"][0], 9.576150359, 1e-8), "principal pays Senior A first: A 90, B 9.57615")
a1 = SM.analyze(6, 1, 0, 0, 12, 40, price=100, sub_pct=10)
check(near(a1["B"]["loss_pct"], 4.238496414, 1e-8) and a1["A"]["loss_pct"] == 0 and near(a1["pool"]["loss_pct"], 0.423849641, 1e-8), "B loses 4.2385% of its face, A nothing")
wipe = SM.analyze(6, 12, 0, 0, 100, 100, price=100, sub_pct=10)
check(near(wipe["B"]["loss_pct"], 100.0, 1e-9) and near(wipe["A"]["loss_pct"], 100.0, 1e-9) and wipe["pool"]["wal"] is None, "100 CDR at 100% severity wipes out both tranches")
check(wipe["pool"]["yield"] is None and wipe["B"]["yield"] is None, "nothing received: no yield (blank, not a number)")

# a single cash flow one month out at 6% BEY: modified duration (1/12)/(1+y/2) = 0.0809061, convexity (7/144)/(1+y/2)^2 = 0.0458206
single = SM.analyze(6, 1, 0, 0, 0, 0, ytm=6)
check(near(single["pool"]["yield"], 6.0, 1e-12) and near(single["pool"]["mod_duration"], 0.080906149, 1e-6), "duration of one cash flow 0.080906")
check(near(single["pool"]["convexity"], 0.045820634, 1e-4), "convexity of one cash flow 0.045821")
check(near(single["pool"]["price"], 100.5 / 1.03 ** (1 / 6), 1e-9), "price = 100.5 discounted one month at 6% BEY")

# contrasting inputs: faster prepayment shortens the life, more defaults lose more principal, a discount price yields more
slow, fast = SM.analyze(6.5, 360, 0.5, 100, 0, 35, price=100), SM.analyze(6.5, 360, 0.5, 400, 0, 35, price=100)
check(fast["pool"]["wal"] < slow["pool"]["wal"] - 3 and fast["pool"]["mod_duration"] < slow["pool"]["mod_duration"], f"400 PSA shorter than 100 PSA ({fast['pool']['wal']:.2f} vs {slow['pool']['wal']:.2f} y)")
lo_d, hi_d = SM.analyze(6.5, 360, 0.5, 150, 1, 35, price=100), SM.analyze(6.5, 360, 0.5, 150, 8, 35, price=100)
check(hi_d["pool"]["loss_pct"] > 4 * lo_d["pool"]["loss_pct"] > 0 and hi_d["pool"]["yield"] < lo_d["pool"]["yield"], "8 CDR loses more and yields less than 1 CDR")
par, disc = SM.analyze(6.5, 360, 0.5, 150, 0, 35, price=100), SM.analyze(6.5, 360, 0.5, 150, 0, 35, price=95)
check(near(par["pool"]["yield"], 6.075502, 1e-5) and disc["pool"]["yield"] > par["pool"]["yield"] + 0.5, "at par a 6% net pool yields 6.0755% BEY; at 95 more")
check(SM.finite_or_none(float("nan")) is None and SM.finite_or_none(1.23456, 2) == 1.23, "non-finite figures are blank")

# ================================================================ /x/mbs_pricer
out = run("mbs_pricer")
check(out.get("as_of_na") == K.UNDATED["mbs_pricer"] and not out.get("as_of"), "mbs_pricer: undated (a calculation, not market data)")
check([s["name"] for s in out["sources"]] == ["Terminal"], "mbs_pricer: named as the Terminal's calculation")
check(out["content"].startswith("### Pass-through: 6.5% WAC, 6% net, 360 months"), "pass-through title states coupon, net and term")
check("Pool price by prepayment speed and yield move" in out["content"] and "Pool yield / principal loss at price" in out["content"], "both scenario tables")
check(len(out["results"]) == 1 and out["results"][0]["tranche"] == "pool" and near(out["results"][0]["price"], 100.0, 1e-9), "pass-through: one result row at 100")
check(set(out["results"][0]) - {"tranche"} <= set(K.COLUMNS["mbs_pricer"]), "every number the pricer returns has a declared unit")
y_par = out["results"][0]["yield"]
out2 = run("mbs_pricer", sub_pct=10, cdr=2, price=98)
names = [r["tranche"] for r in out2["results"]]
check(names == ["pool", "senior_a", "sub_b"] and "Two-tranche sequential pay" in out2["content"], "two tranches: pool, Senior A, Sub B")
r2 = {r["tranche"]: r for r in out2["results"]}
check(r2["senior_a"]["loss_pct"] == 0 and r2["sub_b"]["loss_pct"] > 40 and r2["senior_a"]["yield"] > r2["pool"]["yield"] > r2["sub_b"]["yield"],
      f"2 CDR: Sub B absorbs the loss ({r2['sub_b']['loss_pct']:.1f}%), Senior A yields most")
check(r2["senior_a"]["wal"] < r2["pool"]["wal"] < r2["sub_b"]["wal"], "Senior A pays down first, Sub B last")
check("Sub B yield / principal loss at price 98.00" in out2["content"] and "10% subordination" in out2["content"], "tranche table and enhancement stated")
out3 = run("mbs_pricer", ytm=6)
check(near(out3["results"][0]["yield"], 6.0, 1e-9) and out3["results"][0]["price"] > 100 and y_par > 6.0, "a 6% yield on a 6% net pool prices above par")
for bad, what in (({"wac": "abc"}, "a word for the coupon"), ({"wac": "6.5", "servicing": "7"}, "servicing above the coupon"),
                  ({"psa": "5000"}, "an impossible speed"), ({"wam": "0"}, "a zero term")):
    kind, msg, calls = err("mbs_pricer", bad)
    check(kind == "input" and calls == 0 and msg, f"mbs_pricer: {what} is an input error ({kind}: {msg[:60]})")


# ================================================================ /x/credit_holders (Fed Z.1 bulk ZIP, ECB FVC)
# private credit F.4.4, millions of dollars: 2026:Q3 (probe figures), 2026:Q2, 2015:Q4; 1945:Q4 all zero; 2026:Q4 not yet out
PC = {"FL453067203.Q": (474523, 460000, 50000), "FL443067205.Q": (558864, 540000, 100000), "FL263067205.Q": (389482, 380000, 30000),
      "FL463067205.Q": (76077, 70000, 0), "FL673067205.Q": (59662, 50000, 20000), "FL893067205.Q": (1558608, 1500000, 200000)}
QUARTERS = ["1945:Q4", "2015:Q4", "2026:Q2", "2026:Q3", "2026:Q4"]


def z1_value(table, code, q):
    """The fixture figure ($mn): private credit from PC; elsewhere holder code k (1-based) = 1000k in 2026:Q3, 900k in
    2026:Q2, 500k in 2015:Q4; totals the sum of the holder codes (commercial mortgages 10% above it), reference line 5000."""
    if q == "1945:Q4":
        return "0"
    if q == "2026:Q4":
        return "ND"
    col = {"2026:Q3": 0, "2026:Q2": 1, "2015:Q4": 2}[q]
    if table == "F4_4_s":
        return str(PC[code][col])
    spec = next(p for p in HO.Z1.values() if p["table"] == table)
    codes = [c for _, cs in spec["holders"] for c in cs]
    mult = (1000, 900, 500)[col]
    if code in codes:
        return str(mult * (codes.index(code) + 1))
    if code == spec.get("total"):
        s = mult * len(codes) * (len(codes) + 1) // 2
        return str(round(s * 1.1) if table == "F4_5c_s" else s)
    return str(mult * 5)                                      # private_abs reference line


def z1_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for table, codes in HO.z1_codes().items():
            s = io.StringIO()
            w = csv.writer(s, lineterminator="\n")
            extra = ["FL999999999.Q"] + (["FL893065505.Q"] if table == "F4_5c_s" else [])   # an unused series; a repeated total
            w.writerow(["date"] + codes + extra)
            for q in QUARTERS:
                w.writerow([q] + [z1_value(table, c, q) for c in codes] + ["7"] + (["0"] if table == "F4_5c_s" else []))
            z.writestr(f"csv/{table}.csv", s.getvalue())
        z.writestr("data_dictionary/F4_4_s.txt", "FL453067203.Q\tBDCs\n")
    return buf.getvalue()


Z1_ZIP = z1_zip()
with serve({r"federalreserve\.gov/releases/z1/": Z1_ZIP}) as rec:
    reset()
    out = C.dispatch("credit_holders", {"preset": "private_credit", "view": "share", "range": "10Y", "today": TODAY})
    tr = trace_by(out)
    check(list(tr) == ["BDCs", "Private debt funds", "Rest of the world", "Interval & tender-offer funds", "ABS issuers (CLOs)"], "private credit: five holders")
    check(tr["BDCs"]["y"][-3:-1] == [30.67, 30.45] and tr["Private debt funds"]["y"][-2] == 35.86, "BDC share 30.45% at 2026-09-30 (474,523 / 1,558,608), 30.67% the quarter before")
    check([tr[k]["y"][-2] for k in ("Rest of the world", "Interval & tender-offer funds", "ABS issuers (CLOs)")] == [24.99, 4.88, 3.83], "the other holders' shares")
    check(tr["BDCs"]["y"][-1] is None and tr["BDCs"]["x"][-1] == "2026-12-31", "a quarter not yet published stays blank ('ND')")
    check_as_of("credit_holders", out, "2026-09-30", "private credit share")
    check(tr["BDCs"]["name"].endswith("30.4%") or tr["BDCs"]["name"].endswith("30.5%"), "the legend carries the latest share")
    check(out["units"] == {"share": "pct", "level": "usd_bn"} and out["currency"] == "USD" and out["basis"].startswith("Book value (FL)"), "units, currency and FL basis declared")
    check(out["notes"][0] == out["basis"] and out["layout"]["yaxis"]["range"] == [0, 100], "basis first in the notes; share axis 0-100")
    check(out["controls"] == {"freq": "quarterly", "ranges": ["5Y", "10Y", "20Y", "MAX"], "range": "10Y"}, "range control")
    check(not any("add up to" in n for n in out["notes"]), "holders add up to the total: no note")

    out = C.dispatch("credit_holders", {"preset": "private_credit", "view": "level", "range": "MAX", "today": TODAY})
    tr = trace_by(out)
    check(tr["BDCs"]["x"][0] == "2015-12-31", "MAX starts at the first quarter with figures (the all-zero 1945 rows are skipped)")
    check(tr["BDCs"]["y"][:4] == [50.0, 460.0, 474.523, None], "levels in USD bn: $mn / 1,000")
    check(tr["Total outstanding (line)"]["y"][2] == 1558.608 and tr["Total outstanding (line)"]["line"]["dash"] == "dot", "total line $1,558.6 bn, dotted")
    check(tr["Interval & tender-offer funds"]["y"][0] == 0.0, "a zero holder is zero, not blank")
    check_as_of("credit_holders", out, "2026-09-30", "private credit level")
    check(rec.calls == 1, f"the Z.1 file is read once for both views ({rec.calls} requests)")

    out = C.dispatch("credit_holders", {"preset": "private_credit", "view": "share", "range": "5Y", "today": TODAY})
    check(trace_by(out)["BDCs"]["x"] == ["2026-06-30", "2026-09-30", "2026-12-31"], "5Y keeps the quarters since 2021-12-13")

    out = C.dispatch("credit_holders", {"preset": "agency_mbs", "view": "share", "range": "10Y", "today": TODAY})
    last = [t["y"][-2] for t in out["data"]]
    check(len(last) == 8 and abs(sum(last) - 100) < 0.05, f"agency holders' shares add up to 100% ({sum(last):.2f})")
    check("market value (LM)" in out["basis"] and "book value (FL)" in out["basis"], "agency basis names LM and FL")

    out = C.dispatch("credit_holders", {"preset": "cre_mortgages", "view": "level", "range": "10Y", "today": TODAY})
    check(any(n == "The holders listed add up to $153 bn against a total of $168 bn at 2026-09-30." for n in out["notes"]),
          "a total the holders do not reach is said (and the first of a repeated column is read)")

    out = C.dispatch("credit_holders", {"preset": "private_abs", "view": "level", "range": "10Y", "today": TODAY})
    tr = trace_by(out)
    check(tr["ABS issuers' bonds outstanding (book) (line)"]["y"][-2] == 5.0 and tr["Life insurers (general accounts)"]["y"][-2] == 1.0, "private ABS: reference line and holders")
    out = C.dispatch("credit_holders", {"preset": "private_abs", "view": "share", "range": "10Y", "today": TODAY})
    check(trace_by(out)["Life insurers (general accounts)"]["y"][-2] == 4.76 and len(out["data"]) == 6, "shares of the six holders listed (1,000 / 21,000)")

    out = C.dispatch("credit_holders", {"preset": "abs_collateral", "view": "level", "range": "10Y", "today": TODAY})
    tr = trace_by(out)
    check(tr["Trade receivables & consumer credit"]["y"][-2] == 13.0 and tr["Total outstanding (line)"]["y"][-2] == 55.0, "S.125: a two-code bucket adds its codes")

check(HO.quarter_end("2026:Q3") == "2026-09-30" and HO.quarter_end("2025-Q4") == "2025-12-31" and HO.quarter_end("2026:Q5") is None, "quarter labels")
try:
    HO.parse_z1_csv("date,FL1.Q\n2026:Q3,1\n", ["FL2.Q"])
    check(False, "a series missing from the Z.1 file is an error")
except C.CompositeError as e:
    check(K.kind_of(e) == "upstream" and "FL2.Q" in str(e), "a series missing from the Z.1 file is an upstream error")

# ECB FVC (millions of euro): 2026-Q2 total 1,400,000 = banks 1,000,000 + non-banks 200,000 + non-euro 110,000 + NFCs 40,000 + gov 50,000
FVC_ROWS = {("F", "A20", "00"): (1300000, 1400000), ("F", "A20", "E1"): (900000, 1000000), ("F", "A20", "E2"): (50000, 50000),
            ("F", "A20", "E3"): (200000, 200000), ("F", "A20", "E4"): (40000, 40000), ("F", "A20", "R0"): (110000, 110000),
            ("T", "T00", "ZZ"): (2400000, 2500000), ("S", "T00", "ZZ"): (80000, 90000), ("F", "T00", "ZZ"): (2600000, 2700000)}


def fvc_csv(named=True):
    head = "KEY,FREQ,REF_AREA,ADJUSTMENT,FVC_REP_SECTOR,FVC_ITEM,MATURITY_ORIG,DATA_TYPE,COUNT_AREA,BS_COUNT_SECTOR,FVC_ORI_SECTOR,CURRENCY_TRANS,BS_SUFFIX,TIME_PERIOD,OBS_VALUE"
    lines = [head if named else "KEY,TIME_PERIOD,OBS_VALUE"]
    for (s, i, o), vals in FVC_ROWS.items():
        key = f"FVC.Q.U2.N.{s}.{i}.A.1.A1.0000.{o}.Z01.E"
        for q, v in zip(("2026-Q1", "2026-Q2"), vals):
            lines.append(f"{key},Q,U2,N,{s},{i},A,1,A1,0000,{o},Z01,E,{q},{v}" if named else f"{key},{q},{v}")
    return "\n".join(lines) + "\n"


check(HO.parse_fvc_csv(fvc_csv(False)) == HO.parse_fvc_csv(fvc_csv(True)) and HO.parse_fvc_csv(fvc_csv())[("F", "A20", "E1")]["2026-06-30"] == 1000000,
      "FVC: the originator is read by column name, or from the series key")
with serve({r"data-api\.ecb\.europa\.eu/service/data/FVC/": fvc_csv()}) as rec:
    reset()
    out = C.dispatch("credit_holders", {"preset": "euro_fvc", "view": "share", "range": "5Y", "today": TODAY})
    tr = trace_by(out)
    check([tr[k]["y"][-1] for k in tr] == [71.43, 14.29, 7.86, 2.86, 3.57], "euro FVC shares: banks 71.43%, non-banks 14.29%, non-euro 7.86%, NFCs 2.86%, gov 3.57%")
    check(list(tr)[-1] == "Euro-area general government", "the fifth official ECB originator (E2) avoids negative statistical residuals")
    check(out["currency"] == "EUR" and out["units"]["level"] == "eur_bn" and [s["name"] for s in out["sources"]] == ["ECB"], "euro FVC: EUR bn, named ECB")
    check(any("€90.0 bn of €2,700.0 bn FVC total assets (3.3%) at 2026-06-30" in n for n in out["notes"]), "synthetic FVCs' share of all FVC assets")
    check_as_of("credit_holders", out, "2026-06-30", "euro FVC share")
    out = C.dispatch("credit_holders", {"preset": "euro_fvc", "view": "level", "range": "5Y", "today": TODAY})
    tr = trace_by(out)
    check(tr["Euro-area banks (MFIs)"]["y"] == [900.0, 1000.0] and tr["Euro-area general government"]["y"] == [50.0, 50.0], "levels in EUR bn")
    check(tr["Traditional FVCs: total assets (line)"]["y"][-1] == 2500.0 and tr["Synthetic FVCs: total assets (line)"]["y"][-1] == 90.0, "traditional and synthetic FVC lines")
    check(out["layout"]["yaxis"]["tickprefix"] == "€", "euro axis")
    check_as_of("credit_holders", out, "2026-06-30", "euro FVC level")
    check(rec.calls == 1, "the ECB file is read once")
kind, msg, calls = err("credit_holders", {"preset": "corporate_bonds"})
check(kind == "input" and calls == 0, f"credit_holders: an unknown market is an input error ({msg[:50]})")
check([s["name"] for s in C.static_sources("credit_holders", {"preset": "euro_fvc"})] == ["ECB"]
      and [s["name"] for s in C.static_sources("credit_holders", {})] == ["Federal Reserve"], "static sources per market")

# ================================================================ /x/dealer_securitized (NY Fed primary dealers, $mn)
PD = {"PDPOSABS-TOT": {"2018-06-06": "9000", "2026-11-25": "11000", "2026-12-02": "11719"},
      "PDPOSABS-ALB": {"2026-11-25": "3800", "2026-12-02": "3871"}, "PDPOSABS-CCB": {"2026-12-02": "500"},
      "PDPOSABS-SLB": {"2026-12-02": "432"}, "PDPOSABS-OAB": {"2026-12-02": "6916"},
      "PDPOSMBS-TOT": {"2026-12-02": "110524"}, "PDPOSMBSFGS-TBA": {"2026-12-02": "-436964"}, "PDPOSMBSFGS-ST": {"2026-12-02": "458438"},
      "PDPOSMBSFGS-OR": {"2026-12-02": "57828"},                    # agency CMBS (PDPOSMBSFGS-C) not answering
      "PDPOSMBSNA-R": {"2026-11-18": "8500", "2026-11-25": "8649"}, "PDPOSMBSNA-O": {"2026-11-25": "6441"}}


def pd_answer(url):
    key = re.search(r"/api/pd/get/([A-Z0-9\-]+)\.json", url).group(1)
    if key not in PD:
        return "http5xx"                                      # down just now (a 404 would mean "no such series": complete)
    return {"pd": {"timeseries": [{"asofdate": d, "keyid": key, "value": v} for d, v in PD[key].items()]}}


with serve({r"markets\.newyorkfed\.org/api/pd/get/": pd_answer}), no_retry_delays():
    out = run("dealer_securitized", group="abs", range="1Y", today=TODAY)
    tr = trace_by(out)
    check(tr["Total ABS"]["y"] == [11.0, 11.719] and tr["Total ABS"]["name"] == "Total ABS  +11.7bn", "ABS total $11.719 bn ($11,719 mn)")
    check(round(sum(tr[k]["y"][-1] for k in ("Auto loans", "Credit cards", "Student loans", "Other ABS")), 3) == 11.719, "the four ABS lines add up to the total")
    check(tr["Total ABS"]["line"]["width"] > tr["Auto loans"]["line"]["width"], "the total is drawn heavier")
    check(out["layout"]["shapes"] == [] and out["units"] == {"net_position": "usd_bn"} and out["controls"]["freq"] == "weekly", "1Y: no reporting-form break in range")
    check_as_of("dealer_securitized", out, "2026-12-02", "abs")
    out = run("dealer_securitized", group="abs", range="10Y", today=TODAY)
    check(trace_by(out)["Total ABS"]["x"][0] == "2018-06-06" and [s["x0"] for s in out["layout"]["shapes"]] == ["2022-01-05", "2024-07-03"], "10Y: 2018 data and two dotted breaks")
    out = run("dealer_securitized", group="agency_mbs", range="1Y", today=TODAY)
    tr = trace_by(out)
    check(tr["TBAs"]["y"] == [-436.964] and tr["TBAs"]["name"] == "TBAs  -437.0bn", "a TBA short is below zero")
    check(out.get("status") == "partial" and any("Agency CMBS" in n for n in out["notes"]), "a series not answering: partial, named in the notes")
    check(any("TBAs and specified pools" in n for n in out["notes"]), "agency: the 2022 TBA split is said")
    check_as_of("dealer_securitized", out, "2026-12-02", "agency")
    out = run("dealer_securitized", group="non_agency", range="3Y", today=TODAY)
    check(set(trace_by(out)) == {"Non-agency residential MBS", "Non-agency CMBS"}, "non-agency: residential and commercial")
    check_as_of("dealer_securitized", out, "2026-11-25", "non-agency, a week older")
kind, msg, calls = err("dealer_securitized", {"group": "corporates"})
check(kind == "input" and calls == 0, "dealer_securitized: an unknown group is an input error")
check(DE.parse_pd({"pd": {"timeseries": [{"asofdate": "2026-12-02", "keyid": "X", "value": "*"}, {"asofdate": "2026-11-25", "keyid": "X", "value": "1500"}]}}, "X")
      == [("2026-11-25", 1.5)], "a starred (withheld) figure is dropped; $mn -> $bn")

# ================================================================ /x/abs_pipeline (SEC EDGAR full-text search, Form ABS-15G)


def hit(adsh, name, date, items, doc="exh99.htm", cik="0002169957"):
    return {"_id": f"{adsh}:{doc}", "_source": {"ciks": [cik], "display_names": [name], "file_date": date, "form": "ABS-15G",
                                               "adsh": adsh, "items": items}}


HITS30 = [hit("0002169957-26-000002", "PRP Depositor 2026-RCF7, LLC  (CIK 0002169957)", "2026-12-11", ["2.01"]),
          hit("0001004158-26-000101", "GS Mortgage Securities Corp II  (CIK 0001004158)", "2026-12-10", ["2.01"], cik="0001004158"),
          hit("0001259380-26-000007", "CarMax Auto Funding LLC  (CIK 0001259380)", "2026-12-09", ["2.01"], cik="0001259380"),
          hit("0002100001-26-000001", "KREF 2026-FL5 CLO Ltd  (CIK 0002100001)", "2026-12-08", ["1.03"], cik="0002100001"),
          hit("0002100002-26-000003", "Vantage Data Centers Issuer, LLC  (CIK 0002100002)", "2026-12-05", ["2.01"], cik="0002100002"),
          hit("0001026214-26-000050", "FEDERAL HOME LOAN MORTGAGE CORP  (FMCC)  (CIK 0001026214)", "2026-11-20", ["1.02"], cik="0001026214"),
          hit("0002169957-26-000002", "PRP Depositor 2026-RCF7, LLC  (CIK 0002169957)", "2026-12-11", ["2.01"], doc="exh99-2.htm"),
          hit("0002100003-26-000004", "Affirm Asset Securitization Trust 2026-Z  (CIK 0002100003)", "2026-11-18", ["2.01"], cik="0002100003"),
          hit("0002100004-26-000002", "EquipmentShare.com Inc  (CIK 0002100004)", "2026-11-17", ["2.01"], cik="0002100004"),
          hit("0002100005-26-000001", "CCC Depositor LLC  (CIK 0002100005)", "2026-11-15", ["2.01"], cik="0002100005")]
HITS90 = [hit(f"0003000000-26-{i:06d}", f"Sequoia Mortgage Trust 2026-{i}  (CIK 0003000000)", f"2026-{10 + i % 2}-{1 + i % 28:02d}" if i else "2026-12-04",
              ["2.01"], cik="0003000000") for i in range(150)]


def efts_answer(url):
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    if q.get("forms") != "ABS-15G":
        return "http404"
    src = {"2026-11-13": HITS30, "2026-09-14": HITS90}.get(q["startdt"], [])
    total = 180 if q["startdt"] == "2026-10-14" else len(src)
    if q["startdt"] == "2026-10-14":                      # 60 days: EDGAR counts 180 but serves one page
        src = HITS90[:100]
    page = src[int(q.get("from", 0)):int(q.get("from", 0)) + 100]
    return {"hits": {"total": {"value": total, "relation": "eq"}, "hits": page}}


with serve({r"efts\.sec\.gov/LATEST/search-index": efts_answer}) as rec:
    out = run("abs_pipeline", days=30, rule="new_issue", sector="all", today=TODAY)
    rows = out["results"]
    check([r["depositor"] for r in rows] == ["PRP Depositor 2026-RCF7, LLC", "GS Mortgage Securities Corp II", "CarMax Auto Funding LLC",
                                             "Vantage Data Centers Issuer, LLC", "Affirm Asset Securitization Trust 2026-Z", "EquipmentShare.com Inc",
                                             "CCC Depositor LLC"], "new issues (Item 2.01), newest first, one row per filing")
    check([r["asset_class"] for r in rows] == ["RMBS", "CMBS / CRE", "Auto", "Infrastructure / energy", "Consumer", "Equipment", "Other"], "asset class from the name")
    check(rows[0]["document_url"] == "https://www.sec.gov/Archives/edgar/data/2169957/000216995726000002/exh99.htm", "a link to the filed document on EDGAR")
    check(rows[0]["rule"] == "Rule 15Ga-2 due diligence (new issue)" and rows[0]["items"] == "2.01" and rows[0]["form"] == "ABS-15G", "rule, items and form")
    check(not any(k.startswith("_") for r in rows for k in r), "no internal fields in the rows")
    check(out["notes"][0] == PI.SCOPE_NOTE and "Cayman" in out["notes"][0], "the scope note (offshore BSL CLOs) comes first")
    check(any(n.startswith("By asset class (Rule 15Ga-2 due diligence (new issue)): ") and "RMBS 1" in n for n in out["notes"]), "counts by asset class")
    check(out["window"] == {"from": "2026-11-13", "to": "2026-12-13"} and [s["name"] for s in out["sources"]] == ["SEC EDGAR"], "window and source")
    check_as_of("abs_pipeline", out, "2026-12-11", "30 days")
    out = run("abs_pipeline", days=30, rule="repurchase", sector="all", today=TODAY)
    check([(r["depositor"], r["asset_class"], r["items"]) for r in out["results"]] == [("KREF 2026-FL5 CLO Ltd", "CLO / loan funds", "1.03"),
                                                                                       ("FEDERAL HOME LOAN MORTGAGE CORP", "RMBS", "1.02")],
          "repurchase demands (Items 1.0x), tickers and CIK stripped from the name")
    out = run("abs_pipeline", days=30, rule="all", sector="rmbs", today=TODAY)
    check([r["depositor"][:3] for r in out["results"]] == ["PRP", "FED"], "sector filter: RMBS across both rules")
    out = run("abs_pipeline", days=30, rule="new_issue", sector="clo", today=TODAY)
    check(out["results"] == [] and out["as_of"] == "2026-12-11", "no CLO new issue in the window: an empty table, still dated")
    n_before = rec.calls
    out = run("abs_pipeline", days=90, rule="all", sector="all", today=TODAY)
    check(len(out["results"]) == 150 and rec.calls - n_before == 2 and "from=100" in rec.urls[-1], "90 days: two pages of 100 read")
    check_as_of("abs_pipeline", out, "2026-12-04", "90 days")
    out = run("abs_pipeline", days=60, rule="all", sector="all", today=TODAY)
    check(any(n == "EDGAR lists 180 documents in the window; the first 100 were read." for n in out["notes"]), "a short read is said")
    out = run("abs_pipeline", days=30, rule="all", sector="all", today="2026-01-10")
    check(out["results"] == [] and out.get("as_of_na") and not out.get("as_of"), "no filing in the window: as_of_na")
for bad in ({"rule": "cdo"}, {"sector": "aircraft"}):
    kind, msg, calls = err("abs_pipeline", bad)
    check(kind == "input" and calls == 0, f"abs_pipeline {bad}: input error before any call")
check(PI.classify("Toyota Auto Receivables 2026-D Owner Trust") == "auto" and PI.classify("BANK5 2026-5YR21 Commercial Mortgage Trust") == "cmbs"
      and PI.classify("Sunrun Callisto Issuer 2026-2") == "infra" and PI.classify("Wingspire Equipment Finance") == "equipment"
      and PI.classify("Navient Student Loan Trust") == "consumer" and PI.classify("Golub Capital BDC CLO 9") == "clo", "keyword classes")
check([PI.classify(n) for n in ("Towd Point Asset Funding, LLC", "J P MORGAN ACCEPTANCE CORP I", "RBS COMMERCIAL FUNDING INC.", "ZAYO GROUP LLC",
                               "Regional Management Issuance Trust 2026-1", "Verizon ABS II LLC", "CAN Capital, Inc.")]
      == ["rmbs", "rmbs", "cmbs", "infra", "consumer", "consumer", "other"], "well-known depositors; a name that says nothing stays Other")
check(PI.rule_of(["1.02", "2.01"]) == "new_issue" and PI.rule_of(["1.01"]) == "repurchase" and PI.rule_of([]) is None, "rule from the items")

# ================================================================ FDIC fixtures (thousands of dollars)
FD = {"rep": "20260930"}
CUR_C = [{"CERT": 628, "NAME": "JPMORGAN CHASE BANK, NATIONAL ASSOCIATION", "LNNDEPC": 269901000, "LNNDEPD": 216697000, "LNLSNET": 1582013000, "EQ": 331583000},
         {"CERT": 3511, "NAME": "WELLS FARGO BANK, NATIONAL ASSOCIATION", "LNNDEPC": 232809000, "LNNDEPD": 200000000, "LNLSNET": 1001941000, "EQ": 161324000},
         {"CERT": 33124, "NAME": "GOLDMAN SACHS BANK USA", "LNNDEPC": 138800000, "LNNDEPD": 120000000, "LNLSNET": 262326000, "EQ": 55454000}]
CUR_D = [CUR_C[0], {"CERT": 57512, "NAME": "WESTERN ALLIANCE BANK", "LNNDEPC": None, "LNNDEPD": 15832394, "LNLSNET": 65421706, "EQ": 7700407},
         {"CERT": 99999, "NAME": "SMALL BANK", "LNNDEPC": None, "LNNDEPD": 0, "LNLSNET": 1000, "EQ": 100}]
PRIOR = {"20250930": [{"CERT": 628, "LNNDEPC": 225307000}, {"CERT": 3511, "LNNDEPC": 185766000}, {"CERT": 57512, "LNNDEPD": 12000000}],
         "20241231": [{"CERT": 628, "LNNDEPC": 133300000}, {"CERT": 3511, "LNNDEPC": 150000000}, {"CERT": 57512, "LNNDEPD": 11000000}]}
SZ_SYSTEM = [{"CERT": 1, "NAME": "BANK A", "SZLNRES": 60000000, "SZ30RES": 1200000, "SZ90RES": 600000, "SZDRRES": 150000, "SZCRRES": 6000},
             {"CERT": 2, "NAME": "BANK B", "SZLNRES": 40000000, "SZ30RES": 800000, "SZ90RES": 400000, "SZDRRES": 100000, "SZCRRES": 4000,
              "SZLAUTO": 10000000, "SZ30AUTO": 300000, "SZ90AUTO": 50000, "SZDRAUTO": 130000, "SZCRAUTO": 10000, "SZLNCRCD": 0}]
SZ_JPM = {"CERT": 628, "NAME": "JPMORGAN CHASE BANK, NATIONAL ASSOCIATION", "REPDTE": "20260630", "SZLNRES": 50000000, "SZ30RES": 500000,
          "SZ90RES": 250000, "SZDRRES": 40000, "SZCRRES": 10000}


def fdic_answer(url):
    u = urllib.parse.urlsplit(url)
    q = dict(urllib.parse.parse_qsl(u.query))
    path, filt = u.path.rstrip("/").rsplit("/", 1)[-1], q.get("filters", "")
    rows = []
    if path == "institutions" and filt.startswith("RSSDHCR:1039502"):
        rows = [{"NAME": "JPMORGAN CHASE BANK, NATIONAL ASSOCIATION", "CERT": 628, "ASSET": 3600000000, "FED_RSSD": 852218}]
    elif path == "financials" and q.get("fields") == "REPDTE":
        rows = [{"REPDTE": FD["rep"]}]
    elif path == "financials" and filt.startswith("CERT:628"):
        rows = [SZ_JPM]
    elif path == "financials" and " AND CERT:(" in filt:
        rows = PRIOR.get(filt[7:15], [])
    elif path == "financials" and "SZLNRES:[1 TO *]" in filt:
        rows = SZ_SYSTEM
    elif path == "financials" and filt == f"REPDTE:{FD['rep']}":
        rows = [dict(r, REPDTE=FD["rep"]) for r in {"LNNDEPC": CUR_C, "LNNDEPD": CUR_D}.get(q.get("sort_by"), [])]
    return {"data": [{"data": r} for r in rows], "meta": {"total": len(rows)}}


FDIC_ROUTES = {r"fdic\.gov/api/": fdic_answer,
               r"/api/v1/federal_reserve/ffiec/institutions": lambda url: {"results": [{"rssd_id": 1039502, "legal_name": "JPMORGAN CHASE & CO.",
                                                                                       "is_bank_holding_company": True}] if "ticker=JPM" in url else []}}

# ================================================================ /x/bank_ndfi_leaders
with serve(FDIC_ROUTES) as rec:
    FD["rep"] = "20260930"
    out = run("bank_ndfi_leaders")
    rows = {r["cert"]: r for r in out["results"]}
    check([r["cert"] for r in out["results"]] == ["628", "3511", "33124", "57512"] and [r["rank"] for r in out["results"]] == [1, 2, 3, 4],
          "ranked by NDFI loans; a bank reporting zero is left out")
    j = rows["628"]
    check((j["ndfi_bn"], j["ndfi_domestic_bn"], j["pct_loans"], j["pct_equity"], j["yoy_pct"]) == (269.901, 216.697, 17.06, 81.4, 19.79),
          "JPM: $269.9 bn = 17.06% of net loans, 81.4% of equity, +19.79% on the year (225,307,000 -> 269,901,000 $k)")
    w = rows["3511"]
    check((w["ndfi_bn"], w["pct_loans"], w["pct_equity"], w["yoy_pct"]) == (232.809, 23.24, 144.31, 25.32), "WFC: $232.8 bn, 23.24%, 144.31%, +25.32%")
    check(rows["33124"]["yoy_pct"] is None and rows["33124"]["pct_equity"] == 250.3, "no prior-year figure: change blank")
    wal = rows["57512"]
    check((wal["ndfi_bn"], wal["basis"], wal["pct_loans"], wal["yoy_pct"]) == (15.832, "domestic (no foreign offices)", 24.2, 31.94), "a domestic-only filer on its domestic figure")
    check(j["basis"] == "consolidated" and j["date"] == "2026-09-30" and j["bank"] != "JPMORGAN CHASE BANK, NATIONAL ASSOCIATION", "consolidated basis; names in title case")
    prior_q = [dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(u).query)).get("filters", "") for u in rec.urls]
    check("REPDTE:20250930 AND CERT:(628 OR 3511 OR 33124 OR 57512)" in prior_q, "the prior year is asked for the ranked banks only")
    check(not any(n == BN.BREAK_NOTE for n in out["notes"]) and any(BN.BREAK_NOTE in n for n in out["notes"]), "the 2025 break is explained")
    check_as_of("bank_ndfi_leaders", out, "2026-09-30", "2026 Q3")
    FD["rep"] = "20251231"
    out = run("bank_ndfi_leaders")
    check(all(r["yoy_pct"] is None for r in out["results"]) and out["results"][0]["ndfi_bn"] == 269.901, "a window across the 2025 reclassification: no change shown")
    check(BN.BREAK_NOTE in out["notes"], "the break note stands alone")
    check_as_of("bank_ndfi_leaders", out, "2025-12-31", "2025 Q4, across the break")
check(BN.spans_break("2024-12-31", "2025-12-31") and BN.spans_break("2025-03-31", "2026-03-31") and not BN.spans_break("2025-06-30", "2026-06-30"),
      "the break windows")

# ================================================================ /x/bank_securitizations (RC-S)
with serve(FDIC_ROUTES) as rec:
    FD["rep"] = "20260930"
    out = run("bank_securitizations")
    rows = {r["asset"]: r for r in out["results"]}
    res, auto, tot = rows["1-4 family residential"], rows["Auto loans"], rows["All securitized loans"]
    check((res["principal_bn"], res["dpd30_89_pct"], res["dpd90_pct"], res["chargeoff_ann_pct"]) == (100.0, 2.0, 1.0, 0.32),
          "residential: $100 bn, 2.00% 30-89, 1.00% 90+, net charge-offs 0.24% YTD x4/3 = 0.32%")
    check((auto["principal_bn"], auto["dpd30_89_pct"], auto["dpd90_pct"], auto["chargeoff_ann_pct"]) == (10.0, 3.0, 0.5, 1.6), "auto (SZLAUTO): $10 bn, 3.00%, 0.50%, 1.60%")
    check((tot["principal_bn"], tot["dpd30_89_pct"], tot["dpd90_pct"], tot["chargeoff_ann_pct"]) == (110.0, 2.09, 0.95, 0.44), "all: $110 bn, 2.09%, 0.95%, 0.44%")
    check(rows["Home equity lines"]["principal_bn"] is None and rows["Credit cards"]["principal_bn"] == 0.0 and rows["Credit cards"]["chargeoff_ann_pct"] is None,
          "an unreported type is blank; zero card principal has no rate")
    check(out["notes"][0].startswith("All 2 FDIC-insured banks that report securitized loans; quarter ended 2026-09-30") and "(x1.333)" in out["notes"][0], "scope and annualization")
    check(any(n.startswith("Largest: ") for n in out["notes"]) and [s["name"] for s in out["sources"]] == ["FDIC"], "largest banks named; FDIC")
    check_as_of("bank_securitizations", out, "2026-09-30", "system")
    out = run("bank_securitizations", symbol="JPM")
    r = {x["asset"]: x for x in out["results"]}["1-4 family residential"]
    check((r["principal_bn"], r["dpd30_89_pct"], r["dpd90_pct"], r["chargeoff_ann_pct"]) == (50.0, 1.0, 0.5, 0.12), "JPM's bank, Q2: net 0.06% YTD x2 = 0.12%")
    check("FDIC cert 628" in out["notes"][0] and [s["name"] for s in out["sources"]] == ["FDIC", "FFIEC NIC"], "the lead bank named; FFIEC NIC for the ticker")
    check_as_of("bank_securitizations", out, "2026-06-30", "one bank, Q2")
check(BN.ytd_factor("20260331") == 4 and BN.ytd_factor("20260630") == 2 and near(BN.ytd_factor("20260930"), 4 / 3, 1e-12)
      and BN.ytd_factor("20261231") == 1 and BN.ytd_factor("2026") is None, "YTD annualization factors")
refused("bank_securitizations", {"symbol": "RY.TO"}, "not_covered")

# ================================================================ /x/bank_ndfi_mix (FFIEC call report; the backend sends whole dollars)


def cr(mdrm, usd):
    return {"mdrm": mdrm, "value": usd, "unit": "USD (thousands)"}


CALL = {"JPM": ("2026-06-30", 852218, "JPMORGAN CHASE BANK, NATIONAL ASSOCIATION",
                [cr("RCFDJ454", 248070000000), cr("RCONJ454", 200984000000), cr("RCFDPV05", 64594000000), cr("RCFDPV06", 56535000000),
                 cr("RCFDPV07", 67964000000), cr("RCFDPV08", 32801000000), cr("RCFDPV09", 26176000000), cr("RCFDPV11", 112936000000),
                 cr("RCFDPV12", 3018000000), cr("RCFDPV13", 23084000000), cr("RCFDPV14", 37641000000), cr("RCFDPV15", 14891000000),
                 cr("RCFDPV16", 34302000000), cr("RCFD2170", 3600000000000)]),
        "WAL": ("2026-03-31", 3138146, "WESTERN ALLIANCE BANK",
                [cr("RCONJ454", 15e9), cr("RCONPV05", 5e9), cr("RCONPV06", 4e9), cr("RCONPV07", 3e9), cr("RCONPV08", 2e9), cr("RCONPV09", 1e9),
                 cr("RCONPV11", 2e9), cr("RCONPV12", 1e9), cr("RCONPV13", 1e9), cr("RCONPV14", 0), cr("RCONPV15", 0), cr("RCONPV16", 0)]),
        "ZION": ("2026-06-30", 276579, "ZIONS BANCORPORATION, N.A.", [cr("RCONJ454", 2.5e9)])}


CALL["OLD"] = ("2025-12-31", 1, "A BANK WHOSE LATEST REPORT IS OLD", [cr("RCONJ454", 1e9)])


def call_answer(url):
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    sym = q.get("symbol")
    if sym not in CALL or (sym == "OLD" and q.get("date")):         # OLD: nothing on the date asked, a report without one
        return {"results": []}
    date, rssd, name, rows = CALL[sym]
    return {"results": [dict(r, date=date, rssd_id=rssd, name=name, section="RC-C", label="", period_type="instant") for r in rows]}


with serve({r"/api/v1/federal_reserve/ffiec/call_report": call_answer}) as rec:
    out = run("bank_ndfi_mix", symbol="JPM")
    rows = out["results"]
    check([r["total_bn"] for r in rows] == [67.612, 79.619, 105.605, 47.692, 60.478, 361.006], "JPM: drawn + undrawn by counterparty, $bn (whole dollars / 1e9)")
    check([r["share_pct"] for r in rows] == [18.73, 22.05, 29.25, 13.21, 16.75, 100.0], "shares of $361.0 bn")
    check((rows[-1]["drawn_bn"], rows[-1]["undrawn_bn"], rows[-1]["basis"]) == (248.07, 112.936, "RCFD"), "the consolidated total is preferred to the domestic one")
    check((rows[0]["drawn_bn"], rows[0]["undrawn_bn"]) == (64.594, 3.018) and not any("RCON" in n for n in out["notes"]), "mortgage intermediaries $64.6 bn drawn, $3.0 bn undrawn")
    check(out["notes"][0].startswith("JPMORGAN CHASE BANK, NATIONAL ASSOCIATION (RSSD 852218), call report of 2026-06-30") and [s["name"] for s in out["sources"]] == ["FFIEC"],
          "the filing bank and report date named; FFIEC")
    check_as_of("bank_ndfi_mix", out, "2026-06-30", "JPM")
    dated = [dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(u).query)) for u in rec.urls]
    check(len(dated) == 1 and dated[0].get("date") == BN.last_quarter_end().isoformat() and dated[0].get("period_type") == "instant",
          "the latest quarter-end is asked for (the service's default report is a quarter older)")
    out = run("bank_ndfi_mix", symbol="WAL")
    rows = out["results"]
    check([r["total_bn"] for r in rows] == [6.0, 5.0, 3.0, 2.0, 1.0, 17.0] and [r["share_pct"] for r in rows][:2] == [35.29, 29.41], "a domestic filer: RCON figures")
    check(rows[-1]["basis"] == "RCON" and any(n.startswith("RCON: domestic offices only") for n in out["notes"]), "RCON basis said")
    check_as_of("bank_ndfi_mix", out, "2026-03-31", "WAL, an older report")
    out = run("bank_ndfi_mix", symbol="ZION")
    rows = out["results"]
    check(rows[-1]["drawn_bn"] == 2.5 and rows[-1]["total_bn"] is None and all(r["share_pct"] is None for r in rows), "a bank filing the total only: no split, no shares")
    check(any("total only" in n for n in out["notes"]) and any("No undrawn commitments" in n for n in out["notes"]), "both gaps said")
    try:
        run("bank_ndfi_mix", symbol="NOBANK")
        check(False, "a ticker without a call report is refused")
    except C.CompositeError as e:
        check(K.kind_of(e) == "not_covered", f"no call report: not_covered ({str(e)[:50]})")
    out = run("bank_ndfi_mix", symbol="OLD")
    check(out["results"][-1]["drawn_bn"] == 1.0 and "date=" not in rec.urls[-1] and "date=" in rec.urls[-2], "nothing on the date asked: the default report")
    check_as_of("bank_ndfi_mix", out, "2025-12-31", "the service's default report")
refused("bank_ndfi_mix", {"symbol": "SAN.MC"}, "not_covered")
check(BN.last_quarter_end(dt.date(2026, 12, 13)) == dt.date(2026, 9, 30) and BN.last_quarter_end(dt.date(2027, 1, 2)) == dt.date(2026, 12, 31)
      and BN.last_quarter_end(dt.date(2026, 4, 1)) == dt.date(2026, 3, 31), "the quarter-end asked for")
check(BN.pick({"RCFDJ454": None, "RCONJ454": 2e9}, "J454") == (2.0, "RCON") and BN.pick({}, "J454") == (None, None), "RCFD first, then RCON")

# ================================================================ macro presets (FRED)
MS = C.MACRO_SETS
check(MS["mortgage_basis"][1] == " bp" and MS["mortgage_basis"][3] == [("Mortgage - 10Y Treasury", "DIFF:MORTGAGE30US-DGS10", 100)], "mortgage basis: DIFF x100 in bp")
check([s for _l, s, _m in MS["scoos_structured_demand"][3]] == ["EXHE3C2Q71NP", "EXHE3C3Q63NP", "EXHE3C3Q67NP", "EXHE3C4Q75NP"], "SCOOS demand series")
check([s for _l, s, _m in MS["scoos_structured_liquidity"][3]] == ["EXHE3C5Q73NP", "EXHE3C6Q65NP", "EXHE3C6Q69NP", "EXHE3C6Q77NP"], "SCOOS liquidity series")
check([s for _l, s, _m in MS["scoos_dealer_terms"][3]] == ["EXHE1C3Q4NP", "EXHE1C4Q23NP", "EXHE1C3Q17NP", "EXHE1C4Q29NP"], "SCOOS price terms series")
check([lbl for lbl, _s, _m in MS["scoos_dealer_terms"][3]] == ["Hedge funds", "Insurance companies", "Mutual funds", "Separately managed accounts"], "client types")
for p in ("mortgage_basis", "scoos_structured_demand", "scoos_structured_liquidity", "scoos_dealer_terms"):
    check(p in str(C.MACRO_CATEGORY.get("Credit", "")) or C.MACRO_CATEGORY.get(p) == "Credit", f"{p} listed under Credit")
    check({s["name"] for s in C.static_sources("macro_chart", {"preset": p})} == {"FRED"}, f"{p}: named FRED")
    check(all(m == 1 for _l, _s, m in MS[p][3]) or p == "mortgage_basis", f"{p}: net percentages as published")
saved = C._fred_any
try:
    C._fred_any = lambda ids, start: ({"MORTGAGE30US": [["2026-12-03", 6.22], ["2026-12-10", 6.19]],
                                       "DGS10": [["2026-12-03", 4.14], ["2026-12-04", 4.10], ["2026-12-10", 4.16]]}, {})
    with serve({}) as rec:
        reset()
        out = C.dispatch("macro_chart", {"preset": "mortgage_basis", "since": "2026"})
    t = out["data"][0]
    check(t["x"] == ["2026-12-03", "2026-12-10"] and near(t["y"][0], 208.0, 1e-6) and near(t["y"][1], 203.0, 1e-6), "6.22% - 4.14% = 208 bp on the mortgage survey's dates only")
    check(rec.calls == 0, "the spread is computed from the two FRED legs")
    check_as_of("macro_chart", out, "2026-12-10", "mortgage basis")
finally:
    C._fred_any = saved
    reset()

# ================================================================ wiring
for name in ("credit_holders", "dealer_securitized", "abs_pipeline", "mbs_pricer", "bank_ndfi_leaders", "bank_ndfi_mix", "bank_securitizations"):
    check(name in C.ROUTES and C.static_sources(name, {}), f"{name}: routed, with a static source")
check(K.COVERAGE.get("bank_ndfi_mix") == K.COVERAGE.get("bank_securitizations") == "us_only", "the call-report views are U.S.-only")
check(K.budget_for("credit_holders") > K.budget_for("mbs_pricer"), "the Z.1 file has a longer budget than the calculator")
for url, prov in (("https://www.federalreserve.gov/releases/z1/current/z1_csv_files.zip", "fed_z1"),
                  ("https://markets.newyorkfed.org/api/pd/get/PDPOSABS-TOT.json", "nyfed_pd"),
                  ("https://efts.sec.gov/LATEST/search-index?forms=ABS-15G", "sec_efts"),
                  ("https://banks.data.fdic.gov/api/financials?limit=1", "fdic"), ("https://api.fdic.gov/banks/financials", "fdic")):
    check(HTTP.provider_of(url) == prov, f"{url[:45]}: {prov} (got {HTTP.provider_of(url)})")
check(HTTP.provider_of("https://www.federalreserve.gov/feeds/press_all.xml") != "fed_z1"
      and HTTP.provider_of("https://markets.newyorkfed.org/api/rates/secured/sofr/last/1.json") != "nyfed_pd"
      and HTTP.provider_of("https://www.sec.gov/cgi-bin/browse-edgar") != "sec_efts", "other pages of those hosts keep their own policy")
FIELDS = {"timeout", "attempts", "retry_on", "max_concurrency", "min_interval", "cooldown_on_429", "down_for", "ua"}
for prov in ("fed_z1", "nyfed_pd", "sec_efts", "fdic"):
    check(FIELDS <= set(HTTP.PROVIDERS[prov]), f"{prov}: every policy field stated")

import xwidgets  # noqa: E402
ws = xwidgets.widgets()                                    # {widgetId: card}
for wid, typ, grid in (("x_bdc_soi", "table", (40, 20)), ("x_credit_holders", "chart", (22, 18)), ("x_dealer_securitized", "chart", (18, 18)), ("x_abs_pipeline", "table", (24, 18)),
                       ("x_mbs_pricer", "markdown", (16, 18)), ("x_bank_ndfi_leaders", "table", None), ("x_bank_ndfi_mix", "table", None),
                       ("x_bank_securitizations", "table", None)):
    w = ws.get(wid) or {}
    check(w.get("type") == typ and w.get("endpoint") == "/x/" + wid[2:], f"{wid}: a {typ} card on /x/{wid[2:]}")
    check(grid is None or (w["gridData"]["w"], w["gridData"]["h"]) == grid, f"{wid}: size {grid}")
cols = {c["field"]: c for c in ws["x_abs_pipeline"]["data"]["table"]["columnsDefs"]}
check(cols["document_url"].get("linkLabel") == "EDGAR" and cols["filing_date"]["cellDataType"] == "dateString", "the pipeline table links each filing")
cols = {c["field"]: c for c in ws["x_bank_ndfi_leaders"]["data"]["table"]["columnsDefs"]}
check(cols["ndfi_bn"].get("unit") == "USD bn" and cols["pct_loans"].get("suffix") == "%", "leaders: USD bn and percent columns")

from dashboards import layouts as L  # noqa: E402


def tab(did, name):
    d = next(d for d in L.DASHBOARDS if d["id"] == did)
    return next(t for t in d["tabs"] if t["name"] == name)


def card(s):
    return s["ep"][2:] if s["ep"] != "x:macro_chart" else "M:" + s["params"]["preset"]


sc = tab("credit", "Structured Credit")
check([[card(s) for s in row] for row in sc["rows"]] == [["credit_holders", "dealer_securitized"],
                                                         ["M:mortgage_basis", "M:scoos_structured_demand", "M:scoos_structured_liquidity"],
                                                         ["abs_pipeline", "mbs_pricer"], ["dealer_transactions"]], "Credit > Structured Credit: four rows")
check([sum(s["w"] for s in row) for row in sc["rows"]] == [40, 40, 40, 40] and sc["rows"][1][0]["params"].get("since") == "2015", "rows fill the width; the basis from 2015")
names = [t["name"] for t in next(d for d in L.DASHBOARDS if d["id"] == "credit")["tabs"]]
check(names[names.index("Private Credit & Loans") + 1] == "Structured Credit", "Structured Credit follows Private Credit & Loans")
check([card(r[0]) for r in tab("credit", "Private Credit & Loans")["rows"][-2:]] == ["bank_ndfi_leaders", "bdc_soi"], "NDFI leaders, then BDC marks, end Private Credit & Loans")
check(card(tab("credit", "Lending & Stress")["rows"][-1][0]) == "M:scoos_dealer_terms", "SCOOS dealer terms appended to Lending & Stress")
check([card(r[0]) for r in tab("banking", "Credit Quality")["rows"][-2:]] == ["bank_securitizations", "bank_stress_board"],
      "securitized pools, then the stress monitor, end Banking > Credit Quality")
mix, stress = (r[0] for r in tab("banking", "Bank Lookup")["rows"][-2:])
check([card(mix), card(stress)] == ["bank_ndfi_mix", "bank_stress"] and mix.get("groups") == stress.get("groups") == ["Bank"],
      "NDFI mix, then balance-sheet stress, end Bank Lookup, linked to the bank picker")

# ================================================================ review regressions
# 1. Deeply impaired Sub B yield (< -86% BEY, m < -0.09) still solves; y <= -200% returns None without complex numbers
check(SM.monthly_from_bey(-200.0) is None and SM.price_at([10.0, 10.0], -205.0) is None, "y <= -200%: guarded without complex math")
_deep = SM.analyze(wac=6.5, wam=360, servicing=0.5, psa=150, cdr=10.0, severity=50.0, price=100.0, sub_pct=10.0)
check(_deep["B"]["yield"] is not None and _deep["B"]["yield"] < -85.0 and _deep["B"]["loss_pct"] == 100.0,
      f"deeply impaired Sub B still solves below -85% BEY (got {_deep['B']['yield']})")
# 2. nyfed_pd outage gate disabled (down_for == 0) so one failing series cannot block the group
check(HTTP.PROVIDERS["nyfed_pd"]["down_for"] == 0, "nyfed_pd down_for=0 so one bad series cannot block the group")
# 3. RC-S total row preserves None when delinquency/charge-off fields are missing (never turns None into 0.00%)
_sz_blank = BN.sz_rows([{"SZLNRES": 5000000}], "20260930")[-1]
check(_sz_blank["principal_bn"] == 5.0 and _sz_blank["dpd30_89_pct"] is None and _sz_blank["dpd90_pct"] is None and _sz_blank["chargeoff_ann_pct"] is None,
      "RC-S total row keeps missing delinquency/charge-off as None instead of 0.00%")
# 4. _call_report falls back to undated latest report when the dated quarter-end call raises not_covered
_cr_calls = []
_orig_api = C.api
try:
    def _fake_cr_api(base, path, **kw):
        _cr_calls.append(kw.get("date"))
        if kw.get("date"):
            raise C.CompositeError("not filed yet", kind="not_covered")
        return [{"name": "TEST BANK", "rssd_id": "1", "date": "2026-06-30", "mdrm": "RCFDJ454", "value": 10e9}]
    C.api = _fake_cr_api
    reset()
    _got_cr = BN._call_report("TESTBK")
    check(len(_cr_calls) == 2 and _cr_calls[0] is not None and _cr_calls[1] is None and _got_cr["vals"]["RCFDJ454"] == 10e9,
          "call_report falls back to undated latest report when dated quarter-end raises not_covered")
finally:
    C.api = _orig_api
    reset()

done("test_structured_credit")
