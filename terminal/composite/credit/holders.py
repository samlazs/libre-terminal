"""/x/credit_holders: who holds private credit, commercial mortgages, agency securities and private-label MBS/ABS (Fed Z.1),
what U.S. securitization vehicles hold (Z.1 S.125), and who originates euro-area securitised loans (ECB FVC).

Fed Z.1: the release's bulk CSV ZIP (one keyless static file, every table, millions of dollars, end of quarter), read
once and kept 12 hours on disk; no Data Download Program session. Series codes: FL = book value, LM = market value.
ECB FVC: financial vehicle corporation statistics (SDMX, millions of euro, end of quarter), kept 12 hours on disk.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import zipfile

import composite as C

Z1_URL = "https://www.federalreserve.gov/releases/z1/current/z1_csv_files.zip"
Z1_PAGE = "https://www.federalreserve.gov/releases/z1/"
ECB_URL = ("https://data-api.ecb.europa.eu/service/data/FVC/Q.U2.N.F+T+S.A20+T00.A.1.A1.0000.00+E1+E2+E3+E4+R0+ZZ.Z01.E"
           "?format=csvdata&detail=dataonly")
ECB_PAGE = "https://data.ecb.europa.eu/data/datasets/FVC"
DISK_TTL = 12 * 3600
RANGES = {"5Y": 5, "10Y": 10, "20Y": 20, "MAX": None}
RANGE_OPTIONS = [{"label": k, "value": k} for k in RANGES]
VIEW_OPTIONS = [{"label": "Share (%)", "value": "share"}, {"label": "Level", "value": "level"}]

# preset -> label, table, total (or reference line), basis, holder buckets [(label, [codes])]. Buckets of a table with a
# total add up to it exactly (checked on every answer); private_abs has no total, so its shares are of the holders listed.
Z1 = {
    "private_credit": {
        "label": "Private credit loans by holder (Z.1 F.4.4)", "table": "F4_4_s", "total": "FL893067205.Q",
        "basis": "Book value (FL); private debt funds at cost.",
        "holders": [("BDCs", ["FL453067203.Q"]), ("Private debt funds", ["FL443067205.Q"]), ("Rest of the world", ["FL263067205.Q"]),
                    ("Interval & tender-offer funds", ["FL463067205.Q"]), ("ABS issuers (CLOs)", ["FL673067205.Q"])]},
    "cre_mortgages": {
        "label": "Commercial mortgages by holder (Z.1 F.4.5c)", "table": "F4_5c_s", "total": "FL893065505.Q",
        "basis": "Book value (FL).",
        "holders": [("Banks", ["FL763065505.Q", "FL753065503.Q", "FL743065505.Q"]), ("CMBS & ABS issuers", ["FL673065505.Q"]),
                    ("Life insurers", ["FL543065505.Q"]), ("Mortgage REITs", ["FL643065573.Q"]), ("Credit unions", ["FL473065503.Q"]),
                    ("Nonfinancial business", ["FL103065505.Q", "FL113065503.Q"]), ("Government", ["FL313065505.Q", "FL213065503.Q"]),
                    ("Other", ["FL153065505.Q", "FL513065505.Q", "FL573065505.Q", "FL223065545.Q", "FL413065505.Q", "FL613065503.Q"])]},
    "agency_mbs": {
        "label": "Agency- and GSE-backed securities by holder (Z.1 F.3.3)", "table": "F3_3_s", "total": "FL893061705.Q",
        "basis": "Agency MBS pools and GSE debt together. Holders mostly at market value (LM), the total at book value (FL).",
        "holders": [("Banks & credit unions", ["LM763061705.Q", "LM753061703.Q", "LM743061703.Q", "LM473061705.Q"]),
                    ("Federal Reserve", ["LM713061705.Q"]), ("Rest of the world", ["LM263061705.Q"]), ("Money market funds", ["FL633061700.Q"]),
                    ("Dealers, GSEs & mortgage REITs", ["LM663061705.Q", "LM403061705.Q", "LM643061773.Q"]),
                    ("Insurers & pension funds", ["LM513061705.Q", "LM543061705.Q", "LM573061705.Q", "LM343061705.Q", "LM223061743.Q"]),
                    ("Mutual funds", ["LM653061703.Q"]),
                    ("Households & other", ["LM153061705.Q", "LM103061703.Q", "FL313061703.Q", "LM213061703.Q", "LM623061703.Q",
                                            "FL673061703.Q", "LM733061703.Q"])]},
    "private_abs": {
        "label": "Private-label MBS and ABS by holder (Z.1 F.3.5, holders with an MBS/ABS line)", "table": "F3_5_s",
        "reference": ("ABS issuers' bonds outstanding (book)", "FL673163005.Q"),
        "basis": "Holders at market value (LM); only the sectors Z.1 splits out (others hold MBS/ABS inside 'corporate bonds'). "
                 "Shares are of the holders listed; the dotted line (level) is ABS issuers' bonds outstanding at book value (FL).",
        "holders": [("Life insurers (general accounts)", ["LM543063675.Q"]), ("Rest of the world", ["LM263063603.Q"]),
                    ("P&C insurers", ["LM513063605.Q"]), ("Banks (private MBS & CMOs)", ["LM763063605.Q"]),
                    ("Credit unions", ["LM473063605.Q"]), ("GSEs", ["LM403063605.Q"])]},
    "abs_collateral": {
        "label": "What U.S. ABS issuers hold (Z.1 S.125 asset side)", "table": "S125s1_3_s", "total": "FL674090005.Q",
        "basis": "Book value (FL): financial assets of issuers of asset-backed securities.",
        "holders": [("1-4 family mortgages", ["FL673065105.Q"]), ("Commercial mortgages", ["FL673065505.Q"]),
                    ("Other securitized loans", ["FL673069005.Q"]), ("Funding agreements", ["FL673090543.Q"]),
                    ("Multifamily mortgages", ["FL673065405.Q"]), ("Trade receivables & consumer credit", ["FL673070003.Q", "FL673066000.Q"]),
                    ("Private credit loans", ["FL673067205.Q"]), ("Treasury & agency securities", ["FL673061103.Q", "FL673061703.Q"])]},
}
# ECB FVC series key suffixes (Q.U2.N.<sector>.<item>.A.1.A1.0000.<originator>.Z01.E) -> label
FVC_TOTAL = ("F", "A20", "00")
FVC_ORIGINATORS = [("Euro-area banks (MFIs)", ("F", "A20", "E1")), ("Euro-area non-banks (OFIs, funds, insurers, pensions)", ("F", "A20", "E3")),
                   ("Non-euro-area originators", ("F", "A20", "R0")), ("Euro-area non-financial corporations", ("F", "A20", "E4")),
                   ("Euro-area general government", ("F", "A20", "E2"))]
FVC_LINES = [("Traditional FVCs: total assets (line)", ("T", "T00", "ZZ")), ("Synthetic FVCs: total assets (line)", ("S", "T00", "ZZ"))]
FVC_ALL_ASSETS = ("F", "T00", "ZZ")
EURO = {"label": "Euro-area securitised loans by originator (ECB FVC)",
        "basis": "ECB financial vehicle corporation statistics, outstanding amounts at the end of the quarter."}

PRESET_OPTIONS = [{"label": v["label"], "value": k} for k, v in Z1.items()] + [{"label": EURO["label"], "value": "euro_fvc"}]
SRC_Z1 = C.src("Federal Reserve", "Financial Accounts of the United States (Z.1), bulk CSV: tables F.4.4, F.4.5c, F.3.3, F.3.5, "
               "S.125 (millions of dollars, end of quarter)", Z1_PAGE)
SRC_ECB = C.src("ECB", "Financial vehicle corporations (FVC): securitised loans by originator, total assets by type of "
                "securitisation (millions of euro, end of quarter)", ECB_PAGE)


def quarter_end(label):
    """'2026:Q3' (Z.1) or '2026-Q3' (ECB) -> '2026-09-30'; None for anything else."""
    s = str(label or "").strip().replace(":", "-")
    try:
        y, q = s.split("-Q")
        y, q = int(y), int(q)
    except ValueError:
        return None
    if not 1 <= q <= 4:
        return None
    m = q * 3
    return (dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1)).isoformat()


def z1_codes():
    """{table: [codes]} every preset needs."""
    out = {}
    for p in Z1.values():
        codes = [c for _, cs in p["holders"] for c in cs] + [p.get("total") or p["reference"][1]]
        out.setdefault(p["table"], [])
        out[p["table"]] += [c for c in codes if c not in out[p["table"]]]
    return out


def parse_z1_csv(text, codes):
    """One Z.1 CSV table -> {"dates": [quarter ends], "series": {code: [value in $mn or None]}} for the codes asked
    (a code the table repeats is read from its first column)."""
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return {"dates": [], "series": {}}
    head = rows[0]
    col = {}
    for i, h in enumerate(head):
        col.setdefault(h.strip(), i)
    missing = [c for c in codes if c not in col]
    if missing:
        raise C.CompositeError(f"The Z.1 file no longer has series {', '.join(missing[:3])}.", kind="upstream")
    dates, series = [], {c: [] for c in codes}
    for r in rows[1:]:
        d = quarter_end(r[0] if r else "")
        if not d:
            continue
        dates.append(d)
        for c in codes:
            series[c].append(C.num(r[col[c]]) if col[c] < len(r) else None)
    return {"dates": dates, "series": series}


def read_z1_zip(body, need=None):
    """The Z.1 bulk ZIP -> {table: parse_z1_csv(...)} for the tables and codes asked (default: every preset's)."""
    need = need or z1_codes()
    try:
        z = zipfile.ZipFile(io.BytesIO(body))
    except zipfile.BadZipFile:
        raise C.CompositeError("The Federal Reserve sent a damaged Z.1 file.", kind="upstream") from None
    names = {n.lower(): n for n in z.namelist()}
    out = {}
    for table, codes in need.items():
        name = names.get(f"csv/{table.lower()}.csv")
        if not name:
            raise C.CompositeError(f"The Z.1 file has no table {table}.", kind="upstream")
        out[table] = parse_z1_csv(z.read(name).decode("utf-8", "replace"), codes)
    return out


def _z1():
    def load():
        return read_z1_zip(C.fetch(Z1_URL, parse="bytes", timeout=90))
    return C.cached_disk("credit_z1_v1", DISK_TTL, load)


def parse_fvc_csv(text):
    """ECB FVC CSV -> {(sector, item, originator): {quarter end: value in EUR mn}}. The dimension columns are read by name
    (FVC_REP_SECTOR, FVC_ITEM, FVC_ORI_SECTOR), else from the series key FVC.Q.U2.N.<sector>.<item>.A.1.A1.0000.<originator>.Z01.E."""
    out = {}
    for r in csv.DictReader(io.StringIO(text or "")):
        parts = str(r.get("KEY") or "").split(".")
        dims = (r.get("FVC_REP_SECTOR"), r.get("FVC_ITEM"), r.get("FVC_ORI_SECTOR"))
        if not all(dims):
            dims = (parts[4], parts[5], parts[10]) if len(parts) == 13 else (None, None, None)
        d, v = quarter_end(r.get("TIME_PERIOD")), C.num(r.get("OBS_VALUE"))
        if not all(dims) or not d or v is None:
            continue
        out.setdefault(tuple(str(x).strip() for x in dims), {})[d] = v
    return out


def _fvc():
    def load():
        got = parse_fvc_csv(C.fetch(ECB_URL, parse="text", timeout=40))
        if FVC_TOTAL not in got:
            raise C.CompositeError("The ECB sent no FVC securitised-loan series.", kind="upstream")
        return {"|".join(k): v for k, v in got.items()}           # JSON keys
    raw = C.cached_disk("credit_ecb_fvc_v2", DISK_TTL, load)
    return {tuple(k.split("|")): v for k, v in raw.items()}


def bucket_series(tab, holders, scale=1e-3):
    """Sum each bucket's codes per date, $mn -> $bn (scale); a date where any code is blank leaves the bucket blank."""
    out = []
    for label, codes in holders:
        vals = []
        for i in range(len(tab["dates"])):
            xs = [tab["series"][c][i] for c in codes]
            vals.append(None if any(x is None for x in xs) else round(sum(xs) * scale, 3))
        out.append((label, vals))
    return out


def shares(buckets):
    """[(label, [level])] -> [(label, [percent of the sum of the buckets that date])]; blank where any bucket is blank."""
    n = len(buckets[0][1]) if buckets else 0
    tot = []
    for i in range(n):
        xs = [b[1][i] for b in buckets]
        tot.append(None if any(x is None for x in xs) or not sum(xs) else sum(xs))
    return [(lbl, [None if tot[i] is None or vals[i] is None else round(vals[i] / tot[i] * 100, 2) for i in range(n)])
            for lbl, vals in buckets]


def _start(rng, today):
    years = RANGES[rng]
    return None if years is None else C.minus_months(today, 12 * years).isoformat()


def _first_nonzero(dates, buckets):
    for i in range(len(dates)):
        if any(vals[i] for _, vals in buckets):
            return i
    return len(dates)


def _stack_trace(label, x, y, i, fmt):
    color = C.PALETTE[i % len(C.PALETTE)]
    return {"type": "scatter", "mode": "lines", "name": label, "x": x, "y": y, "stackgroup": "one", "line": {"width": 0.8, "color": color},
            "fillcolor": color, "hovertemplate": fmt + "<extra>" + label + "</extra>", "connectgaps": False}


def _line_trace(label, x, y, fmt):
    return {"type": "scatter", "mode": "lines", "name": label, "x": x, "y": y, "line": {"width": 1.6, "dash": "dot", "color": C.INK["text2"]},
            "hovertemplate": fmt + "<extra>" + label + "</extra>", "connectgaps": False}


def _last(vals):
    return next((v for v in reversed(vals) if v is not None), None)


def newest_with_data(x, traces):
    """The latest date at which any trace has a figure (None when none has)."""
    for i in reversed(range(len(x))):
        if any(t["y"][i] is not None for t in traces):
            return x[i]
    return None


def last_full(total, buckets):
    """Index of the latest date where the total and every bucket have a figure (None when there is none)."""
    for i in reversed(range(len(total))):
        if total[i] and all(b[1][i] is not None for b in buckets):
            return i
    return None


def credit_holders(preset="private_credit", view="share", range="10Y", today=None, **_):
    """Holder shares (%) or levels (USD bn / EUR bn) of a structured or private credit market, quarterly."""
    p = str(preset or "private_credit").strip().lower()
    if p not in Z1 and p != "euro_fvc":
        raise C.CompositeError(f"Choose a market: {', '.join(list(Z1) + ['euro_fvc'])} ('{p[:30]}' is not one).", kind="input", status=400)
    vw = "level" if str(view or "").strip().lower() == "level" else "share"
    rng = str(range or "10Y").strip().upper()
    rng = rng if rng in RANGES else "10Y"
    today = dt.date.fromisoformat(str(today)[:10]) if today else dt.date.today()
    start = _start(rng, today)
    notes, lines = [], []
    if p == "euro_fvc":
        fvc = _fvc()
        dates = sorted(fvc[FVC_TOTAL])
        tot = [None if fvc[FVC_TOTAL].get(d) is None else round(fvc[FVC_TOTAL][d] / 1e3, 3) for d in dates]
        buckets = [(lbl, [None if fvc.get(k, {}).get(d) is None else round(fvc[k][d] / 1e3, 3) for d in dates]) for lbl, k in FVC_ORIGINATORS]
        i = last_full(tot, buckets)
        if i is not None:
            parts = [b[1][i] for b in buckets]
            if abs(sum(parts) - tot[i]) > 0.005 * abs(tot[i]):
                notes.append(f"The originators listed add up to €{sum(parts):,.0f} bn against a total of €{tot[i]:,.0f} bn at {dates[i]}.")
        lines = [(lbl, [None if fvc.get(k, {}).get(d) is None else round(fvc[k][d] / 1e3, 3) for d in dates]) for lbl, k in FVC_LINES]
        label, basis, ccy, src = EURO["label"], EURO["basis"], "EUR", SRC_ECB
        syn, allv = fvc.get(FVC_LINES[1][1], {}), fvc.get(FVC_ALL_ASSETS, {})
        dl = dates[-1] if dates else None
        if dl and syn.get(dl) is not None and allv.get(dl):
            notes.append(f"Synthetic securitisation FVCs: €{syn[dl] / 1e3:,.1f} bn of €{allv[dl] / 1e3:,.1f} bn FVC total assets "
                         f"({syn[dl] / allv[dl] * 100:.1f}%) at {dl}.")
    else:
        spec = Z1[p]
        tab = _z1()[spec["table"]]
        dates = tab["dates"]
        buckets = bucket_series(tab, spec["holders"])
        label, basis, ccy, src = spec["label"], spec["basis"], "USD", SRC_Z1
        if spec.get("total"):
            total = [None if v is None else round(v / 1e3, 3) for v in tab["series"][spec["total"]]]
            lines = [("Total outstanding (line)", total)]
            i = last_full(total, buckets)
            if i is not None:
                parts = [b[1][i] for b in buckets]
                if abs(sum(parts) - total[i]) > 0.005 * abs(total[i]):
                    notes.append(f"The holders listed add up to ${sum(parts):,.0f} bn against a total of ${total[i]:,.0f} bn at {dates[i]}.")
        else:
            ref_label, ref_code = spec["reference"]
            lines = [(ref_label + " (line)", [None if v is None else round(v / 1e3, 3) for v in tab["series"][ref_code]])]
    lo = max(_first_nonzero(dates, buckets), next((i for i, d in enumerate(dates) if start is None or d >= start), len(dates)))
    x = dates[lo:]
    if not x:
        raise C.CompositeError(f"No {label} data since {start}.", kind="upstream")
    buckets = [(lbl, vals[lo:]) for lbl, vals in buckets]
    lines = [(lbl, vals[lo:]) for lbl, vals in lines]
    sym = "€" if ccy == "EUR" else "$"
    traces = []
    if vw == "share":
        for i, (lbl, vals) in enumerate(shares(buckets)):
            last = _last(vals)
            traces.append(_stack_trace(lbl + ("" if last is None else f"  {last:.1f}%"), x, vals, i, "%{y:.1f}%"))
    else:
        for i, (lbl, vals) in enumerate(buckets):
            last = _last(vals)
            traces.append(_stack_trace(lbl + ("" if last is None else f"  {sym}{last:,.0f}bn"), x, vals, i, sym + "%{y:,.1f} bn"))
        for lbl, vals in lines:
            last = _last(vals)
            traces.append(_line_trace(lbl + ("" if last is None else f"  {sym}{last:,.0f}bn"), x, vals, sym + "%{y:,.1f} bn"))
    as_of = newest_with_data(x, traces)
    if as_of is None:
        raise C.CompositeError(f"No {label} figures in this range.", kind="upstream")
    lay = C._layout(True)
    unit = "share of the holders listed, %" if vw == "share" else f"{ccy} bn"
    lay["yaxis"].update(title={"text": unit, "font": {"size": 10}}, **({"ticksuffix": "%", "range": [0, 100]} if vw == "share" else {"tickprefix": sym, "tickformat": ",~f"}))
    lay["annotations"] = [C._note(f"{'Fed Z.1' if ccy == 'USD' else 'ECB FVC'}, end of quarter · to {as_of}")]
    notes.insert(0, basis)
    return {"data": traces, "layout": lay, "sources": [src], "as_of": as_of, "notes": notes,
            "units": {"share": "pct", "level": "usd_bn" if ccy == "USD" else "eur_bn"},
            "convention": (f"{label}; " + ("each holder's share of the holders listed that quarter, percent" if vw == "share"
                                           else f"amounts outstanding, {ccy} bn (source millions / 1,000)")),
            "currency": ccy, "basis": basis,
            "controls": {"freq": "quarterly", "ranges": list(RANGES), "range": rng}}


def static_sources(name, params=None):
    p = str((params or {}).get("preset") or "private_credit").strip().lower()
    return [SRC_ECB] if p == "euro_fvc" else [SRC_Z1]
