"""Systemic-stress and market-plumbing views (owner backlog 7). Keyless public sources, standard library only.

/x/sofr_spreads        SOFR 99th percentile minus IORB, and minus the SOFR 1st percentile, in bp. NY Fed SOFR percentiles
                       (percent, 2 decimals) against FRED IORB (calendar days). Same business day only: a SOFR day without an
                       IORB value of that very day is left blank and counted in a note, never filled from the day before.
/x/ofr_repo            OFR Short-term Funding Monitor (U.S. Repo Markets release): overnight/open average rate (%) or
                       transaction volume (USD bn) of the DVP, GCF and tri-party segments, preliminary vintage. The
                       non-centrally cleared bilateral (NCCBR) collection is not in the public API (checked 2026-12-08).
/x/ndfi_loans          H.8 loans to nondepository financial institutions (all commercial banks, SA, USD bn): level and the
                       change over exactly 52 weeks. YoY windows that span the 2025 reclassification steps are left blank.
/x/auction_stress      Treasury nominal coupon auctions (Fiscal Data auctions_query): primary-dealer takedown =
                       primary_dealer_accepted / comp_accepted, bid-to-cover, and high minus median yield in bp (a proxy
                       for the tail: Fiscal Data has no when-issued yield).
/x/ust_leveraged_funds CFTC Traders in Financial Futures, futures only: leveraged funds long minus short by Treasury contract.
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
import urllib.parse

import composite as C

RANGES = {"6M": 6, "1Y": 12, "3Y": 36, "5Y": 60, "10Y": 120}
RANGE_OPTIONS = [{"label": k, "value": k} for k in RANGES]

NYFED_URL = "https://markets.newyorkfed.org/api/rates/secured/sofr/search.json?startDate={start}&endDate={end}"
OFR_URL = "https://data.financialresearch.gov/v1/series/timeseries?mnemonic={m}&start_date={start}"
FISCAL_URL = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/auctions_query"
TFF_URL = "https://publicreporting.cftc.gov/resource/gpe5-46if.json"

SRC_NYFED = C.src("NY Fed", "SOFR and its 1st / 99th volume-weighted percentiles, percent, by business day",
                  "https://www.newyorkfed.org/markets/reference-rates/sofr")
SRC_IORB = C.src("FRED", "IORB: interest rate on reserve balances, percent (calendar days)", "https://fred.stlouisfed.org/series/IORB")
SRC_OFR = C.src("OFR", "Short-term Funding Monitor, U.S. Repo Markets release: DVP, GCF and tri-party overnight/open, preliminary",
                "https://www.financialresearch.gov/short-term-funding-monitor/datasets/repo/")
SRC_H8 = C.src("FRED", "H.8 loans to nondepository financial institutions, all commercial banks, weekly, SA (LNFACBW027SBOG)",
               "https://fred.stlouisfed.org/series/LNFACBW027SBOG")
SRC_FISCAL = C.src("U.S. Treasury Fiscal Data", "Treasury securities auctions data (auctions_query): results by auction",
                   "https://fiscaldata.treasury.gov/datasets/treasury-securities-auctions-data/")
SRC_TFF = C.src("CFTC", "Traders in Financial Futures, futures only (CFTC report dates)",
                "https://publicreporting.cftc.gov/Commitments-of-Traders/TFF-Futures-Only/gpe5-46if")


def _get_json(url, timeout=30):
    """One JSON answer; some OFR routes send gzip whatever the request asked."""
    body = C.fetch(url, parse="bytes", timeout=timeout)
    if body[:2] == b"\x1f\x8b":
        body = gzip.decompress(body)
    try:
        return json.loads(body.decode("utf-8"))
    except ValueError:
        raise C.CompositeError("The source did not answer with JSON.", kind="upstream") from None


def _range(rng, default):
    r = str(rng or default).upper()
    return r if r in RANGES else default


def _start(rng, today):
    return C.minus_months(today, RANGES[rng]).isoformat()


def _today(today):
    if isinstance(today, str):
        return dt.date.fromisoformat(today[:10])
    return today or dt.date.today()


def _r(v, nd=2):
    return None if v is None else round(v, nd)


def spread_bp(a, b):
    """a - b, both in percent, in basis points (2 decimals keep the arithmetic exact for 2-decimal rates); None if either is missing."""
    a, b = C.num(a), C.num(b)
    return None if a is None or b is None else round((a - b) * 100, 2)


def _line(name, x, y, i, unit_fmt, yaxis=None, kind="scatter"):
    t = {"type": kind, "name": name, "x": x, "y": y, "marker": {"color": C.PALETTE[i % len(C.PALETTE)]},
         "hovertemplate": unit_fmt + "<extra>" + name.split("  ")[0] + "</extra>"}
    if kind == "scatter":
        t.update(mode="lines", line={"width": 1.6, "color": C.PALETTE[i % len(C.PALETTE)]}, connectgaps=False)
    if yaxis:
        t["yaxis"] = yaxis
    return t


def _last(ys, fmt):
    v = next((y for y in reversed(ys) if y is not None), None)
    return "" if v is None else "  " + fmt.format(v)


# ---------------------------------------------------------------- 1. SOFR percentiles against IORB
def _sofr_rows(start, end):
    def load():
        j = _get_json(NYFED_URL.format(start=start, end=end))
        rows = {}
        for r in (j or {}).get("refRates") or []:
            d = str(r.get("effectiveDate") or "")[:10]
            if d:
                rows[d] = (C.num(r.get("percentRate")), C.num(r.get("percentPercentile1")), C.num(r.get("percentPercentile99")))
        if not rows:
            raise C.CompositeError("The NY Fed sent no SOFR rows for this range.", kind="upstream")
        return sorted(rows.items())
    return C.cached(("plumbing", "sofr", start, end), 3600, load)


def _iorb(start):
    def load():
        d, _ = C._fred_any(["IORB"], start)
        return {p[0]: C.num(p[1]) for p in d.get("IORB") or []}
    return C.cached(("plumbing", "iorb", start), 3600, load)


def _newest_dated(x, *series):
    """The newest date on which any plotted series has a value (a blank last row is never the as-of), or None."""
    return next((d for i, d in reversed(list(enumerate(x))) if any(s[i] is not None for s in series)), None)


def sofr_spreads(range="1Y", today=None, **_):
    today = _today(today)
    rng = _range(range, "1Y")
    start = _start(rng, today)
    rows = _sofr_rows(start, today.isoformat())
    notes = []
    try:
        iorb = _iorb(start)
    except C.CompositeError as e:
        C.partial_from(e, "FRED IORB")
        iorb = {}
        notes.append("IORB (FRED) did not answer: SOFR99 - IORB is blank.")
    x = [d for d, _ in rows]
    vs_iorb = [spread_bp(p99, iorb.get(d)) if p99 is not None else None for d, (_, _, p99) in rows]
    width = [spread_bp(p99, p1) for _, (_, p1, p99) in rows]
    if iorb:
        unmatched = [d for d, (_, _, p99) in rows if p99 is not None and iorb.get(d) is None]
        if unmatched:
            notes.append(f"SOFR99 - IORB left blank on {len(unmatched)} day{'s' if len(unmatched) != 1 else ''} without an IORB value for "
                         f"that same day (last: {unmatched[-1]}); never carried over from another day.")
    if all(v is None for v in vs_iorb + width):
        raise C.CompositeError("No SOFR percentile was published in this range.", kind="upstream")
    as_of = _newest_dated(x, vs_iorb, width)
    traces = [_line("SOFR99 - IORB" + _last(vs_iorb, "{:+.0f} bp"), x, vs_iorb, 0, "%{y:+.0f} bp"),
              _line("SOFR99 - SOFR1" + _last(width, "{:+.0f} bp"), x, width, 1, "%{y:+.0f} bp")]
    lay = C._layout(True)
    lay["yaxis"].update(ticksuffix=" bp", zeroline=True, zerolinecolor=C.INK["muted"], zerolinewidth=1,
                        title={"text": "spread, bp", "font": {"size": 10}})
    lay["annotations"] = [C._note(f"NY Fed SOFR percentiles; IORB from FRED; same day only · to {as_of}")]
    return {"data": traces, "layout": lay, "sources": [SRC_NYFED, SRC_IORB], "as_of": as_of, "notes": notes, "units": {"spread": "bp"},
            "convention": "SOFR 99th percentile minus IORB, and minus the SOFR 1st percentile, in bp, matched on the same business day",
            "controls": {"freq": "daily", "ranges": list(RANGES), "range": rng}}


# ---------------------------------------------------------------- 1b. OFR repo segments
OFR_SEGMENTS = (("DVP", "DVP (FICC)"), ("GCF", "GCF (FICC)"), ("TRI", "Tri-party"))
OFR_VIEWS = {"rates": ("AR", "%", "rate", "overnight/open average rate, %"), "volumes": ("TV", "usd_bn", "volume", "overnight/open transaction volume, USD bn")}
OFR_VIEW_OPTIONS = [{"label": "Rates", "value": "rates"}, {"label": "Volumes", "value": "volumes"}]
NCCBR_NOTE = ("The OFR's non-centrally cleared bilateral repo (NCCBR) collection is not published in the Short-term Funding Monitor "
              "API; DVP, GCF and tri-party are shown.")


def _ofr(mnemonic, start):
    def load():
        j = _get_json(OFR_URL.format(m=urllib.parse.quote(mnemonic), start=start))
        if not isinstance(j, list):
            raise C.CompositeError(f"OFR sent no series for {mnemonic}.", kind="upstream")
        return [(str(p[0])[:10], C.num(p[1])) for p in j if isinstance(p, list) and len(p) == 2]
    return C.cached(("plumbing", "ofr", mnemonic, start), 3600, load)


def ofr_repo(view="rates", range="1Y", today=None, **_):
    today = _today(today)
    rng = _range(range, "1Y")
    view = view if view in OFR_VIEWS else "rates"
    code, unit, key, what = OFR_VIEWS[view]
    start = _start(rng, today)
    traces, newest, notes = [], [], [NCCBR_NOTE]
    for i, (seg, label) in enumerate(OFR_SEGMENTS):
        m = f"REPO-{seg}_{code}_OO-P"
        try:
            pts = _ofr(m, start)
        except C.CompositeError as e:
            C.partial_from(e, f"OFR {m}")
            notes.append(f"OFR {m} did not answer: {label} is missing.")
            continue
        x = [d for d, _ in pts]
        y = [_r(v) if unit == "%" else _r(v / 1e9 if v is not None else None) for _, v in pts]
        if not any(v is not None for v in y):
            continue
        newest.append(max(d for d, v in zip(x, y) if v is not None))
        fmt = "{:.2f}%" if unit == "%" else "{:,.0f} bn"
        traces.append(_line(label + _last(y, fmt), x, y, i, "%{y:.2f}%" if unit == "%" else "$%{y:,.0f} bn"))
    if not traces:
        raise C.CompositeError("The OFR Short-term Funding Monitor did not answer for any repo segment.", kind="upstream")
    lay = C._layout(True)
    if unit == "%":
        lay["yaxis"].update(ticksuffix="%", title={"text": what, "font": {"size": 10}})
    else:
        lay["yaxis"].update(tickprefix="$", ticksuffix=" bn", tickformat=",~f", title={"text": what, "font": {"size": 10}})
    as_of = max(newest)
    lay["annotations"] = [C._note(f"OFR repo, preliminary · to {as_of}")]
    return {"data": traces, "layout": lay, "sources": [SRC_OFR], "as_of": as_of, "notes": notes, "units": {key: unit},
            "convention": f"OFR U.S. Repo Markets, {what}, preliminary vintage; missing days are disclosure edits or no trading, left blank",
            "controls": {"freq": "daily", "ranges": list(RANGES), "range": rng}}


# ---------------------------------------------------------------- 2. H.8 loans to nondepository financial institutions
NDFI_ID = "LNFACBW027SBOG"
# Level steps in the series at quarter starts in 2025 (week of 2025-01-01: +236 bn; 2025-04-02: +66 bn; 2025-07-02: +68 bn, against
# about +5 bn in a usual week) that come with the revised Call Report Schedule RC-C reporting of loans to nondepository
# financial institutions (Memorandum item 17). A YoY window containing one of them is not a growth rate.
NDFI_BREAKS = ("2025-01-01", "2025-04-02", "2025-07-02")
NDFI_NOTE = ("Break: in 2025 banks reclassified loans to nondepository financial institutions with the revised Call Report Schedule "
             "RC-C (Memorandum item 17); the level steps up in the weeks of 2025-01-01, 2025-04-02 and 2025-07-02. "
             "YoY is left blank where its 52 weeks span one of those weeks.")


def yoy_52w(points, breaks=NDFI_BREAKS):
    """[(date, level)] -> [(date, YoY %)]: against the observation exactly 364 days earlier, None if there is none or the window
    spans a declared break week (base date < break <= date)."""
    lv = {str(d)[:10]: C.num(v) for d, v in points}
    out = []
    for d in sorted(lv):
        base = (dt.date.fromisoformat(d) - dt.timedelta(weeks=52)).isoformat()
        a, b = lv[d], lv.get(base)
        if a is None or not b or any(base < br <= d for br in breaks):
            out.append((d, None))
        else:
            out.append((d, round((a / b - 1) * 100, 2)))
    return out


def ndfi_loans(range="5Y", today=None, **_):
    today = _today(today)
    rng = _range(range, "5Y")
    start = _start(rng, today)
    fetch_from = (dt.date.fromisoformat(start) - dt.timedelta(weeks=53)).isoformat()      # room for the first 52-week base

    def load():
        d, _m = C._fred_any([NDFI_ID], fetch_from)
        return [(p[0], C.num(p[1])) for p in d.get(NDFI_ID) or [] if C.num(p[1]) is not None]
    pts = C.cached(("plumbing", "ndfi", fetch_from), 3 * 3600, load)
    if not pts:
        raise C.CompositeError(f"FRED sent no data for {NDFI_ID}.", kind="upstream")
    shown = [(d, v) for d, v in pts if d >= start]
    if not shown:
        raise C.CompositeError(f"FRED has no {NDFI_ID} observation since {start}.", kind="upstream")
    yoy = [(d, v) for d, v in yoy_52w(pts) if d >= start]
    x = [d for d, _ in shown]
    lvl = [_r(v, 1) for _, v in shown]
    yy = [v for _, v in yoy]
    traces = [_line("Loans to nondepository" + _last(lvl, "${:,.0f} bn"), x, lvl, 0, "$%{y:,.0f} bn"),
              _line("YoY (52w)" + _last(yy, "{:+.1f}%"), [d for d, _ in yoy], yy, 1, "%{y:+.1f}%", yaxis="y2")]
    lay = C._layout(True)
    lay["margin"]["r"] = 48
    lay["yaxis"].update(tickprefix="$", ticksuffix=" bn", tickformat=",~f", title={"text": "USD bn, SA", "font": {"size": 10, "color": C.PALETTE[0]}})
    lay["yaxis2"] = {"overlaying": "y", "side": "right", "showgrid": False, "zeroline": True, "zerolinecolor": C.INK["muted"], "automargin": True,
                     "ticksuffix": "%", "title": {"text": "YoY", "font": {"size": 10, "color": C.PALETTE[1]}}}
    lay["shapes"] = [{"type": "line", "xref": "x", "yref": "paper", "x0": b, "x1": b, "y0": 0, "y1": 1,
                      "line": {"color": C.INK["muted"], "width": 1, "dash": "dot"}} for b in NDFI_BREAKS if b >= start]
    lay["annotations"] = [C._note(f"H.8, all commercial banks, weekly (Wednesday) · to {x[-1]} · dotted: 2025 reclassification")]
    return {"data": traces, "layout": lay, "sources": [SRC_H8], "as_of": x[-1], "notes": [NDFI_NOTE],
            "units": {"level": "usd_bn", "yoy": "%"},
            "convention": "level in USD bn, seasonally adjusted; YoY = level / level exactly 52 weeks earlier - 1",
            "controls": {"freq": "weekly", "ranges": list(RANGES), "range": rng}}


# ---------------------------------------------------------------- 3. Treasury auction demand stress
AUCTION_STALE_DAYS = 45        # every coupon term auctions at least monthly (new issue or reopening), the 20Y and 30Y included
TERMS = ("2-Year", "3-Year", "5-Year", "7-Year", "10-Year", "20-Year", "30-Year")
TERM_OPTIONS = [{"label": t.replace("-Year", "Y"), "value": t} for t in TERMS]
AUCTION_FIELDS = ("auction_date,security_type,security_term,original_security_term,reopening,inflation_index_security,floating_rate,"
                  "high_yield,avg_med_yield,bid_to_cover_ratio,primary_dealer_accepted,comp_accepted,total_accepted")
TAIL_NOTE = ("High minus median yield is a proxy for the auction tail: the tail proper is the high yield against the when-issued yield "
             "at 1 PM, which Fiscal Data does not publish.")


def _fd(v):
    """Fiscal Data numbers come as text, with the word "null" for none."""
    return None if v in (None, "", "null") else C.num(v)


def auction_row(r):
    """One auction's demand measures, or None when it has no results yet (announced only)."""
    pd_acc, comp, total = _fd(r.get("primary_dealer_accepted")), _fd(r.get("comp_accepted")), _fd(r.get("total_accepted"))
    high, med, btc = _fd(r.get("high_yield")), _fd(r.get("avg_med_yield")), _fd(r.get("bid_to_cover_ratio"))
    if total is None and btc is None and high is None:
        return None
    return {"date": str(r.get("auction_date"))[:10], "term": r.get("security_term"),
            "original_term": r.get("original_security_term"), "reopening": r.get("reopening"),
            "dealer_takedown_pct": round(pd_acc / comp * 100, 2) if pd_acc is not None and comp else None,
            "bid_to_cover": _r(btc), "tail_proxy_bp": spread_bp(high, med)}


def _auctions(term, start):
    def load():
        q = {"fields": AUCTION_FIELDS, "filter": f"original_security_term:eq:{term},auction_date:gte:{start}",
             "sort": "auction_date", "page[size]": "1000"}
        j = _get_json(FISCAL_URL + "?" + urllib.parse.urlencode(q, safe=":,[]"))
        return (j or {}).get("data") or []
    return C.cached(("plumbing", "auctions", term, start), 3 * 3600, load)


def auction_stress(term="10-Year", range="5Y", today=None, **_):
    today = _today(today)
    if term not in TERMS:
        raise C.CompositeError("Pick one of: " + ", ".join(TERMS), kind="input")
    rng = _range(range, "5Y")
    raw = _auctions(term, _start(rng, today))
    nominal = [r for r in raw if r.get("security_type") in ("Note", "Bond") and r.get("inflation_index_security") != "Yes"
               and r.get("floating_rate") != "Yes"]
    rows = sorted((a for a in map(auction_row, nominal) if a), key=lambda a: a["date"])
    if not rows:
        raise C.CompositeError(f"Fiscal Data has no {term} nominal auction results in this range.", kind="not_covered")
    x = [a["date"] for a in rows]
    take = [a["dealer_takedown_pct"] for a in rows]
    btc = [a["bid_to_cover"] for a in rows]
    tail = [a["tail_proxy_bp"] for a in rows]
    as_of = _newest_dated(x, take, btc, tail)
    if as_of is None:
        raise C.CompositeError(f"Fiscal Data has no {term} auction measures in this range.", kind="not_covered")
    notes = [TAIL_NOTE]
    if (today - dt.date.fromisoformat(as_of)).days > AUCTION_STALE_DAYS:
        notes.insert(0, f"No {term} auction result after {as_of}: Fiscal Data lists later auctions without results yet (upstream lag).")
    traces = [_line("Primary-dealer takedown" + _last(take, "{:.1f}%"), x, take, 0, "%{y:.1f}% of competitive accepted", kind="bar"),
              _line("Bid-to-cover" + _last(btc, "{:.2f}x"), x, btc, 1, "%{y:.2f}x", yaxis="y2"),
              _line("High–Median Spread (Tail Proxy)" + _last(tail, "{:+.1f} bp"), x, tail, 2, "%{y:+.1f} bp", yaxis="y3", kind="bar")]
    for trace in traces:
        trace["customdata"] = [[a["original_term"] or term, a["term"] or "—", a["reopening"] or "—"] for a in rows]
        trace["hovertemplate"] = "Original %{customdata[0]} · Term %{customdata[1]} · Reopening %{customdata[2]}<br>" + trace["hovertemplate"]
    for t in traces[1:2]:
        t.update(mode="lines+markers", marker={"color": C.PALETTE[1], "size": 3.5})
    lay = C._layout(True)
    ax = {"gridcolor": C.INK["grid"], "zerolinecolor": C.INK["axis"], "automargin": True}
    lay["yaxis"].update(domain=[0.70, 1], ticksuffix="%", title={"text": "dealers", "font": {"size": 10, "color": C.PALETTE[0]}})
    lay["yaxis2"] = dict(ax, domain=[0.37, 0.63], ticksuffix="x", title={"text": "bid-to-cover", "font": {"size": 10, "color": C.PALETTE[1]}})
    lay["yaxis3"] = dict(ax, domain=[0, 0.28], ticksuffix=" bp", zeroline=True, zerolinecolor=C.INK["muted"], title={"text": "High–Median (bp)", "font": {"size": 10, "color": C.PALETTE[2]}})
    lay["annotations"] = [C._note(f"{term} nominal auctions incl. reopenings · to {as_of}")]
    return {"data": traces, "layout": lay, "sources": [SRC_FISCAL], "as_of": as_of, "notes": notes,
            "units": {"dealer_takedown": "%", "bid_to_cover": "x", "tail_proxy": "bp"},
            "convention": "takedown = primary_dealer_accepted / comp_accepted (competitive, excl. SOMA and non-competitive); tail proxy = high_yield - avg_med_yield, bp; TIPS and FRNs excluded",
            "controls": {"freq": "auction", "ranges": list(RANGES), "range": rng}}


# ---------------------------------------------------------------- 3b. CFTC TFF leveraged funds in Treasury futures
UST_CONTRACTS = (("042601", "2-year"), ("044601", "5-year"), ("043602", "10-year"), ("043607", "Ultra 10Y"),
                 ("020601", "30Y bond"), ("020604", "Ultra bond"))


def _tff(start):
    def load():
        codes = ",".join(f"'{c}'" for c, _ in UST_CONTRACTS)
        q = {"$select": "report_date_as_yyyy_mm_dd,cftc_contract_market_code,open_interest_all,lev_money_positions_long,lev_money_positions_short",
             "$where": f"cftc_contract_market_code in({codes}) AND report_date_as_yyyy_mm_dd >= '{start}'",
             "$order": "report_date_as_yyyy_mm_dd", "$limit": "20000"}
        j = _get_json(TFF_URL + "?" + urllib.parse.urlencode(q))
        if not isinstance(j, list):
            raise C.CompositeError("The CFTC sent no Traders in Financial Futures rows.", kind="upstream")
        return j
    return C.cached(("plumbing", "tff", start), 6 * 3600, load)


def ust_leveraged_funds(range="3Y", today=None, **_):
    today = _today(today)
    rng = _range(range, "3Y")
    rows = _tff(_start(rng, today))
    by = {c: {} for c, _ in UST_CONTRACTS}
    for r in rows:
        code = str(r.get("cftc_contract_market_code") or "")
        lo, sh = C.num(r.get("lev_money_positions_long")), C.num(r.get("lev_money_positions_short"))
        if code in by:
            by[code][str(r.get("report_date_as_yyyy_mm_dd"))[:10]] = (lo - sh) / 1000 if lo is not None and sh is not None else None
    traces, newest = [], []
    for i, (code, label) in enumerate(UST_CONTRACTS):
        pts = sorted(by[code].items())
        if not pts:
            continue
        y = [None if v is None else round(v, 3) for _, v in pts]
        dated = [d for d, v in pts if v is not None]
        if dated:
            newest.append(dated[-1])
        traces.append(_line(label + _last(y, "{:+,.0f}k"), [d for d, _ in pts], y, i, "%{y:+,.0f}k contracts"))
    if not traces or not newest:
        raise C.CompositeError("The CFTC sent no Treasury futures rows in this range.", kind="upstream")
    as_of = max(newest)
    lay = C._layout(True)
    lay["yaxis"].update(ticksuffix="k", zeroline=True, zerolinecolor=C.INK["muted"], zerolinewidth=1,
                        title={"text": "net contracts (thousands), short < 0", "font": {"size": 10}})
    lay["annotations"] = [C._note(f"CFTC TFF, futures only · latest report date {as_of}")]
    return {"data": traces, "layout": lay, "sources": [SRC_TFF], "as_of": as_of,
            "notes": ["Contracts, not risk: one Ultra bond contract carries several times the duration of a 2-year note."],
            "units": {"net_position": "contracts_k"},
            "convention": "leveraged funds long minus short, thousands of contracts, futures only, CFTC TFF",
            "controls": {"freq": "semiweekly", "ranges": list(RANGES), "range": rng}}


# ---------------------------------------------------------------- sources without fetching (composite.static_sources)
STATIC = {"sofr_spreads": [SRC_NYFED, SRC_IORB], "ofr_repo": [SRC_OFR], "ndfi_loans": [SRC_H8], "auction_stress": [SRC_FISCAL],
          "ust_leveraged_funds": [SRC_TFF]}


def static_sources(name, params=None):
    return list(STATIC.get(name, []))
