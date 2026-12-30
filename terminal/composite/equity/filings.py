"""SEC XBRL company-facts comparison across peer groups."""

from __future__ import annotations

import datetime as dt
import math
from typing import NamedTuple

import composite as C

COMPARE_GROUPS = {
    "hyperscalers": ("AI hyperscalers", "MSFT,GOOGL,AMZN,META,ORCL"),
    "semis": ("Semiconductors", "NVDA,AVGO,AMD,MU,INTC,QCOM,TXN"),
    "megacaps": ("Mega-cap tech", "AAPL,MSFT,NVDA,GOOGL,AMZN,META,TSLA"),
    "datacenter": ("Data-center infrastructure", "EQIX,DLR,VRT,ANET,ETN,CEG,VST"),
    "utilities": ("Power producers and utilities", "NEE,SO,DUK,D,AEP,CEG,VST"),
    "alt_managers": ("Alternative asset managers", "BX,KKR,APO,ARES,OWL,CG"),
    "bdcs": ("Business development companies", "ARCC,OBDC,BXSL,FSK,MAIN,GBDC"),
    "banks": ("Large banks", "JPM,BAC,C,WFC,GS,MS"),
    "energy": ("Oil majors", "XOM,CVX,COP,OXY,EOG"),
}

GROUP_OPTIONS = [{"label": v[0], "value": k} for k, v in COMPARE_GROUPS.items()]

# key -> (label, [XBRL tags, first that has data wins], balance-sheet item?)
FACTS = {
    "capex": ("Capital expenditure", ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets", "PaymentsForCapitalImprovements"], False),
    "revenue": ("Revenue", ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet"], False),
    "operating_income": ("Operating income", ["OperatingIncomeLoss"], False),
    "net_income": ("Net income", ["NetIncomeLoss"], False),
    "operating_cash_flow": ("Operating cash flow", ["NetCashProvidedByUsedInOperatingActivities"], False),
    "rnd": ("Research & development", ["ResearchAndDevelopmentExpense"], False),
    "sbc": ("Stock-based compensation", ["ShareBasedCompensation"], False),
    "buybacks": ("Share buybacks", ["PaymentsForRepurchaseOfCommonStock"], False),
    "dividends": ("Dividends paid", ["PaymentsOfDividends"], False),
    "interest_expense": ("Interest expense", ["InterestAndDebtExpense", "InterestExpenseDebt", "InterestPaidNet", "InterestPaid"], False),
    "debt": ("Long-term debt", ["LongTermDebt", "LongTermDebtNoncurrent", "DebtLongtermAndShorttermCombinedAmount"], True),
    "cash": ("Cash and equivalents", ["CashAndCashEquivalentsAtCarryingValue"], True),
    "ppe": ("Property, plant & equipment (net)", ["PropertyPlantAndEquipmentNet"], True),
}

FACT_FALLBACKS = {"net_income": ["ProfitLoss"]}

VALID_FORMS = ("10-Q", "10-QT", "10-K", "10-KT", "20-F", "40-F", "DEF 14A")
ANNUAL_FORMS = ("10-K", "10-KT", "20-F", "40-F", "DEF 14A")

FACT_OPTIONS = [{"label": v[0], "value": k} for k, v in FACTS.items()]


def _latest_sym_end(spans):
    return max((pts[-1][0] for k in ("quarter", "annual", "instant") for pts in [spans.get(k)] if pts), default="")


class _Fact(NamedTuple):
    start: str
    value: float
    tag: str
    basis: str | None
    filed: str
    derived: bool

    def original(self, end):
        # The next year's comparative is not an original filing. Allow six
        # months for delayed filings and foreign filers with longer deadlines.
        return self.filed and 0 <= (dt.date.fromisoformat(self.filed) - dt.date.fromisoformat(end)).days <= 183


def _reissued_quarters(year, first, quarters, fourth):
    """Reconcile a change of basis in the first 10-K itself."""
    revised = {}
    for end, old in first.items():
        # A quarter disclosed in the 10-K already has the annual basis.
        candidates = [p for p in quarters[end] if p.tag == old.tag and p.start == old.start and p.basis == old.basis
                      and not p.derived and p.filed and old.filed != year.filed
                      and 0 < (dt.date.fromisoformat(p.filed) - dt.date.fromisoformat(year.filed)).days < 365]
        revised[end] = min(candidates, key=lambda p: p.filed, default=old)
    if revised == first:
        return first, fourth
    # A partial revision is usable only when it reconciles to reported Q4
    # or the independently filed nine months (allow for rounding).
    implied = year.value - sum(p.value for p in revised.values())
    if fourth and math.isclose(implied, fourth.value, rel_tol=.001):
        return revised, fourth
    if fourth and not fourth.derived:
        return first, fourth
    if all(revised[e].value != first[e].value for e in first):
        return revised, None
    return None, None


def _quarter_history(annual, quarters):
    """Use the first annual filing as the anchor for each fiscal year.

    SEC fy describes the filing, not the period. A later 10-K may repeat a
    total under a new tag, restate it, or even supply a derived Q4 combining
    a restated FY with old nine-month figures. Keep filing dates throughout.
    """
    history, gaps = {}, set()
    for end, versions in quarters.items():
        for p in versions:
            if p.derived and not p.original(end):
                gaps.add(end)
                continue
            if end not in history or p.tag == history[end].tag and p.filed < history[end].filed:
                history[end] = p

    # A first 10-K can itself change the basis, e.g. a Q4 disposal. Identify
    # filings that also revise earlier years under the same accounting tag.
    recasts = {(p.tag, p.filed) for versions in annual.values() for p in versions for old in versions
               if p.tag == old.tag and old.filed < p.filed and not math.isclose(p.value, old.value, rel_tol=.001)}
    for end, versions in annual.items():
        anchor = min((p for p in versions if p.original(end)), key=lambda p: p.filed, default=None)
        if not anchor:
            gaps.add(end)
            continue
        for year in versions:
            if (year.start, year.value, year.basis) != (anchor.start, anchor.value, anchor.basis):
                continue
            by_end = {}
            for qe, points in quarters.items():
                if not year.start or not year.start <= qe < end or qe not in history:
                    continue
                options = [p for p in points if p.tag == year.tag and p.basis == year.basis and p.start >= year.start
                           and (not p.derived or p.original(qe))]
                if not options or history[qe].tag != year.tag and all(p.value != history[qe].value for p in options):
                    continue
                # A quarter explicitly reissued in this 10-K supersedes its 10-Q.
                first = min(options, key=lambda p: p.filed)
                by_end[qe] = next((p for p in options if p.filed == anchor.filed and not p.derived), first)
            if len(by_end) != 3:
                continue
            date = dt.date.fromisoformat
            ends = sorted(by_end)
            starts = [date(by_end[e].start) for e in ends] + [date(ends[-1]) + dt.timedelta(days=1)]
            if (starts[0] != date(year.start) or any((a - date(b)).days != 1 for a, b in zip(starts[1:], ends))
                    or any(not 60 <= (date(b) - a).days <= 120 for a, b in zip(starts, ends + [end]))):
                continue
            fourth = history.get(end)
            if (year.tag, anchor.filed) in recasts:
                by_end, fourth = _reissued_quarters(anchor, by_end, quarters, fourth)
                if not by_end:
                    history.pop(end, None)
                    gaps.add(end)
                    break
            history.update(by_end)
            if not fourth:
                value = year.value - sum(p.value for p in by_end.values())
                history[end] = year._replace(start=starts[-1].isoformat(), value=value, derived=True)
            break
    return history, sorted(gaps - history.keys())


def _fetch_sec_fact_series(symbols, tags, instant, optional=False):
    # every tag is asked for every company and merged by period: companies change tags over time (AAPL revenue is
    # SalesRevenueNet to FY2018, then RevenueFromContractWithCustomerExcludingAssessedTax; AMZN capex moved to
    # PaymentsToAcquireProductiveAssets in 2017), so "the first tag with data" cut their history short. A period
    # reported under several tags keeps the value of the tag listed first.
    merged = {}
    excluded = {}
    for tag in tags:
        try:
            rows = C.api(C.V5, "equity/compare/company_facts", provider="sec", symbol=",".join(symbols), fact=tag,
                         **({"instantaneous": "true"} if instant else {"point_in_time": "true"}))
        except C.CompositeError as e:
            if not optional:
                C.partial_from(e, f"SEC {tag}")
            continue
        for r in rows or []:
            if r.get("value") is None or not r.get("period_ending") or r.get("symbol") not in symbols:
                continue
            base_form = str(r.get("form") or "").split("/")[0]
            if base_form and base_form not in VALID_FORMS:
                continue
            span = "instant" if instant else r.get("span")
            if span not in ("quarter", "annual", "instant"):
                continue
            if not instant and span == "annual" and base_form and base_form not in ANNUAL_FORMS:
                continue
            unit = r.get("unit")
            if unit != "USD":
                excluded.setdefault(r["symbol"], set()).add(f"{base_form or 'filing'} in {unit or 'unknown units'}")
                continue
            val = C.num(r.get("value"))
            if val is None:
                continue
            d = merged.setdefault(r["symbol"], {"quarter": {}, "annual": {}, "instant": {}})[span]
            end = str(r["period_ending"])[:10]
            filed = str(r.get("reported_date") or "")[:10]
            point = _Fact(str(r.get("period_beginning") or "")[:10], float(val), tag, r.get("basis"), filed, bool(r.get("derived")))
            d.setdefault(end, []).append(point)
    out = {}
    for sym, spans in merged.items():
        history, gaps = _quarter_history(spans["annual"], spans["quarter"])
        out[sym] = {"quarter": sorted([end, p.value] for end, p in history.items())}
        for span in ("annual", "instant"):
            # The annual view keeps the latest revision of the preferred tag.
            out[sym][span] = sorted([end, max((p for p in points if p.tag == points[0].tag), key=lambda p: p.filed).value]
                                    for end, points in spans[span].items())
        if gaps:
            out[sym]["_basis_gaps"] = gaps
        revised = [end for end, points in spans["annual"].items()
                   if any(p.tag == points[0].tag and p.value != points[0].value for p in points)]
        if revised:
            out[sym]["_last_revision"] = max(revised)
    for sym, units in excluded.items():
        out.setdefault(sym, {})["_unit_note"] = f"{sym} also reports SEC {', '.join(sorted(units))}, excluded from USD figures"
    return out


def _facts(symbols, fact):
    """{symbol: {"quarter": [[end, value]], "annual": [...], "instant": [...]}} for one line item, kept 12 hours on disk."""
    label, tags, instant = FACTS[fact]

    def run():
        out = _fetch_sec_fact_series(symbols, tags, instant)
        if fact in FACT_FALLBACKS:
            if len(symbols) > 1:
                peer_max = max((_latest_sym_end(d) for d in out.values()), default="")
                need_fb = [s for s in symbols if s not in out or not _latest_sym_end(out[s]) or
                           (peer_max and (dt.date.fromisoformat(peer_max) - dt.date.fromisoformat(_latest_sym_end(out[s]))).days > 240)]
            else:
                today_iso = dt.date.today().isoformat()
                need_fb = [s for s in symbols if s not in out or not _latest_sym_end(out[s]) or
                           (dt.date.fromisoformat(today_iso) - dt.date.fromisoformat(_latest_sym_end(out[s]))).days > 420]
            if need_fb:
                fb = _fetch_sec_fact_series(need_fb, FACT_FALLBACKS[fact], instant, optional=all(s in out for s in need_fb))
                for s in need_fb:
                    if fb.get(s) and _latest_sym_end(fb[s]) > _latest_sym_end(out.get(s) or {}):
                        entry = dict(fb[s])
                        entry["_pl"] = True
                        out[s] = entry
        if not out:
            raise C.CompositeError(f"SEC filings have no '{label}' figures for: {', '.join(symbols)}")
        return out
    return C.cached_disk(C.disk_name("facts13_usd_" + fact + "_", "_".join(sorted(symbols))), 12 * 3600, run)


# HANDOFF P3-5: peer ratios. Derived figures combine two reported ones matched on the period end; a ratio is None when
# its denominator is missing or <= 0, never a number built from a guess.
DERIVED = {
    "fcf": ("Free cash flow (operating cash flow - capex)", "operating_cash_flow", "capex", "minus"),
    "capex_revenue": ("Capex / revenue", "capex", "revenue", "ratio"),
    "sbc_ocf": ("Stock-based compensation / operating cash flow", "sbc", "operating_cash_flow", "ratio"),
}

MEASURES = {"level": "Level", "pct_revenue": "% of revenue", "yoy": "Year over year %"}

FACT_OPTIONS.extend({"label": v[0], "value": k} for k, v in DERIVED.items())

MEASURE_OPTIONS = [{"label": v, "value": k} for k, v in MEASURES.items()]


def _period_pts(d, period):
    """[[end, value]] of one company for a period; TTM = four reported quarters spanning under 300 days, summed."""
    pts = (d or {}).get("quarter" if period == "ttm" else period, [])
    if period != "ttm":
        return list(pts)
    roll = []
    for i in range(3, len(pts)):
        window = pts[i - 3:i + 1]
        if (dt.date.fromisoformat(window[-1][0]) - dt.date.fromisoformat(window[0][0])).days < 300:
            roll.append([window[-1][0], sum(q[1] for q in window)])
    return roll


def ratio_pct(a, b):
    """a / b in percent; None when either is missing or the denominator is <= 0."""
    return None if a is None or b is None or b <= 0 else a / b * 100


def combine(pa, pb, how):
    """Two series matched on the period end: a - b ('minus') or a / b in percent ('ratio'); None where b is missing."""
    bm = dict((e, v) for e, v in pb)
    out = []
    for e, v in pa:
        if how == "minus":
            out.append([e, None if v is None or bm.get(e) is None else v - bm[e]])
        else:
            out.append([e, C.ratio_pct(v, bm.get(e))])
    return out


def yoy_pct(pts):
    """Change against the same period a year earlier (365 +/- 20 days), percent; None when that value is missing or <= 0."""
    out = []
    for e, v in pts:
        d = dt.date.fromisoformat(e)
        prev = next((pv for pe, pv in pts if abs((d - dt.date.fromisoformat(pe)).days - 365) <= 20), None)
        r = C.ratio_pct(v, prev)
        out.append([e, None if r is None else r - 100])
    return out


def compare(group="hyperscalers", symbols=None, fact="capex", period="quarter", since="2019", measure="level", **_):
    """One reported line item (capex, revenue, debt...) or a ratio of two across companies over time, from SEC filings."""
    syms = [s.upper() for s in C._split(symbols)][:8] or C._split(COMPARE_GROUPS.get(group, COMPARE_GROUPS["hyperscalers"])[1])
    C.us_only(syms, "SEC filings")
    measure = measure if measure in MEASURES else "level"
    if fact in DERIVED:
        label, fa, fb, how = DERIVED[fact]
        needed, instant = [fa, fb], False
        if how == "ratio" and measure != "level":
            raise C.CompositeError(f"'{label}' is already a ratio: shown as a level only.")
    elif fact in FACTS:
        label, _, instant = FACTS[fact]
        needed = [fact]
    else:
        raise C.CompositeError(f"Unknown item '{fact}'.")
    if instant and measure != "level":
        raise C.CompositeError(f"'{label}' is a balance-sheet amount: shown as a level only.")
    if measure == "pct_revenue":
        if fact == "revenue":
            raise C.CompositeError("Revenue as a % of revenue is 100%: pick another figure.")
        needed.append("revenue")
    datas = {f: C._facts(syms, f) for f in dict.fromkeys(needed)}
    since = str(since or "2019")[:4]
    period = "instant" if instant else (period if period in ("quarter", "annual", "ttm") else "quarter")
    pct = measure != "level" or (fact in DERIVED and DERIVED[fact][3] == "ratio")
    traces, table, missing, holes = [], {}, [], []
    for n, s in enumerate(syms):
        def series(f):
            return C._period_pts(datas[f].get(s), period)
        pts = C.combine(series(fa), series(fb), how) if fact in DERIVED else series(fact)
        if measure == "pct_revenue":
            pts = C.combine(pts, series("revenue"), "ratio")
        elif measure == "yoy":
            pts = C.yoy_pct(pts)
        pts = [[e, v if (v is None or pct) else v / 1e9] for e, v in pts if e >= f"{since}-01-01"]
        shown = [v for _, v in pts if v is not None]
        if not shown:
            missing.append(s)
            continue
        for e, v in pts:
            table.setdefault(e, {"period_ending": e})[s] = None if v is None else round(v, 2 if pct else 3)
        if pts[-1][1] is None:
            name = f"{s}  n/m (last {shown[-1]:,.1f}%)" if pct else f"{s}  n/m (last ${shown[-1]:,.1f}bn)"
        else:
            name = f"{s}  {shown[-1]:,.1f}%" if pct else f"{s}  ${shown[-1]:,.1f}bn"
        if period in ("quarter", "ttm"):         # a missing quarter is a break in the line, never a slope across it
            gapped = pts[:1]
            for q in pts[1:]:
                if (dt.date.fromisoformat(q[0]) - dt.date.fromisoformat(gapped[-1][0])).days > 120:
                    gapped.append([(dt.date.fromisoformat(gapped[-1][0]) + dt.timedelta(days=1)).isoformat(), None])
                gapped.append(q)
            if len(gapped) > len(pts):
                holes.append(s)
            pts = gapped
        traces.append({"type": "scatter", "mode": "lines+markers", "name": name, "x": [q[0] for q in pts], "y": [None if q[1] is None else round(q[1], 3) for q in pts],
                       "line": {"width": 2, "color": C.PALETTE[n % len(C.PALETTE)]}, "marker": {"size": 5, "color": C.PALETTE[n % len(C.PALETTE)]}, "connectgaps": False,
                       "hovertemplate": ("%{y:,.1f}%" if pct else "$%{y:,.2f}bn") + "<extra>" + s + "</extra>"})
    unit_notes = sorted({d["_unit_note"] for data in datas.values() for d in data.values() if d.get("_unit_note")})
    if period in ("quarter", "ttm"):
        if any(d.get("_last_revision", "")[:4] >= since for data in datas.values() for d in data.values()):
            unit_notes.append("Quarters use the first annual filing. Later annual revisions can differ.")
        for sym in syms:
            gaps = sorted({end for data in datas.values() for end in data.get(sym, {}).get("_basis_gaps", []) if end[:4] >= since})
            if gaps:
                unit_notes.append(f"{sym}: original filing basis unavailable for {', '.join(gaps)}")
    if not traces and unit_notes:
        raise C.CompositeError("; ".join(unit_notes))
    if not traces:
        raise C.CompositeError(f"No '{label}' figures since {since} for: {', '.join(syms)}")
    lay = C._layout(len(traces) > 1, hovermode="closest")
    lay["yaxis"].update({"ticksuffix": "%"} if pct else {"tickprefix": "$", "ticksuffix": "bn"})
    what = {"pct_revenue": f"{label} as % of revenue", "yoy": f"{label}, change on a year earlier (%)"}.get(measure)
    pl_syms = [s for s in syms if any((datas[f].get(s) or {}).get("_pl") for f in needed)]
    notes = ([what] if what else []) + (["Net income incl. noncontrolling interests (ProfitLoss): " + ", ".join(pl_syms)] if pl_syms else []) + \
        (["No figures under the tags this source covers: " + ", ".join(missing)] if missing else []) + \
        (["Missing quarters in the SEC data (line not drawn across them): " + ", ".join(holes)] if holes else []) + \
        (["Blank where the denominator is missing or not above zero"] if pct else [])
    notes.extend(unit_notes)
    if notes:
        lay["annotations"] = [C._note("<br>".join(notes))]
    return {"data": traces, "layout": lay, "results": [table[e] for e in sorted(table, reverse=True)]}
