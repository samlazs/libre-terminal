"""Who owes and who holds U.S. Treasury debt. Keyless Treasury sources, standard library only.

/x/treasury_maturity_wall  Monthly Statement of the Public Debt, table 3 (Fiscal Data mspd_table_3_market), latest month:
                           marketable debt outstanding by time left to maturity and security class, USD bn.
                           Reopening rows with null outstanding_amt are ignored, while rare multi-lot funded rows sharing a
                           CUSIP (e.g. 2025-08-31 912797PM3) are summed and reconciled against Treasury's class subtotals.
                           WAM covers all unmatured marketable debt; WAC covers nominal Notes and Bonds only, because a bill
                           has no coupon, a TIPS coupon is a real rate and an FRN carries a spread over the 13-week bill.
/x/tic_foreign_holders     Treasury International Capital (TIC): major foreign holders (table 5, USD bn) with monthly flows and
                           valuation changes (table 3, USD mn / 1,000), every country (table 3), or overlapping summary totals.
                           Totals and regional groups are never mixed into individual country rows.
"""

from __future__ import annotations

import datetime as dt
import re
import urllib.parse

import composite as C

MSPD_URL = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/debt/mspd/mspd_table_3_market"
TIC_BASE = "https://ticdata.treasury.gov/resource-center/data-chart-center/tic/Documents/"
TIC5_URL, TIC3_URL = TIC_BASE + "slt_table5.txt", TIC_BASE + "slt_table3.txt"
TTL = 6 * 3600

SRC_MSPD = C.src("U.S. Treasury Fiscal Data", "Monthly Statement of the Public Debt, table 3: marketable securities outstanding by CUSIP "
                 "(mspd_table_3_market), USD mn", "https://fiscaldata.treasury.gov/datasets/monthly-statement-public-debt/")
SRC_TIC5 = C.src("U.S. Treasury TIC", "Table 5: major foreign holders of Treasury securities, end of month, USD bn", TIC5_URL)
SRC_TIC3 = C.src("U.S. Treasury TIC", "Table 3: Treasury securities held by foreign residents, holdings, net purchases and valuation "
                 "change by country, monthly, USD mn", TIC3_URL)


# ---------------------------------------------------------------- 1. marketable debt by time to maturity
CLASSES = {"Bills Maturity Value": "Bills", "Notes": "Notes", "Bonds": "Bonds", "Inflation-Protected Securities": "TIPS",
           "Floating Rate Notes": "FRNs"}
# (label, most days left); the last bucket is open
BUCKETS = (("≤30d", 30), ("31–90d", 90), ("91d–1Y", 365), ("1–2Y", 730), ("2–5Y", 1825), ("5Y+", None))
BUCKET_LABELS = [b[0] for b in BUCKETS]
FIXED_NOMINAL = ("Notes", "Bonds")
RECONCILE_MN = 5.0                  # the statement's own subtotals can be 1 USD mn off their parts (FRNs, January 2026)
MAX_PAGES = 20


def _date(v):
    try:
        return dt.date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def bucket_of(days):
    """The label of the one bucket a security with this many days left falls in."""
    return next(label for label, most in BUCKETS if most is None or days <= most)


def _is_summary_row(r):
    """True when an MSPD row is a subtotal, Total Marketable, or Federal Financing Bank summary line."""
    name = str(r.get("security_class1_desc") or "").strip()
    line = str(r.get("security_class2_desc") or "").strip()
    return (name in ("Federal Financing Bank", "Total Marketable")
            or name.startswith("Total ") or line.startswith("Total "))


def _subtotals(rows):
    """The statement's own totals, USD mn: unmatured and all by class, Federal Financing Bank, Total Marketable (None: not given)."""
    unmatured, every, ffb, grand = {}, {}, None, None
    for r in rows:
        if _date(r.get("maturity_date")) is not None and not _is_summary_row(r):
            continue
        name = str(r.get("security_class1_desc") or "").strip()
        line = str(r.get("security_class2_desc") or "").strip()
        v = C.num(r.get("outstanding_amt"))
        if name == "Federal Financing Bank":
            ffb = v
        elif name == "Total Marketable":
            grand = v
        elif name in CLASSES and line.startswith("Total Unmatured"):
            unmatured[CLASSES[name]] = v
        elif name in CLASSES and line.startswith("Total Treasury"):
            every[CLASSES[name]] = v
    return unmatured, every, ffb, grand


def build_ladder(rows, record_date):
    """MSPD table 3 rows of one month -> amounts by bucket and class, averages and the reconciliation (amounts in USD bn).
    Raises when a class does not add up to the statement's own subtotal: an incomplete month is never drawn."""
    asof = _date(record_date)
    if asof is None:
        raise C.CompositeError("Fiscal Data sent a public debt statement without a date.", kind="upstream")
    asof_iso = asof.isoformat()
    cells = {(b, c): 0.0 for b in BUCKET_LABELS for c in CLASSES.values()}
    by_class = dict.fromkeys(CLASSES.values(), 0.0)
    seen, unknown = set(), set()
    day_sum = coupon_sum = coupon_base = 0.0
    no_coupon = 0
    for r in rows:
        row_date = r.get("record_date")
        if row_date not in (None, "", "null") and str(row_date)[:10] != asof_iso:
            raise C.CompositeError(f"Fiscal Data mixed statement dates ({str(row_date)[:10]} vs {asof_iso}).", kind="upstream")
        if _is_summary_row(r):
            continue
        due, amt = _date(r.get("maturity_date")), C.num(r.get("outstanding_amt"))
        if due is None or amt is None:                       # a subtotal, or a reopening of a CUSIP whose amount is on another row
            continue
        if due < asof:                                       # matured, not yet redeemed: not part of the wall
            continue
        cls = CLASSES.get(str(r.get("security_class1_desc") or "").strip())
        if cls is None:
            unknown.add(str(r.get("security_class1_desc")))
            continue
        cusip = str(r.get("security_class2_desc") or "").strip()
        if cusip:
            seen.add(cusip)                                  # multi-lot funded CUSIPs (e.g. 2025-08-31 912797PM3) sum & reconcile below
        days = (due - asof).days
        cells[(bucket_of(days), cls)] += amt
        by_class[cls] += amt
        day_sum += amt * days
        if cls in FIXED_NOMINAL:
            rate = C.num(r.get("interest_rate_pct"))
            if rate is None:
                no_coupon += 1
            else:
                coupon_sum += amt * rate
                coupon_base += amt
    total = sum(by_class.values())
    if total <= 0:
        raise C.CompositeError(f"The public debt statement of {asof} lists no marketable securities.", kind="upstream")
    if unknown:
        raise C.CompositeError(f"The public debt statement of {asof} has a security class this view does not know: {', '.join(sorted(unknown))[:80]}.",
                               kind="upstream")

    unmatured, every, ffb, grand = _subtotals(rows)
    has_any_subtotal = bool(unmatured or every)
    unchecked, matured = [], 0.0
    for cls, amt in by_class.items():
        whole = every.get(cls)
        said = unmatured.get(cls)
        said = whole if said is None else said               # TIPS and most months' FRNs have one total line only
        if said is None:
            if has_any_subtotal:
                raise C.CompositeError(f"The public debt statement of {asof} is missing its {cls} subtotal.", kind="upstream")
            unchecked.append(cls)
            continue
        if abs(said - amt) > RECONCILE_MN + 1e-6:
            raise C.CompositeError(f"The {cls} of {asof} add up to ${amt / 1e3:,.1f} bn, not the ${said / 1e3:,.1f} bn the statement "
                                   "gives: the month looks incomplete.", kind="upstream")
        if whole is not None:
            matured += whole - said
    gap = None if grand is None or ffb is None or unchecked else grand - total - matured - ffb
    if gap is not None and abs(gap) > RECONCILE_MN + 1e-6:
        raise C.CompositeError(f"The public debt statement of {asof} does not reconcile to Total Marketable (off by ${gap / 1e3:+,.3f} bn).",
                               kind="upstream")
    bn = lambda v: None if v is None else round(v / 1e3, 3)  # noqa: E731
    return {
        "as_of": asof_iso, "cusips": len(seen),
        "cells": {c: [bn(cells[(b, c)]) for b in BUCKET_LABELS] for c in CLASSES.values()},
        "bucket_totals_bn": [bn(sum(cells[(b, c)] for c in CLASSES.values())) for b in BUCKET_LABELS],
        "class_totals_bn": {c: bn(v) for c, v in by_class.items()},
        "class_shares_pct": {c: round(v / total * 100, 2) for c, v in by_class.items()},
        "total_unmatured_bn": bn(total),
        "wam_years": round(day_sum / total / 365.25, 3),
        "wac_pct": round(coupon_sum / coupon_base, 3) if coupon_base and not no_coupon else None,
        "wac_base_bn": bn(coupon_base), "no_coupon": no_coupon,
        "reconciliation": {"unmatured_bn": bn(total), "matured_bn": None if unchecked else bn(matured), "federal_financing_bank_bn": bn(ffb),
                           "total_marketable_bn": bn(grand), "difference_bn": bn(gap), "classes_unchecked": unchecked},
    }


def _mspd_page(**q):
    j = C.fetch(MSPD_URL + "?" + urllib.parse.urlencode(q, safe=":,[]"), parse="json", timeout=30)
    if not isinstance(j, dict) or not isinstance(j.get("data"), list):
        raise C.CompositeError("Fiscal Data did not answer with public debt rows.", kind="upstream")
    return j


def _mspd_rows():
    """(record date, every row of the newest statement)."""
    head = _mspd_page(**{"sort": "-record_date", "page[size]": "10"})["data"]
    latest = max((str(r.get("record_date") or "")[:10] for r in head), default="")
    if not _date(latest):
        raise C.CompositeError("Fiscal Data lists no public debt statement right now.", kind="upstream")
    rows, page, pages, expected_count = [], 1, 1, None
    while page <= pages:
        j = _mspd_page(**{"filter": f"record_date:eq:{latest}", "sort": "src_line_nbr", "page[size]": "1000", "page[number]": str(page)})
        rows += j["data"]
        meta = j.get("meta") if isinstance(j.get("meta"), dict) else {}
        pages = int(C.num(meta.get("total-pages")) or 1)
        if expected_count is None and meta.get("total-count") is not None:
            tc = C.num(meta.get("total-count"))
            expected_count = int(tc) if tc is not None else None
        if pages > MAX_PAGES:
            raise C.CompositeError("The public debt statement is far longer than expected.", kind="upstream")
        page += 1
    if expected_count is not None and len(rows) != expected_count:
        raise C.CompositeError(f"Fiscal Data returned {len(rows)} of {expected_count} expected rows for {latest}.", kind="upstream")
    return latest, rows


def _ladder():
    def load():
        latest, rows = _mspd_rows()
        return build_ladder(rows, latest)
    return C.cached_disk("treasury_maturity_wall_v1", TTL, load)


def treasury_maturity_wall():
    """Unmatured marketable Treasury debt by time to maturity and security class (USD bn), latest month-end statement."""
    lad = _ladder()
    as_of, total, shares = lad["as_of"], lad["total_unmatured_bn"], lad["class_shares_pct"]
    traces = [{"type": "bar", "name": f"{cls}  {shares[cls]:.1f}%", "x": BUCKET_LABELS, "y": lad["cells"][cls],
               "marker": {"color": C.PALETTE[i % len(C.PALETTE)]}, "hovertemplate": "$%{y:,.1f} bn<extra>" + cls + "</extra>"}
              for i, cls in enumerate(CLASSES.values())]
    lay = C._layout(True, barmode="stack", bargap=0.25)
    lay["xaxis"].update(type="category", categoryorder="array", categoryarray=BUCKET_LABELS, title={"text": "Time to maturity", "font": {"size": 10}})
    top = max(lad["bucket_totals_bn"])
    lay["yaxis"].update(tickprefix="$", ticksuffix=" bn", tickformat=",~f", range=[0, top * 1.25])     # headline above the tallest bar
    wac = "n/a" if lad["wac_pct"] is None else f"{lad['wac_pct']:.2f}%"
    head = C._note(f"${total / 1e3:,.2f}T unmatured marketable · {as_of}<br>WAM {lad['wam_years']:.2f} years · WAC {wac} (nominal Notes + Bonds only)")
    head.update(name="band", x=0, xanchor="left", y=1, yanchor="top", align="left", font={"color": C.INK["text2"], "size": 11})
    lay["annotations"] = [head] + [
        {"x": b, "y": v, "text": f"${v:,.0f} bn", "showarrow": False, "yanchor": "bottom", "font": {"color": C.INK["text2"], "size": 10}}
        for b, v in zip(BUCKET_LABELS, lad["bucket_totals_bn"])]

    rec = lad["reconciliation"]
    notes = [f"As of {as_of}: ${total:,.1f} bn (${total / 1e3:,.3f}T) of unmatured marketable debt in {lad['cusips']} CUSIPs: "
             + ", ".join(f"{c} {shares[c]:.1f}%" for c in shares) + f". WAM {lad['wam_years']:.2f} years.",
             "Static schedule of the marketable debt already outstanding: no future issuance or refinancing is assumed.",
             (f"WAC {wac}: average coupon of nominal fixed-rate Notes and Bonds (${lad['wac_base_bn']:,.1f} bn), weighted by amount. " if lad["wac_pct"] is not None
              else f"WAC left blank: {lad['no_coupon']} Notes or Bonds came without a coupon. ")
             + "Bills (no coupon), TIPS (real coupon) and FRNs (spread over the 13-week bill) are left out of it."]
    if rec["difference_bn"] is not None:
        line = (f"Reconciliation: ${rec['unmatured_bn']:,.3f} bn unmatured + ${rec['matured_bn']:,.3f} bn matured, not yet redeemed + "
                f"${rec['federal_financing_bank_bn']:,.3f} bn Federal Financing Bank = Total Marketable ${rec['total_marketable_bn']:,.3f} bn")
        off = abs(rec["difference_bn"]) > RECONCILE_MN / 1e3
        notes.append(line + (f", with ${rec['difference_bn']:+,.3f} bn unexplained." if off else "."))
    else:
        notes.append("The statement's own totals were not all given, so the sum could not be fully reconciled to Total Marketable.")
    return {"data": traces, "layout": lay, "sources": [SRC_MSPD], "as_of": as_of, "notes": notes,
            "metrics": {k: lad[k] for k in ("as_of", "total_unmatured_bn", "class_totals_bn", "class_shares_pct", "wam_years", "wac_pct", "wac_base_bn", "cusips")},
            "buckets": [{"bucket": b, "total_bn": lad["bucket_totals_bn"][i], **{c: lad["cells"][c][i] for c in lad["cells"]}} for i, b in enumerate(BUCKET_LABELS)],
            "reconciliation": rec,
            "units": {"outstanding": "usd_bn", "class_shares": "%", "wam": "years", "wac": "%"},
            "convention": "USD bn (MSPD millions / 1,000), by calendar days from the statement date to final maturity: 1Y = 365, 2Y = 730, 5Y = 1,825 days; "
                          "bills at maturity value, TIPS with accrued inflation; WAM in years of 365.25 days, weighted by amount"}


# ---------------------------------------------------------------- 2. foreign holders (TIC)
VIEWS = {"major": "Major holders", "all": "All countries", "summary": "Totals"}
VIEW_OPTIONS = [{"label": v, "value": k} for k, v in VIEWS.items()]
MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
TIC3_FIELDS = ("for_treas_pos", "for_treas_net", "for_lt_treas_pos", "for_lt_treas_net", "for_lt_treas_valchg", "for_st_treas_pos", "for_st_treas_net")
# answer column -> table 3 field; all in USD mn there
FLOW_COLUMNS = {"net_bn": "for_treas_net", "lt_net_bn": "for_lt_treas_net", "lt_valchg_bn": "for_lt_treas_valchg",
                "st_holdings_bn": "for_st_treas_pos", "st_net_bn": "for_st_treas_net", "lt_holdings_bn": "for_lt_treas_pos"}
GRAND, ALL_COUNTRIES, OFFICIAL, OTHER = "Grand Total", "All Countries", "Of Which: Foreign Official", "All Other"
SUMMARY_CODES = {"99996": GRAND, "69995": ALL_COUNTRIES, "99990": OFFICIAL}
FIRST_ORGANIZATION_CODE = 70000      # international and regional organizations, then the 9999x totals
_AGGREGATE = re.compile(r"^(Total\b|Memo:|Of Which|Grand Total$|All Countries$|All Other$|International$)", re.I)


def tic_num(v):
    """A TIC figure, or None for an empty cell, n.a. or * (never zero)."""
    return C.num(str(v if v is not None else "").strip().replace(",", ""))


def _bn(mn):
    return None if mn is None else round(mn / 1e3, 3)


def _diff(a, b):
    return None if a is None or b is None else round(a - b, 3)


def _share(part, whole):
    return None if part is None or not whole else round(part / whole * 100, 2)


def months_before(month, n):
    y, m = int(month[:4]), int(month[5:7])
    k = y * 12 + m - 1 - n
    return f"{k // 12:04d}-{k % 12 + 1:02d}"


def is_country(name, code):
    """A single country or territory of table 3: not a region, memo item, organization or total."""
    c = C.num(code)
    return c is not None and c < FIRST_ORGANIZATION_CODE and not _AGGREGATE.match(name)


def _split(text, unit, table):
    """Cells of a tab-delimited TIC file, after checking that it still says the unit this view converts from."""
    lines = [[c.strip().strip('"').strip() for c in ln.split("\t")] for ln in str(text or "").splitlines()]
    if not any(ln[0].lower() == unit.lower() for ln in lines[:12]):
        raise C.CompositeError(f"TIC {table} did not come in the expected form (no \"{unit}\" line).", kind="upstream")
    return lines


def _name(cell):
    """Strip trailing TIC footnote markers (' 1/') and asterisks ('*')."""
    return re.sub(r"(?:\s+\d+/|\*+)+$", "", str(cell or "").strip()).strip()


def parse_table5(text):
    """Table 5 -> {"months": newest first, "rows": {name: {month: USD bn}}}."""
    lines = _split(text, "Billions of dollars", "table 5")
    at = next((i for i, ln in enumerate(lines) if ln[0].lower() == "country" and any(MONTH.match(c) for c in ln[1:])), None)
    if at is None:
        raise C.CompositeError("TIC table 5 did not come in the expected form (no month header).", kind="upstream")
    cols = [(i, c) for i, c in enumerate(lines[at]) if MONTH.match(c)]
    rows = {}
    for ln in lines[at + 1:]:
        name = _name(ln[0])
        if name.lower().startswith("notes"):
            break
        if name:
            rows[name] = {m: tic_num(ln[i]) if i < len(ln) else None for i, m in cols}
    if not any(not _AGGREGATE.match(n) and any(v is not None for v in r.values()) for n, r in rows.items()):
        raise C.CompositeError("TIC table 5 lists no holders right now.", kind="upstream")
    return {"months": sorted((m for _, m in cols), reverse=True), "rows": rows}


def parse_table3(text, keep=13):
    """Table 3 -> {"month": newest, "rows": {name: {"code": code, "months": {month: {field: USD mn}}}}}, the newest `keep` months."""
    lines = _split(text, "Millions of dollars", "table 3")
    at = next((i for i, ln in enumerate(lines) if ln[:3] == ["country", "country_code", "date"]), None)
    if at is None or not set(TIC3_FIELDS) <= set(lines[at]):
        raise C.CompositeError("TIC table 3 did not come in the expected form (column names changed).", kind="upstream")
    pos = {f: lines[at].index(f) for f in TIC3_FIELDS}
    data = [ln for ln in lines[at + 1:] if len(ln) > max(pos.values()) and MONTH.match(ln[2])]
    if not data:
        raise C.CompositeError("TIC table 3 has no rows right now.", kind="upstream")
    newest = max(ln[2] for ln in data)
    oldest = months_before(newest, keep - 1)
    by_code = {}
    for ln in data:
        if ln[2] >= oldest:
            code = ln[1]
            rec = by_code.setdefault(code, {"code": code, "name": "", "name_month": "", "months": {}})
            if ln[2] >= rec["name_month"]:
                rec["name"] = SUMMARY_CODES.get(code) or _name(ln[0])
                rec["name_month"] = ln[2]
            rec["months"][ln[2]] = {f: tic_num(ln[i]) for f, i in pos.items()}
    rows = {rec["name"]: {"code": rec["code"], "months": rec["months"]} for rec in by_code.values() if rec["name"]}
    return {"month": newest, "rows": rows}


def _table5():
    return C.cached_disk("tic_table5_v1", TTL, lambda: parse_table5(C.fetch(TIC5_URL, parse="text", timeout=25)))


def _table3():
    return C.cached_disk("tic_table3_v1", TTL, lambda: parse_table3(C.fetch(TIC3_URL, parse="text", timeout=35)))


def _fetch_tic_both():
    """Fetch TIC Table 5 and Table 3 concurrently; preserve Table 5 holdings if Table 3 fails."""
    with C.cf.ThreadPoolExecutor(max_workers=2) as pool:
        f5, f3 = pool.submit(_table5), pool.submit(_table3)
        t5 = f5.result()
        try:
            return t5, f3.result()["rows"], None
        except C.CompositeError as e:
            return t5, {}, e


def _tic_row(name, held, flows, whole, month):
    """held: {month: USD bn}; flows: that country's table 3 fields for the month (USD mn), or {}."""
    now = held.get(month)
    return {"country": name, "holdings_bn": now, "share_pct": _share(now, whole),
            "chg_1m_bn": _diff(now, held.get(months_before(month, 1))), "chg_12m_bn": _diff(now, held.get(months_before(month, 12))),
            **{col: _bn(flows.get(f)) for col, f in FLOW_COLUMNS.items()}}


def tic_foreign_holders(view="major"):
    """Foreign holders of U.S. Treasury securities: major holders (table 5), every country (table 3), or summary totals."""
    v = str(view or "major").strip().lower()
    if v not in VIEWS:
        raise C.CompositeError(f"Choose a view: {', '.join(VIEWS)} ('{v[:30]}' is not one).", kind="input", status=400)
    notes = []
    if v in ("major", "summary"):
        t5, t3, t3_err = _fetch_tic_both()
        month = t5["months"][0]
        held = t5["rows"]
        if t3_err is not None:
            C.partial_from(t3_err, "TIC table 3 (flows and valuation changes)")
            notes.append("Flows, valuation changes and the short-term split are blank: TIC table 3 did not answer.")
        flows = {n: (r["months"].get(month) or {}) for n, r in t3.items()}
        if t3 and not any(flows.values()):
            C.note_partial([f"TIC table 3 ({month} flows)"])
            notes.append(f"Flows, valuation changes and the short-term split are blank: TIC table 3 has no figures for {month} yet.")
        names = [n for n in held if not _AGGREGATE.match(n)]
        sources = [SRC_TIC5, SRC_TIC3]
    else:
        got = _table3()
        month, t3 = got["month"], got["rows"]
        held = {n: {m: _bn(f["for_treas_pos"]) for m, f in r["months"].items()} for n, r in t3.items()}
        flows = {n: (r["months"].get(month) or {}) for n, r in t3.items()}
        names = [n for n, r in t3.items() if is_country(n, r["code"]) and month in r["months"]]
        sources = [SRC_TIC3]
    whole = (held.get(GRAND) or {}).get(month)
    if whole is None and GRAND in t3:
        whole = _bn((t3[GRAND]["months"].get(month) or {}).get("for_treas_pos"))
    rows = sorted((_tic_row(n, held[n], flows.get(n, {}), whole, month) for n in names),
                  key=lambda r: (r["holdings_bn"] is None, -(r["holdings_bn"] or 0), r["country"]))
    summary = []
    for n in (GRAND, ALL_COUNTRIES, OFFICIAL, OTHER):
        t3_h = {m: _bn(f["for_treas_pos"]) for m, f in (t3.get(n) or {"months": {}})["months"].items()}
        h = dict(t3_h)
        for m, val in (held.get(n) or {}).items():
            if val is not None:
                h[m] = val
        if h.get(month) is not None:
            summary.append(_tic_row(n, h, flows.get(n, {}), whole, month))

    out_rows = summary if v == "summary" else rows
    if not any(r["holdings_bn"] is not None for r in out_rows):
        raise C.CompositeError(f"TIC gives no {'summary totals' if v == 'summary' else 'country holdings'} for {month}.", kind="upstream")
    by = {r["country"]: r["holdings_bn"] for r in summary}
    if whole is None:
        notes.append(f"Shares are blank: TIC gives no Grand Total for {month}.")
    else:
        parts = [f"{label} ${by[n]:,.1f} bn" for n, label in ((OFFICIAL, "foreign official"), (OTHER, "holders not listed")) if n in by]
        tail = " Totals overlap (All Countries and Foreign Official are subsets of Grand Total)." if v == "summary" else " Totals and regional groups are never rows here."
        notes.append(f"{month}: all foreign holders ${whole:,.1f} bn" + (f" ({', '.join(parts)})" if parts else "") + "." + tail)
    notes += ["Custodial bias: holdings are booked where the custodian is. Belgium, Luxembourg, the Cayman Islands, the United Kingdom and "
              "Ireland hold for owners elsewhere and do not show the ultimate beneficial owners.",
              "February 2023 break: long-term net purchases and valuation changes come from the expanded TIC Form SLT and start with that "
              "month; earlier flows came from another form and are not comparable.",
              "Net purchases and valuation change need not add up to the 1M change (reporting changes and revisions). Short-term net is "
              "Treasury's estimate: the change in short-term holdings, with no valuation change."]
    if any(r["holdings_bn"] is None for r in out_rows):
        notes.append("Blank = TIC gives n.a. (not zero): some countries have long-term figures only, so their total and share are blank and they are listed last.")
    return {"results": out_rows, "summary": summary, "sources": sources, "as_of": month, "view": v, "notes": notes,
            "convention": "USD bn, end of month" + (" (holdings from table 5, $0.1 bn steps, with table 3 fallback where blank; flows from table 3, millions / 1,000)" if v in ("major", "summary") else " (table 3, millions / 1,000)")
                          + "; share of the Grand Total incl. international organizations; net purchases by foreigners > 0"}


# ---------------------------------------------------------------- sources without fetching (composite.static_sources)
def static_sources(name, params=None):
    if name == "treasury_maturity_wall":
        return [SRC_MSPD]
    if name == "tic_foreign_holders":
        return [SRC_TIC3] if str((params or {}).get("view") or "").strip().lower() == "all" else [SRC_TIC5, SRC_TIC3]
    return []
