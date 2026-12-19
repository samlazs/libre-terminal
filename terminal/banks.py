"""Bank views for Money & Banking (owner request 2026-11-19; sources probed that day, facts in HANDOFF "Money & Banking").

- bank_failures: FDIC failed-bank list (BankFind API, keyless), newest first.
- bank_quality: one bank holding company by ticker -> FFIEC NIC RSSD id (backend `federal_reserve/ffiec/institutions`)
  -> its largest FDIC-insured bank (BankFind `RSSDHCR`) -> quarterly credit quality and capital ratios from the FDIC
  call-report data: noncurrent loans, net charge-offs, leverage ratio, return on assets (all in percent).
"""

import datetime as dt
import re
import urllib.parse

import composite as C

FDIC = "https://banks.data.fdic.gov/api/"
FDIC_SRC = C.src("FDIC", "BankFind Suite API (failures, institutions, quarterly financials)", "https://banks.data.fdic.gov/docs/")
FFIEC_SRC = C.src("FFIEC NIC", "holding company identified by ticker (RSSD id)", "https://www.ffiec.gov/npw")
# FDIC field -> (label, what it is). FDIC reports these ratios in percent.
QUALITY = [("NCLNLSR", "Noncurrent loans", "loans 90+ days past due or nonaccrual, % of loans"),
           ("NTLNLSR", "Net charge-offs", "net charge-offs, % of average loans, annualized year to date"),
           ("RBC1AAJ", "Leverage ratio", "tier 1 capital, % of average assets"),
           ("ROA", "Return on assets", "net income, % of average assets, annualized year to date")]


# fetched beside the charted ratios for the company snapshot (Stage 3 8a-ext): net interest margin, percent, annualized YTD
EXTRA = [("NIMY", "Net interest margin", "net interest income, % of average earning assets, annualized year to date")]
FIELDS = [k for k, _, _ in QUALITY + EXTRA]


def _fdic(path, **params):
    url = FDIC + path + "?" + urllib.parse.urlencode(params)
    j = C.fetch(url, parse="json", timeout=40, ua=C.BROWSER_UA)
    return [r.get("data", r) for r in j.get("data") or []]


def _date_us(s):
    """FDIC failure dates come as M/D/YYYY."""
    try:
        m, d, y = (int(x) for x in str(s).split("/"))
        return dt.date(y, m, d).isoformat()
    except (TypeError, ValueError):
        return None


def _title(s):
    """FDIC names are upper case: title case, but abbreviations with "&" stay as written ("KENTLAND FS&LA" -> "Kentland FS&LA")."""
    return " ".join(w if "&" in w else w.capitalize() for w in str(s or "").split())


def failure_rows(raw):
    """FDIC failure records -> card rows. Amounts: FDIC sends thousands of dollars; shown in $ millions."""
    out = []
    for r in raw:
        def mn(k):
            v = r.get(k)
            x = C.num(v)
            return round(x / 1000, 1) if x is not None else None
        out.append({"failed": _date_us(r.get("FAILDATE")), "bank": _title(r.get("NAME")),
                    "location": ", ".join(x for x in (str(r.get("CITY") or "").title(), r.get("PSTALP")) if x),
                    "assets_mn": mn("QBFASSET"), "deposits_mn": mn("QBFDEP"), "est_loss_mn": mn("COST"),
                    "acquirer": _title(r.get("BIDNAME")) or None, "resolution": r.get("RESTYPE1") or r.get("RESTYPE")})
    return [r for r in out if r["failed"]]


def bank_failures(limit="30", **_):
    """Most recent U.S. bank failures (FDIC), newest first."""
    try:
        n = max(1, min(int(limit), 200))
    except (TypeError, ValueError):
        n = 30

    def run():
        return _fdic("failures", sort_by="FAILDATE", sort_order="DESC", limit=n,
                     fields="NAME,CITY,PSTALP,FAILDATE,QBFASSET,QBFDEP,COST,BIDNAME,RESTYPE1,RESTYPE")
    rows = failure_rows(C.cached_disk(f"fdic_failures_{n}", 12 * 3600, run))
    rows.sort(key=lambda r: r["failed"], reverse=True)
    as_of = C.newest_date(r["failed"] for r in rows)         # the newest closing date (rows are newest first)
    return {"results": rows, "sources": [FDIC_SRC], **({"as_of": as_of} if as_of else {"as_of_na": "The FDIC list returned no bank failures."})}


def lead_bank(holding_rssd):
    """The largest active FDIC-insured bank of a holding company: {CERT, NAME, ASSET} or None."""
    rows = _fdic("institutions", filters=f"RSSDHCR:{holding_rssd} AND ACTIVE:1", fields="NAME,CERT,ASSET,FED_RSSD",
                 sort_by="ASSET", sort_order="DESC", limit=1)
    return rows[0] if rows else None


def quality_series(raw):
    """FDIC quarterly financial rows -> {field: [[iso date, value], ...]} oldest first (REPDTE is YYYYMMDD)."""
    out = {k: [] for k in FIELDS}
    for r in sorted(raw, key=lambda r: str(r.get("REPDTE"))):
        d = str(r.get("REPDTE") or "")
        if len(d) != 8:
            continue
        iso = f"{d[:4]}-{d[4:6]}-{d[6:]}"
        for k in FIELDS:
            v = C.num(r.get(k))
            if v is not None:
                out[k].append([iso, round(v, 3)])
    return out


def holding_company(symbol="JPM"):
    """Look up a bank holding company by ticker in the FFIEC NIC directory."""
    sym = str(symbol or "JPM").strip().upper().split(",")[0]
    try:
        inst = C.api(C.V5, "federal_reserve/ffiec/institutions", ticker=sym) or []
    except C.CompositeError as e:
        C.partial_from(e, "FFIEC institution directory")
        inst = []
    if not inst:
        raise C.CompositeError(f"No U.S. bank holding company found for '{sym}' in the FFIEC directory. Use the ticker of a "
                               "U.S.-listed bank or of a foreign bank with U.S. operations (JPM, WFC, PNC, RY, TD).")
    for r in inst:
        if r.get("is_bank_holding_company") and r.get("rssd_id"):
            return r
    return inst[0]


def _cert_rssd(cert):
    """BankFind FED_RSSD identifies the insured bank. RSSDHCR is a separate relationship."""
    cert = str(cert).strip()
    if not re.fullmatch(r"[1-9][0-9]{0,5}", cert):
        raise C.CompositeError("Enter an FDIC certificate number.", kind="input")

    def run():
        rows = _fdic("institutions", filters=f"CERT:{cert} AND ACTIVE:1",
                     fields="NAME,CERT,ACTIVE,FED_RSSD,RSSDHCR,NAMEHCR,ASSET,REPDTE", limit=2)
        if len(rows) != 1 or str(rows[0].get("CERT")) != cert or str(rows[0].get("ACTIVE")) != "1":
            raise C.CompositeError(f"No unique active bank for FDIC certificate {cert}.", kind="not_covered")
        row = rows[0]
        rssd = str(row.get("FED_RSSD") or "").strip()
        if not re.fullmatch(r"[1-9][0-9]{0,9}", rssd):
            raise C.CompositeError(f"FDIC certificate {cert} has no verified bank RSSD.", kind="not_covered")
        parent = str(row.get("RSSDHCR") or "").strip()
        if parent == rssd or not re.fullmatch(r"[1-9][0-9]{0,9}", parent):
            parent = None
        assets = C.num(row.get("ASSET"))
        as_of = _date_us(row.get("REPDTE"))
        return {"cert": cert, "entity_type": "insured_bank", "name": row.get("NAME"), "rssd_id": rssd,
                "parent_rssd_id": parent, "holding_rssd_id": parent, "holding_name": row.get("NAMEHCR") if parent else None,
                "assets_mn": assets / 1000 if as_of and assets is not None and assets >= 0 else None,
                "as_of": as_of, "convention": "Insured bank assets in USD millions, from FDIC thousands. Holding RSSD is separate."}

    got = C.cached_disk("bank_cert_rssd_" + cert, 12 * 3600, run)
    return dict(got, sources=[FDIC_SRC])


def bank_rssd(symbol=None, cert=None, **_):
    """Resolve a ticker via FFIEC NIC or an insured bank certificate via FDIC, never mix the two."""
    if cert is not None:
        if symbol is not None:
            raise C.CompositeError("Choose a bank ticker or an FDIC certificate, not both.", kind="input")
        return _cert_rssd(cert)
    if symbol is None:
        symbol = "JPM"
    sym = str(symbol or "").strip().upper().split(",")[0]
    if not sym:
        raise C.CompositeError("Enter a bank ticker (for example JPM, BAC, WFC, C, RY).")
    C.us_only(sym, "The FFIEC bank directory")

    def run():
        hc = holding_company(sym)
        rssd = str(hc.get("rssd_id") or "").strip()
        if not rssd:
            raise C.CompositeError(f"No FFIEC RSSD identifier found for '{sym}'.")
        return {"symbol": sym, "rssd_id": rssd, "name": hc.get("legal_name") or hc.get("short_name") or sym}

    got = C.cached_disk("bank_rssd_" + sym.replace("/", "_"), 24 * 3600, run)
    return dict(got, sources=[FFIEC_SRC])


def quality_data(sym):
    """{holding, bank, cert, series} for a holding-company ticker, kept 12 hours on disk."""
    def run():
        hc = holding_company(sym)
        bank = lead_bank(hc["rssd_id"])
        if not bank:
            raise C.CompositeError(f"{hc.get('legal_name') or sym} has no FDIC-insured bank (FDIC BankFind).")
        raw = _fdic("financials", filters=f"CERT:{bank['CERT']}", fields="REPDTE," + ",".join(FIELDS),
                    sort_by="REPDTE", sort_order="DESC", limit=60)
        return {"holding": hc.get("legal_name") or sym, "bank": bank.get("NAME"), "cert": bank.get("CERT"), "series": quality_series(raw)}
    return C.cached_disk("bank_quality2_" + sym.replace("/", "_"), 12 * 3600, run)


SNAPSHOT_ROWS = [("NIMY", "NIM"), ("RBC1AAJ", "Tier 1 leverage"), ("NTLNLSR", "Net charge-off rate")]


def snapshot_rows(symbol):
    """Lead-bank figures for the company snapshot: {"title", "bank", "rows": [(label, "1.23%")]}, all from the latest FDIC
    quarter (a ratio not reported for that quarter is a dash, never an older quarter's figure); None when FDIC has nothing."""
    got = quality_data(str(symbol or "").strip().upper())
    series = got.get("series") or {}
    lasts = [pts[-1][0] for k, _ in SNAPSHOT_ROWS for pts in [series.get(k) or []] if pts]
    if not lasts:
        return None
    q = max(lasts)
    rows = []
    for k, label in SNAPSHOT_ROWS:
        pts = series.get(k) or []
        rows.append((label, f"{pts[-1][1]:.2f}%" if pts and pts[-1][0] == q else "–"))
    title = f"Bank (lead bank, FDIC, Q{(int(q[5:7]) - 1) // 3 + 1} {q[:4]})"
    return {"title": title, "bank": got.get("bank"), "cert": got.get("cert"), "rows": rows}


def bank_quality(symbol="JPM", **_):
    """Credit quality and capital of the bank behind a U.S.-listed bank holding company ticker, quarterly (FDIC)."""
    sym = str(symbol or "JPM").strip().upper().split(",")[0]
    C.us_only(sym, "FDIC call reports")
    got = quality_data(sym)
    traces = []
    for i, (k, label, what) in enumerate(QUALITY):
        pts = got["series"].get(k) or []
        if pts:
            traces.append({"type": "scatter", "mode": "lines", "name": f"{label}  {pts[-1][1]:.2f}%", "x": [p[0] for p in pts], "y": [p[1] for p in pts],
                           "line": {"width": 2, "color": C.PALETTE[i % len(C.PALETTE)]}, "hovertemplate": "%{y:.2f}%<extra>" + what + "</extra>",
                           "visible": True if k in ("NCLNLSR", "NTLNLSR") else "legendonly"})
    if not traces:
        raise C.CompositeError(f"FDIC has no quarterly financials for {got['bank']}.")
    lay = C._layout(True)
    lay["yaxis"]["ticksuffix"] = "%"
    last = max(t["x"][-1] for t in traces)
    lay["annotations"] = [C._note(f"{got['bank']} (FDIC cert {got['cert']}), the largest bank of {got['holding']}; quarter ended {last}. "
                                  "Leverage ratio and ROA are in the legend.")]
    return {"data": traces, "layout": lay, "sources": [FFIEC_SRC, FDIC_SRC]}
