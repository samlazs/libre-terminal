"""Bank exposure to nonbank lenders and to the pools banks securitized.

/x/bank_ndfi_leaders     FDIC BankFind quarterly financials: banks ranked by loans to nondepository financial institutions
                         (consolidated LNNDEPC where filed, else domestic LNNDEPD), against net loans and equity, with the
                         change over four quarters (blank across the 2025 Schedule RC-C reclassification steps).
/x/bank_ndfi_mix         FFIEC call report (V5 federal_reserve/ffiec/call_report): one bank's NDFI loans by counterparty,
                         drawn (RC-C Memorandum 10: J454, PV05-PV09) and undrawn commitments (RC-L: PV11-PV16), consolidated
                         (RCFD) where filed, else domestic offices (RCON). The backend sends whole dollars (its unit text says
                         thousands, but the values are already multiplied out), so $bn = value / 1e9.
/x/bank_securitizations  FDIC BankFind Schedule RC-S: principal of loans banks sold and securitized with servicing or recourse
                         kept, by asset type, with 30-89 and 90+ days past due and annualized net charge-offs (FDIC: $ thousands).
"""

from __future__ import annotations

import datetime as dt

import banks as B
import composite as C

FDIC_SRC = C.src("FDIC", "BankFind Suite API: quarterly call-report financials (thousands of dollars)", "https://banks.data.fdic.gov/docs/")
FFIEC_SRC = C.src("FFIEC", "Call report via the data service: Schedule RC-C Memorandum 10 (drawn) and RC-L (undrawn) loans to "
                  "nondepository financial institutions", "https://cdr.ffiec.gov/public/")
DISK_TTL = 12 * 3600
# Call Report dates of the 2025 RC-C reclassification steps (H.8 shows them in the weeks of 2025-04-02 and 2025-07-02); the
# consolidated series (LNNDEPC) starts 2024-12-31. A four-quarter change across one of them is not a growth rate.
NDFI_BREAKS = ("2025-03-31", "2025-06-30")
BREAK_NOTE = ("2025 break: banks reclassified loans to nondepository financial institutions with the revised Schedule RC-C; the "
              "four-quarter change is left blank where its window spans the 2025-03-31 or 2025-06-30 report.")
TOP_N = 30


def _iso(repdte):
    s = str(repdte or "")
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 and s.isdigit() else None


def _fdic(path, **params):
    return B._fdic(path, **params)


def latest_repdte():
    """The newest quarter-end FDIC has financials for where at least one major bank ($500bn+ assets) has published,
    so a half-filed brand-new quarter never replaces a complete system quarter. Falls back unfiltered if needed."""
    rows = _fdic("financials", filters="ASSET:[500000000 TO *]", fields="REPDTE", sort_by="REPDTE", sort_order="DESC", limit=1)
    if not rows or not rows[0].get("REPDTE"):
        rows = _fdic("financials", fields="REPDTE", sort_by="REPDTE", sort_order="DESC", limit=1)
    if not rows or not rows[0].get("REPDTE"):
        raise C.CompositeError("The FDIC sent no reporting quarter.", kind="upstream")
    return str(rows[0]["REPDTE"])


def year_before(repdte):
    s = str(repdte)
    return f"{int(s[:4]) - 1}{s[4:]}"


def spans_break(base_iso, iso, breaks=NDFI_BREAKS):
    return any(base_iso < b <= iso for b in breaks)


def _bn(k):
    """FDIC thousands of dollars -> billions."""
    v = C.num(k)
    return None if v is None else round(v / 1e6, 3)


def _pct(a, b):
    a, b = C.num(a), C.num(b)
    return None if a is None or not b else round(a / b * 100, 2)


def leader_rows(cur, prior, repdte, top=TOP_N):
    """FDIC rows of the latest quarter (and of four quarters before) -> ranked table rows."""
    iso, piso = _iso(repdte), _iso(year_before(repdte))
    broken = spans_break(piso, iso)
    by_cert = {}
    for r in cur:
        if r.get("CERT") is not None:
            by_cert[r["CERT"]] = r
    prev = {r.get("CERT"): r for r in prior or []}
    rows = []
    for cert, r in by_cert.items():
        cons, dom = C.num(r.get("LNNDEPC")), C.num(r.get("LNNDEPD"))
        field = "LNNDEPC" if cons is not None else "LNNDEPD"
        val = cons if cons is not None else dom
        if val is None or val <= 0:
            continue
        p = C.num((prev.get(cert) or {}).get(field))
        rows.append({"bank": B._title(r.get("NAME")), "cert": str(cert), "ndfi_bn": _bn(val), "ndfi_domestic_bn": _bn(dom),
                     "pct_loans": _pct(val, r.get("LNLSNET")), "pct_equity": _pct(val, r.get("EQ")),
                     "yoy_pct": None if broken or not p else round((val / p - 1) * 100, 2),
                     "basis": "consolidated" if field == "LNNDEPC" else "domestic (no foreign offices)", "date": iso, "_v": val})
    rows.sort(key=lambda x: -x["_v"])
    out = []
    for i, x in enumerate(rows[:top], start=1):
        x.pop("_v")
        out.append({"rank": i, **x})
    return out


def _leaders_data():
    def load():
        rep = latest_repdte()
        fields = "CERT,NAME,REPDTE,LNNDEPC,LNNDEPD,LNLSNET,EQ"
        cur = {}
        for key in ("LNNDEPC", "LNNDEPD"):
            for r in _fdic("financials", filters=f"REPDTE:{rep}", fields=fields, sort_by=key, sort_order="DESC", limit=60):
                cur.setdefault(r.get("CERT"), r)
        rows = leader_rows(list(cur.values()), [], rep)
        certs = [r["cert"] for r in rows]                      # text: FDIC certificate numbers
        prior = _fdic("financials", filters=f"REPDTE:{year_before(rep)} AND CERT:({' OR '.join(str(c) for c in certs)})",
                      fields="CERT,REPDTE,LNNDEPC,LNNDEPD", limit=100) if certs else []
        return {"repdte": rep, "cur": list(cur.values()), "prior": prior}
    return C.cached_disk("credit_ndfi_leaders_v1", DISK_TTL, load)


def bank_ndfi_leaders(**_):
    """U.S. banks ranked by loans to nondepository financial institutions (latest FDIC quarter), USD bn."""
    got = _leaders_data()
    rows = leader_rows(got["cur"], got["prior"], got["repdte"])
    if not rows:
        raise C.CompositeError("The FDIC sent no loans to nondepository financial institutions for the latest quarter.", kind="upstream")
    iso = _iso(got["repdte"])
    notes = [f"Quarter ended {iso}. Consolidated (all offices) where the bank files it, else domestic offices: a bank without "
             "foreign offices files domestic figures only. Loans to NDFIs: Call Report Schedule RC-C item 9.a."]
    if spans_break(_iso(year_before(got["repdte"])), iso):
        notes.append(BREAK_NOTE)
    else:
        notes.append("Four-quarter change on the same basis (consolidated or domestic) as the level. " + BREAK_NOTE)
    return {"results": rows, "sources": [FDIC_SRC], "as_of": iso, "notes": notes,
            "convention": "USD bn (FDIC thousands / 1e6); shares in percent of net loans and leases (LNLSNET) and of total equity (EQ)"}


# ---------------------------------------------------------------- one bank: NDFI loans by counterparty (FFIEC call report)
BUCKETS = [("Mortgage credit intermediaries", "PV05", "PV12"), ("Business credit intermediaries (CLOs, BDCs, finance cos.)", "PV06", "PV13"),
           ("Private equity funds", "PV07", "PV14"), ("Consumer credit intermediaries", "PV08", "PV15"),
           ("Other nondepository financial institutions", "PV09", "PV16")]
TOTALS = ("J454", "PV11")
MDRMS = [p + c for c in [x for _, d, u in BUCKETS for x in (d, u)] + list(TOTALS) for p in ("RCFD", "RCON")]


def pick(vals, code):
    """(value in USD bn, 'RCFD'|'RCON'|None) for an item: consolidated when filed, else domestic offices. The call report
    values from the data service are whole dollars already (its unit text says thousands)."""
    for prefix in ("RCFD", "RCON"):
        v = C.num(vals.get(prefix + code))
        if v is not None:
            return round(v / 1e9, 3), prefix
    return None, None


def mix_rows(vals):
    """{MDRM: value in USD} -> table rows (five counterparty types and the total) and notes."""
    rows, bases, notes = [], set(), []
    for label, d, u in BUCKETS:
        dv, db = pick(vals, d)
        uv, ub = pick(vals, u)
        bases |= {b for b in (db, ub) if b}
        rows.append({"counterparty": label, "drawn_bn": dv, "undrawn_bn": uv,
                     "total_bn": None if dv is None or uv is None else round(dv + uv, 3), "basis": "/".join(dict.fromkeys(b for b in (db, ub) if b)) or None})
    td, tdb = pick(vals, TOTALS[0])
    tu, tub = pick(vals, TOTALS[1])
    bases |= {b for b in (tdb, tub) if b}
    if td is None and all(r["drawn_bn"] is not None for r in rows):
        td = round(sum(r["drawn_bn"] for r in rows), 3)
    if tu is None and all(r["undrawn_bn"] is not None for r in rows):
        tu = round(sum(r["undrawn_bn"] for r in rows), 3)
    total = None if td is None or tu is None else round(td + tu, 3)
    for r in rows:
        r["share_pct"] = None if r["total_bn"] is None or not total else round(r["total_bn"] / total * 100, 2)
    rows.append({"counterparty": "All nondepository financial institutions", "drawn_bn": td, "undrawn_bn": tu, "total_bn": total,
                 "share_pct": 100.0 if total else None, "basis": "/".join(dict.fromkeys(b for b in (tdb, tub) if b)) or None})
    split = [r["drawn_bn"] for r in rows[:-1]]
    if td is not None and all(x is not None for x in split) and abs(sum(split) - td) > max(0.005 * abs(td), 0.001):
        notes.append(f"The five drawn lines add up to ${sum(split):,.1f} bn against a reported total of ${td:,.1f} bn.")
    if td is not None and all(x is None for x in split):
        notes.append("This bank files the total only, not the split by counterparty.")
    if tu is None:
        notes.append("No undrawn commitments to NDFIs are reported (Schedule RC-L), so totals and shares are blank.")
    if "RCON" in bases:
        notes.append("RCON: domestic offices only (the bank files no consolidated figure for that item).")
    return rows, notes


def last_quarter_end(today=None):
    """The latest calendar quarter-end before today (the call report asked for; the service answers with the newest report
    filed on or before it)."""
    d = today or dt.date.today()
    return dt.date(d.year, (d.month - 1) // 3 * 3 + 1, 1) - dt.timedelta(days=1)


def _call_report(sym):
    def load():
        # without a date the data service answers with an older quarter than the one already filed, so ask for the latest
        # quarter-end; if that quarter is not published yet (empty or error), fall back to the service's default report
        try:
            rows = C.api(C.V5, "federal_reserve/ffiec/call_report", _timeout=60, symbol=sym, date=last_quarter_end().isoformat(),
                         period_type="instant") or []
        except C.CompositeError as e:
            if e.kind not in ("not_covered", "input", "upstream"):
                raise
            rows = []
        if not rows:
            rows = C.api(C.V5, "federal_reserve/ffiec/call_report", _timeout=60, symbol=sym, period_type="instant") or []
        keep = [r for r in rows if str(r.get("mdrm") or "") in MDRMS]
        if not rows:
            raise C.CompositeError(f"The FFIEC call report has no data for {sym}.", kind="not_covered")
        first = rows[0]
        return {"name": first.get("name"), "rssd_id": first.get("rssd_id"), "date": str(first.get("date") or "")[:10],
                "vals": {str(r["mdrm"]): r.get("value") for r in keep}}
    return C.cached_disk("credit_ndfi_mix_v2_" + sym.replace("/", "_"), DISK_TTL, load)


def bank_ndfi_mix(symbol="JPM", **_):
    """One U.S. bank's loans to nondepository financial institutions by counterparty: drawn, undrawn, total (USD bn), share."""
    sym = str(symbol or "JPM").strip().upper().split(",")[0]
    if not sym:
        raise C.CompositeError("Enter a bank ticker (for example JPM, BAC, WFC, C, GS).", kind="input", status=400)
    C.us_only(sym, "The FFIEC call report")
    got = _call_report(sym)
    if not got["vals"]:
        raise C.CompositeError(f"{got.get('name') or sym} reports no loans to nondepository financial institutions in its call report.", kind="not_covered")
    rows, notes = mix_rows(got["vals"])
    as_of = got.get("date") or None
    notes.insert(0, f"{got.get('name') or sym} (RSSD {got.get('rssd_id')}), call report of {as_of}: the bank that files it, "
                    "not its holding company. Drawn: Schedule RC-C Memorandum 10; undrawn: Schedule RC-L unused commitments.")
    out = {"results": rows, "sources": [FFIEC_SRC], "notes": notes, "bank": got.get("name"),
           "convention": "USD bn; RCFD = consolidated, RCON = domestic offices; share of drawn + undrawn"}
    return dict(out, as_of=as_of) if as_of else dict(out, as_of_na="The call report carries no report date.")


# ---------------------------------------------------------------- securitized pools (RC-S)
SZ_TYPES = [("1-4 family residential", "RES"), ("Home equity lines", "HEL"), ("Credit cards", "CRCD"), ("Auto loans", "AUTO"),
            ("Other consumer loans", "CON"), ("Commercial & industrial", "CI"), ("All other loans & leases", "OTH")]


def sz_field(prefix, code):
    """FDIC field name: principal is SZLN<code> except auto (SZLAUTO); the others SZ30<code>, SZ90<code>, SZDR<code>, SZCR<code>."""
    if prefix == "SZLN" and code == "AUTO":
        return "SZLAUTO"
    return prefix + code


SZ_FIELDS = [sz_field(p, c) for p in ("SZLN", "SZ30", "SZ90", "SZDR", "SZCR") for _, c in SZ_TYPES]


def ytd_factor(repdte):
    """Annualize a year-to-date flow from a quarter-end report: Q1 x4, Q2 x2, Q3 x4/3, Q4 x1."""
    return {"03": 4.0, "06": 2.0, "09": 4.0 / 3.0, "12": 1.0}.get(str(repdte)[4:6])


def sz_rows(banks_rows, repdte):
    """FDIC RC-S rows (one or many banks) -> per asset type and total: principal (USD bn), 30-89 and 90+ days past due (% of
    principal) and net charge-offs (annualized YTD, % of principal)."""
    f = ytd_factor(repdte)

    def tot(field):
        xs = [C.num(r.get(field)) for r in banks_rows]
        xs = [x for x in xs if x is not None]
        return sum(xs) if xs else None
    rows, sums = [], {"ln": 0.0, "30": 0.0, "90": 0.0, "dr": 0.0, "cr": 0.0}
    seen = {"30": False, "90": False, "dr": False}
    for label, code in SZ_TYPES:
        ln, d30, d90 = tot(sz_field("SZLN", code)), tot(sz_field("SZ30", code)), tot(sz_field("SZ90", code))
        dr, cr = tot(sz_field("SZDR", code)), tot(sz_field("SZCR", code))
        for k, v in (("ln", ln), ("30", d30), ("90", d90), ("dr", dr), ("cr", cr)):
            if v is not None:
                sums[k] += v
                if k in seen:
                    seen[k] = True
        nco = None if dr is None or not ln or f is None else round((dr - (cr or 0.0)) / ln * 100 * f, 2)
        rows.append({"asset": label, "principal_bn": None if ln is None else round(ln / 1e6, 3), "dpd30_89_pct": _pct(d30, ln),
                     "dpd90_pct": _pct(d90, ln), "chargeoff_ann_pct": nco})
    ln = sums["ln"]
    rows.append({"asset": "All securitized loans", "principal_bn": round(ln / 1e6, 3),
                 "dpd30_89_pct": _pct(sums["30"], ln) if seen["30"] else None,
                 "dpd90_pct": _pct(sums["90"], ln) if seen["90"] else None,
                 "chargeoff_ann_pct": None if not seen["dr"] or not ln or f is None else round((sums["dr"] - sums["cr"]) / ln * 100 * f, 2)})
    return rows


def _sz_system(rep):
    def load():
        any_pos = " OR ".join(f"{sz_field('SZLN', c)}:[1 TO *]" for _, c in SZ_TYPES)
        rows = _fdic("financials", filters=f"REPDTE:{rep} AND ({any_pos})", fields="CERT,NAME," + ",".join(SZ_FIELDS), limit=2000)
        return rows
    return C.cached_disk(f"credit_rcs_system_{rep}", DISK_TTL, load)


def _sz_bank(sym):
    def load():
        hc = B.holding_company(sym)
        bank = B.lead_bank(hc["rssd_id"])
        if not bank:
            raise C.CompositeError(f"{hc.get('legal_name') or sym} has no FDIC-insured bank (FDIC BankFind).", kind="not_covered")
        rows = _fdic("financials", filters=f"CERT:{bank['CERT']}", fields="CERT,NAME,REPDTE," + ",".join(SZ_FIELDS),
                     sort_by="REPDTE", sort_order="DESC", limit=1)
        if not rows:
            raise C.CompositeError(f"The FDIC has no financials for {bank.get('NAME')}.", kind="not_covered")
        return {"holding": hc.get("legal_name") or sym, "bank": bank.get("NAME"), "cert": bank.get("CERT"), "row": rows[0]}
    return C.cached_disk("credit_rcs_bank_" + sym.replace("/", "_"), DISK_TTL, load)


def bank_securitizations(symbol="", **_):
    """Loans U.S. banks sold into securitizations while keeping servicing or recourse (RC-S): all reporting banks, or the
    lead bank of one holding company (ticker)."""
    sym = str(symbol or "").strip().upper().split(",")[0]
    notes = []
    if sym:
        C.us_only(sym, "FDIC BankFind")
        got = _sz_bank(sym)
        rep = str(got["row"].get("REPDTE") or "")
        rows = sz_rows([got["row"]], rep)
        scope = f"{B._title(got['bank'])} (FDIC cert {got['cert']}), the largest bank of {got['holding']}"
    else:
        rep = latest_repdte()
        banks_rows = _sz_system(rep)
        if not banks_rows:
            raise C.CompositeError(f"The FDIC lists no bank with securitized loans for {_iso(rep)}.", kind="upstream")
        rows = sz_rows(banks_rows, rep)
        scope = f"All {len(banks_rows)} FDIC-insured banks that report securitized loans"
        lead = sorted(banks_rows, key=lambda r: -sum(C.num(r.get(sz_field("SZLN", c))) or 0 for _, c in SZ_TYPES))[:3]
        if lead:
            notes.append("Largest: " + ", ".join(B._title(r.get("NAME")) for r in lead) + ".")
    iso = _iso(rep)
    if not iso:
        raise C.CompositeError("The FDIC sent no report date for these figures.", kind="upstream")
    notes.insert(0, f"{scope}; quarter ended {iso}. Schedule RC-S: principal of loans sold and securitized with servicing kept "
                    "or with recourse or other seller credit enhancement. Net charge-offs: year to date, annualized"
                    + (f" (x{ytd_factor(rep):.4g})." if ytd_factor(rep) else "."))
    notes.append("Credit cards are usually zero: banks consolidate their card master trusts on the balance sheet, so the cards "
                 "are not reported as assets sold.")
    return {"results": rows, "sources": [FDIC_SRC] + ([B.FFIEC_SRC] if sym else []), "as_of": iso, "notes": notes, "scope": scope,
            "convention": "principal USD bn (FDIC thousands / 1e6); delinquency and net charge-offs in percent of principal"}


def static_sources(name, params=None):
    if name == "bank_ndfi_mix":
        return [FFIEC_SRC]
    if name == "bank_securitizations" and str((params or {}).get("symbol") or "").strip():
        return [FDIC_SRC, B.FFIEC_SRC]
    return [FDIC_SRC]
