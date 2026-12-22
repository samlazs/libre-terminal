"""BDC loan marks (/x/bdc_soi): SEC data-set rows and reported totals written by hand, figures worked out by hand. Offline."""

import csv
import io
import json
import re
import urllib.error
import zipfile
from unittest.mock import patch

from _common import TMP_LOCAL, check, check_as_of, done
from _fixtures import FakeResponse, fault

import composite as C
from composite.core import contract as K
from composite.core import http as HTTP
from composite.credit import bdc_soi as B

AFFIL, VENTURE = "Investment, Issuer Affiliation Axis", "Investment Company, Nonconsolidated Subsidiary Axis"
HEAD = [*B.NEEDED[:8], "inlineurl", B.ID, AFFIL, B.TYPE, VENTURE, B.SPREAD, B.MATURITY, B.PRINCIPAL, B.COST, B.FAIR, B.NAV_PCT]


def filing(cik, name, period, filed, adsh, rows, form="10-Q"):
    """rows: dicts of the columns that differ; ddate, qtrs default to the balance at the period."""
    base = {"adsh": adsh, "cik": cik, "name": name, "ddate": period, "qtrs": "0", "form": form, "filed": filed, "period": period}
    return [dict(base, **r) for r in rows]


def line(ident, fair, cost, principal="", spread="", maturity="", pct="", **kw):
    return {B.ID: ident, B.FAIR: str(fair), B.COST: str(cost), B.PRINCIPAL: str(principal), B.SPREAD: str(spread), B.MATURITY: maturity,
            B.NAV_PCT: str(pct), **kw}


def tsv(rows, head=HEAD):
    out = io.StringIO()
    w = csv.writer(out, delimiter="\t", lineterminator="\n")
    w.writerow(head)
    w.writerows([r.get(c, "") for c in head] for r in rows)
    return out.getvalue()


def pack(rows, head=HEAD, member="soi.tsv"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("datasets/num.tsv", "adsh\ttag\n" * 200_000)
        z.writestr(member, tsv(rows, head))
    return buf.getvalue()


M = 1_000_000
ALPHA = filing("111", "ALPHA LENDING CORP", "2026-09-30", "2026-11-05", "0000000111-26-000009", [
    line("Acme Inc. | First lien senior secured loan", 90 * M, 100 * M, 101 * M, 0.05, "2028-09-30"),
    line("Beta LLC | Second lien term loan ($2,450 unfunded commitment) (0.50% on unfunded)", 40 * M, 50 * M, 50 * M, 0.09, "2031-09-30"),
    line("Beta LLC | Common equity", 30 * M, 10 * M),
    line("Gamma Holdings | First lien senior secured loan", 40 * M, 40 * M, 40 * M, 0.06, "2030-09-30"),
    # none of these is one more investment of its own
    line("Total Investments", 200 * M, 200 * M),
    line("Delta Corp | First lien loan - unfunded commitment", 5 * M, 5 * M),
    line("Epsilon LLC | First lien - Undrawn", 2 * M, 2 * M),
    line("Interest rate swap | Bank", 7 * M, 7 * M),
    {B.ID: "Beta LLC | Affiliated Issuer", B.FAIR: str(70 * M)},                               # affiliate roll-forward: no cost
    line("Acme Inc. | First lien senior secured loan", 95 * M, 100 * M, ddate="2025-12-31"),   # the previous year-end
    line("Acme Inc. | First lien senior secured loan", 3 * M, 3 * M, qtrs="3"),                # a flow over the period
    line("Omega | First lien loan", 60 * M, 60 * M, **{VENTURE: "Alpha JV [Member]"}),         # a joint venture's own loan
    {B.TYPE: "Debt [Member]", B.FAIR: str(170 * M)},
])
OLDER = filing("111", "ALPHA LENDING CORP", "2026-06-30", "2026-08-05", "0000000111-26-000005", [line("Acme Inc. | First lien loan", 500 * M, 500 * M)])
# no lien in the identifiers: the mix comes from the filer's own type table; no spreads or maturities tagged
BRAVO = filing("222", "BRAVO PRIVATE CREDIT FUND", "2026-09-30", "2026-11-12", "0000000222-26-000001", [
    line("Kappa Inc. 1", 300 * M, 300 * M, 300 * M), line("Lambda LLC", 100 * M, 120 * M, 120 * M),
    {B.TYPE: "First Lien Debt [Member]", B.FAIR: str(360 * M)}, {B.TYPE: "Subordinated Debt [Member]", B.FAIR: str(30 * M)},
    {B.TYPE: "Equity Securities", B.FAIR: str(10 * M)}, {B.TYPE: "Equity Securities And Other [Member]", B.FAIR: str(10 * M)}])
# tags half of its portfolio: totals shown, the rest blank
CHARLIE = filing("333", "CHARLIE CAPITAL BDC", "2026-08-31", "2026-10-06", "0000000333-26-000002", [line("Mu | First lien loan", 50 * M, 50 * M, 50 * M, 0.05)])
DELTA = filing("444", "DELTA BDC", "2026-09-30", "2026-11-13", "0000000444-26-000002", [line("Nu | First lien loan", 10 * M, 10 * M)])
RENAMED = filing("555", "BRAVO PRIVATE CREDIT FUND, INC.", "2026-06-30", "2026-08-12", "0000000555-26-000001", [line("Kappa Inc. 1", 300 * M, 300 * M)])
ZIPS = {"2026_11": pack(ALPHA + BRAVO + DELTA), "2026_10": pack(CHARLIE), "2026_09": pack([]), "2026_08": pack(OLDER + RENAMED), "2026_07": b"never read"}
TOTALS = {("111", "2026-09-30"): (200, 200), ("222", "2026-09-30"): (400, 420), ("333", "2026-08-31"): (100, 125), ("555", "2026-06-30"): (300, 300)}
ROOT = "/files/datastandardsinnovation/data/"
PAGE = "".join(f'<a href="{ROOT}{"other/" if m == "2026_11" else ""}business-development-company-bdc-data-sets/{m}_bdc.zip">{m}</a>'
               for m in reversed(sorted(ZIPS))) + (f'<a href="{ROOT}business-development-company-bdc-data-sets/2025q4_bdc.zip">old</a>'
                                                   f'<a href="https://evil.example{ROOT}x/2027_01_bdc.zip">x</a><a href="{ROOT}x/2026_13_bdc.zip">x</a>')
asked = []


def sec(ranges=True, page=PAGE, zips=ZIPS, totals=TOTALS, tamper=None):
    def answer(req, timeout, ctx):
        url = req.full_url
        asked.append((url, req.get_header("Range"), req.get_header("User-agent")))
        if url == B.INDEX:
            return FakeResponse(page.encode())
        m = re.search(r"/(\d{4}_\d\d)_bdc\.zip$", url)
        if m:
            raw = zips[m[1]]
            if not ranges:
                return FakeResponse(raw)
            a, b = map(int, re.fullmatch(r"bytes=(\d+)-(\d+)", req.get_header("Range")).groups())
            size = tamper(a, len(raw)) if tamper else len(raw)
            return FakeResponse(raw[a:b + 1], status=206, headers={"Content-Range": f"bytes {a}-{b}/{size}"})
        tag, y, q = re.fullmatch(r"https://data\.sec\.gov/api/xbrl/frames/us-gaap/(\w+)/USD/CY(\d{4})Q(\d)I\.json", url).groups()
        rows = [{"cik": int(c), "end": end, "val": v[tag.endswith("Cost")] * M} for (c, end), v in totals.items() if B.quarter_of(end) == (int(y), int(q))]
        return FakeResponse(json.dumps({"data": rows}).encode())
    return patch.object(C, "_transport", side_effect=answer)


def reset():
    asked.clear()
    C._cache.clear()
    C._backoff.clear()
    HTTP.reset_outbound()
    for f in C.CACHE_DIR.glob("credit_bdc_soi*"):
        f.unlink()


# ---- the whole view
reset()
with sec():
    out = C.dispatch("bdc_soi", {})
check_as_of("bdc_soi", out, "2026-09-30", "third quarter")
rows = {r["bdc"]: r for r in out["results"]}
check(list(rows) == ["All 3 BDCs", "BRAVO PRIVATE CREDIT FUND", "ALPHA LENDING CORP", "CHARLIE CAPITAL BDC"], f"all, then by fair value ({list(rows)})")
a = rows["ALPHA LENDING CORP"]
near = lambda got, want: got is not None and abs(got - want) < 1e-9     # noqa: E731
check(near(a["fair_value_bn"], 0.2) and near(a["cost_bn"], 0.2) and near(a["mark_pct"], 100) and near(a["unrealized_bn"], 0), "reported totals: 200 / 200")
check(a["holdings"] == 4 and near(a["schedule_pct"], 100), "four lines are the portfolio: 90 + 40 + 30 + 40 = 200, cost 100 + 50 + 10 + 40 = 200")
check(near(a["first_lien_pct"], 65) and near(a["junior_pct"], 20) and near(a["equity_pct"], 15), "mix 130 / 40 / 30 of 200")
check(near(a["top10_pct"], 100) and near(a["spread_pct"], 100 * (0.05 * 90 + 0.09 * 40 + 0.06 * 40) / 170), "spread 6.1765% over the 170 of loans")
check(abs(a["maturity_years"] - (2 * 90 + 5 * 40 + 4 * 40) / 170) < 0.01 and near(a["due_3y_pct"], 100 * 90 / 170), "3.18 years; 90 of 170 due within three")
check(a["filing_url"] == "https://www.sec.gov/Archives/edgar/data/111/000000011126000009/0000000111-26-000009-index.htm" and a["filed"] == "2026-11-05",
      "the latest filing, linked")
b = rows["BRAVO PRIVATE CREDIT FUND"]
check(near(b["mark_pct"], 100 * 400 / 420) and near(b["unrealized_bn"], -0.02), "400 / 420 = 95.24%, -20 mn")
check(near(b["first_lien_pct"], 90) and near(b["junior_pct"], 7.5) and near(b["equity_pct"], 2.5), "the filer's own type table: 360 / 30 / 10 of 400, the 10 tagged twice")
check(b["spread_pct"] is None and b["maturity_years"] is None and b["due_3y_pct"] is None, "untagged spread and maturity stay blank")
c = rows["CHARLIE CAPITAL BDC"]
check(near(c["mark_pct"], 80) and near(c["schedule_pct"], 50) and all(c[k] is None for k in ("first_lien_pct", "top10_pct", "spread_pct", "holdings")),
      "a schedule that adds up to half: reported mark, blank mix")
s = rows["All 3 BDCs"]
check(near(s["fair_value_bn"], 0.7) and near(s["cost_bn"], 0.745) and near(s["mark_pct"], 100 * 700 / 745) and near(s["first_lien_pct"], (65 * 200 + 90 * 400) / 600)
      and s["top10_pct"] is None, "all: sums of the reported totals; mix by fair value over the two that show one")
check(s["spread_pct"] is None and s["maturity_years"] is None and s["due_3y_pct"] is None, "spread and maturity known for 200 of 700: no figure for all")
check(any("total: 1." in n for n in out["notes"]) and any("(2 BDCs)" in n and "top 10 86%, mix 86%, spread 29%, maturity 29%" in n
                                                              for n in out["notes"]) and any("1 older" in n for n in out["notes"]),
      f"left out, covered and older companies are counted ({out['notes']})")
check(out["currency"] == "USD" and len(out["sources"]) == 2, "currency and both sources")
got = [(u, r) for u, r, _ in asked if u.endswith(".zip")]
check([m for m in ZIPS if any(f"/{m}_" in u for u, _ in got)] == ["2026_11", "2026_10", "2026_09", "2026_08"] and all(r for _, r in got),
      "the newest four monthly files, by ranges; quarterly, foreign and impossible names ignored")
check(all(ua == B.sec_events.SEC_UA for _, _, ua in asked), "every SEC request names the tool")
kept = [f for f in TMP_LOCAL.rglob("*") if f.is_file()]
cache = [f for f in kept if f.name.startswith("credit_bdc_soi")]
check(len(cache) == 1 and cache[0].stat().st_size < 5_000_000 and not any(f.suffix.lower() in (".zip", ".tsv") for f in kept),
      "one compact summary on disk, no ZIP or TSV")
n = len(asked)
C._cache.clear()
with sec():
    C.dispatch("bdc_soi", {})
check(len(asked) == n, "answered from the saved summary")

# ---- a server that ignores Range, another quarter
reset()
june = {("111", "2026-06-30"): (500, 500), ("555", "2026-06-30"): (300, 300)}
with sec(ranges=False, zips=dict(ZIPS, **{"2026_11": pack([]), "2026_10": pack([])}), totals=june):
    out = C.dispatch("bdc_soi", {})
check_as_of("bdc_soi", out, "2026-06-30", "second quarter, whole files")
check([round(r["fair_value_bn"], 3) for r in out["results"]] == [0.8, 0.5, 0.3], "both older filings, read whole")

# ---- an amendment that repeats one line does not replace the filing; alone it is used
reset()
amended = filing("111", "ALPHA LENDING CORP", "2026-09-30", "2026-11-20", "0000000111-26-000011", [line("Acme Inc. | First lien loan", 9 * M, 9 * M)], form="10-Q/A")
only = filing("666", "ZETA BDC", "2026-09-30", "2026-11-20", "0000000666-26-000001", [line("Xi | First lien loan", 9 * M, 9 * M)], form="10-Q/A")
with sec(zips=dict(ZIPS, **{"2026_11": pack(amended + ALPHA + only)}), totals={**TOTALS, ("666", "2026-09-30"): (9, 9)}):
    rows = {r["bdc"]: r for r in C.dispatch("bdc_soi", {})["results"]}
check(rows["ALPHA LENDING CORP"]["form"] == "10-Q" and rows["ALPHA LENDING CORP"]["holdings"] == 4 and rows["ZETA BDC"]["form"] == "10-Q/A",
      "the original schedule is kept over a partial amendment")

# ---- failures: typed, and nothing half-read is saved
for what, kw in (("a file replaced between two ranges", {"tamper": lambda a, n: n + (a > 0)}), ("no soi.tsv", {"zips": dict(ZIPS, **{"2026_11": pack([], member="x.tsv")})}),
                 ("not a ZIP", {"zips": dict(ZIPS, **{"2026_11": b"<html>" * 99})}), ("other columns", {"zips": dict(ZIPS, **{"2026_11": pack([], HEAD[1:])})}),
                 ("no file listed", {"page": "<html></html>"}), ("no reported totals", {"totals": {}})):
    reset()
    with sec(**kw):
        try:
            C.dispatch("bdc_soi", {})
            check(False, what)
        except C.CompositeError as e:
            check(K.kind_of(e) == "upstream" and not list(C.CACHE_DIR.glob("credit_bdc_soi*")), f"{what}: an upstream error, nothing saved")
for quarter, ok in ((3, False), (2, True)):
    reset()
    with sec() as wire:
        real_answer = wire.side_effect
        wire.side_effect = lambda req, timeout, ctx: (real_answer(req, timeout, ctx) if f"Cost/USD/CY2026Q{quarter}I" not in req.full_url
                                                      else (_ for _ in ()).throw(urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)))
        # one filer only at the second quarter: its frame is the lesser one
        try:
            with patch.object(B, "_drop_renamed", side_effect=lambda f: f):
                got = len(C.dispatch("bdc_soi", {})["results"]) == 4
        except C.CompositeError:
            got = False
    check(got == ok and bool(list(C.CACHE_DIR.glob("credit_bdc_soi*"))) == ok, f"no cost totals for Q{quarter}: {'left out' if ok else 'an error, nothing saved'}")
reset()
with fault("http429", retry_after=30):
    try:
        C.dispatch("bdc_soi", {})
        check(False, "429")
    except C.CompositeError as e:
        check(K.kind_of(e) == "rate_limited", "a 429 stays a rate limit")
reset()

# ---- reconciliation: a kind of row is dropped only when the sums need it


def lines(*xs):
    return [(i, f, c, None, None, None, p) for i, f, c, p in xs]


real = [("Total Safety U.S. | First lien loan", 60, 60, None), ("Rho | Equity", 40, 50, None)]
keep, gap = B.reconcile(lines(*real), 100, 110)
check(len(keep) == 2 and gap < 1e-12, "a borrower called Total ... stays when the sums agree")
heads = [("Software", 100, 110, None), ("Software - Sigma Inc. - Term Loan", 60, 60, None), ("Software - Tau LLC - Common Stock", 40, 50, None)]
check([x[0] for x in B.reconcile(lines(*heads), 100, 110)[0]] == [h[0] for h in heads[1:]], "an industry heading's subtotal is dropped")
prefix = [("Tau | Loan, PIK Interest 2.30%", 73, 73, None), ("Tau | Loan, PIK Interest 2.30%, 3.75% Exit Fee", 44, 44, None), ("Phi | Loan", 5000, 5000, None)]
check(len(B.reconcile(lines(*prefix), 5085, 5085)[0]) == 3, "a loan whose text begins another loan's is not a heading")
nested = [("A", 100, 110, None), ("A - B", 100, 110, None), ("A - B - Sigma", 60, 60, None), ("A - B - Tau", 40, 50, None)]
check(len(B.reconcile(lines(*nested), 100, 110)[0]) == 2, "headings inside headings are dropped, not summed twice")
expert = [("Total Expert, Inc. | Loan", 7.397, 7.397, None), ("Federated Government Obligations Fund", 7.402, 7.402, None), ("Phi | Loan", 393, 393, None)]
keep, gap = B.reconcile(lines(*expert), 400.397, 400.397)
check([x[0][:5] for x in keep] == ["Total", "Phi |"] and gap < 1e-9, "the fund is dropped, not the borrower called Total of nearly the same size")
near_enough = [("Total Safety U.S. | Loan", 6, 6, None), ("Rho | Loan", 1000, 1000, None)]
check(len(B.reconcile(lines(*near_enough), 999, 999)[0]) == 2, "within tolerance nothing more is dropped to get closer")
venture = [*real, ("Pi | Loan | Emerald JV LP", 30, 30, None), ("Emerald JV LP | LP interest", 10, 10, None)]
keep, gap = B.reconcile(lines(*venture), 110, 120)
check(len(keep) == 3 and gap < 1e-12 and keep[-1][0].startswith("Emerald JV LP"), "a venture's loan is dropped, the stake in the venture kept")
own = [(f"Loan {i}", 10, 10, 0.01) for i in range(12)] + [("Chi", 30, 30, 0.5)]
check(len(B.reconcile(lines(*own), 120, 120)[0]) == 12, "a line stated against another net asset value is dropped")
check(B.reconcile(lines(*real, ("Psi | Cash equivalents fund", 9, 9, None)), 100, 110)[1] < 1e-12, "a money-market fund outside the total is dropped")
check(B.reconcile(lines(*real), 200, 220)[1] == 0.5, "a schedule that cannot add up says by how much")
check(B._mix([("first", 80), ("equity", 5), (None, 15)], 100) is None and B._mix([("first", 95), (None, 5)], 100)["first"] == 95
      and B._mix([("first", 95), ("equity", 7)], 100) is None, "a mix needs 90% of fair value named, and none of it twice")
check(B._class("Preferred Freezer LLC - Term Loan", 5) is None and B._class("NMFC Senior Loan Program III LLC | Membership Interest", None) == "equity"
      and B._class("Debt Securities and Equity Securities") is None and B._class("Joint Venture [Member]") == "equity",
      "a loan to a borrower with 'Preferred' in its name is not equity; a stake in a loan fund is")
check(B._class("NEWCRED Senior Loan Program I LLC | Membership Interest | Non-Affiliated Issuer", 72) == "equity"
      and B._class("Preferred Freezer LLC | Term Loan | Affiliated Issuer", 5) is None and B._class("Acme | First lien | Affiliated Issuer", 5) == "first"
      and B._class("First American Treasury Obligations Fund - Class Z Shares", None) is None and B._class("Liquidity T-Fund Institutional Shares", None) is None,
      "what is held decides, with or without an affiliation after it; a money-market fund is not equity")
check([B._class(t) for t in ("Second Lien Senior Secured", "One Stop 3", "Debt Securities, First Lien [Member]", "Preferred Stock", "Secured Debt")]
      == ["junior", "first", "first", "equity", None], "plain 'secured debt' is not called first lien")
check([B.quarter_of(d) for d in ("2026-09-30", "2026-08-31", "2026-02-28", "2026-12-31", "2027-01-31", "2026-10-31")]
      == [(2026, 3), (2026, 3), (2026, 1), (2026, 4), (2026, 4), (2026, 3)], "the frame of the nearest quarter end")

# ---- wiring
base = "https://www.sec.gov" + ROOT
check(HTTP.provider_of(base + "other/business-development-company-bdc-data-sets/2026_11_bdc.zip") == "sec_bdc"
      and all(HTTP.provider_of(u) != "sec_bdc" for u in ("https://www.sec.gov/cgi-bin/browse-edgar", B.INDEX, base + "form-13f.zip",
                                                         "https://example.org" + ROOT + "2026_11_bdc.zip")), "the policy covers that folder's BDC files only")
check("bdc_soi" in C.ROUTES and len(C.static_sources("bdc_soi", {})) == 2 and K.budget_for("bdc_soi") == K.SLOW_BUDGET_S, "routed, sourced, slow budget")

done("test_bdc_soi")
