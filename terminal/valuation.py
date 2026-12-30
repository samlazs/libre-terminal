"""Valuation bands and return decomposition for one company (Stage 3 8d).

/x/valuation_bands: P/E (TTM), EV/EBITDA (TTM) or P/B, daily over 5 years, with the median and the 10th-90th percentile
band of that window and today's percentile.
- The days the statements of the ratio grid reach (about five years) are read by that grid's own reader (composite/equity/ratio_valuation.py Reader), so a day has one
  multiple in both, and a gap has the grid's reason. Days before them come from single lines of the filings, as below, and only where the two agree within 5% over the days
  both have; so does the whole chart of a company without those statements.
- U.S. filers: SEC XBRL company facts (backend `equity/compare/company_facts`). No lookahead: each figure counts from the
  earlier of its filing date and the SEC deadline for its form (10-Q: 45 days after the quarter, 10-K: 90 days after the
  year, 20-F/40-F: 120 days), so a figure is never used before it could be known. TTM = the last four reported quarters
  (fiscal Q4 = annual figure minus the three quarters). Share counts: diluted weighted average of the quarter, restated
  for each stock split dated after the filing that reported it (Yahoo split list), so they match Yahoo's split-adjusted closes.
- Others (and U.S. names SEC cannot match): Yahoo annual statements (about four years); Yahoo gives no filing date, so each
  fiscal year counts from 90 days after its end. Figures in the financial currency are converted at today's rate when the
  listing trades in another currency (said in the note).
- Market cap = close x shares; EV = market cap + debt - cash; EBITDA = operating income + depreciation & amortization. Debt, cash and EBITDA
  of a U.S. filer are read out of each filing as in the ratio grid (composite/equity/filed_lines.py).
  Earnings, EBITDA or book value <= 0: no multiple (a gap), never a negative one. Banks: P/E and P/B only.
- Current peer median: the same multiple today of the peers Comparable companies picks (Yahoo Finance trailing figures), one level
  across the chart. It says where peers trade now, never where they traded in the past. Three peers with a figure at least. The
  company's own multiple on that same basis stands beside it, as the chart's line can be on another one (yearly statements).
/x/roic_dupont: per fiscal year, ROE = net margin x asset turnover x equity multiplier and ROIC = NOPAT /
  (debt + equity - cash), over the average of the balances at the start and the end of the year, NOPAT = operating income x (1 - tax rate), tax rate = tax expense / pre-tax income
  clipped to [0, 35%] (0 when pre-tax income <= 0). Same statements and same figures as the ratio engine (composite/equity/ratios.py); the net margin keeps the profit of a business sold. A line the
  source leaves out leaves its cell blank: debt is never taken as 0. Banks and mortgage REITs: DuPont only.
"""

import bisect
import datetime as dt
import logging

import composite as C

MEASURES = {"pe": "P/E (TTM)", "ev_ebitda": "EV / EBITDA (TTM)", "ev_sales": "EV / Sales (TTM)", "ps": "P / S (TTM)", "pb": "P / B"}
OPTIONS = [{"label": v.replace(" (TTM)", ""), "value": k} for k, v in MEASURES.items()]
WINDOW_OPTIONS = [{"label": f"{y}Y", "value": str(y)} for y in (3, 5, 10)]
YEARS = 5
YAHOO_LAG = 90
DEADLINE = {"10-Q": 45, "10-QT": 45, "10-K": 90, "10-KT": 90, "20-F": 120, "40-F": 120, "DEF 14A": 90}
VALID_FORMS = ("10-Q", "10-QT", "10-K", "10-KT", "20-F", "40-F", "DEF 14A")
ANNUAL_FORMS = ("10-K", "10-KT", "20-F", "40-F", "DEF 14A")
MAX_MULT = {"pe": 250.0, "ev_ebitda": 150.0, "ev_sales": 100.0, "ps": 100.0, "pb": 100.0}
MAX_AGE = 520
TRANSIENT_ERRS = ("timed out", "did not answer in time", "not reachable", "connection refused", "http 429", "http 502", "http 503", "http 504", "rate limit")

TAGS = {
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet", "RevenuesNetOfInterestExpense"],
    "net_income": ["NetIncomeLoss"],
    "operating_income": ["OperatingIncomeLoss"],
    "da": ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization", "DepreciationAmortizationAndAccretionNet"],
    "shares": ["WeightedAverageNumberOfDilutedSharesOutstanding", "WeightedAverageNumberOfSharesOutstandingBasic"],
}
NET_INCOME_FALLBACK = ["ProfitLoss"]
DA_DEP_TAGS = ["Depreciation"]
DA_AMORT_TAGS = ["AmortizationOfIntangibleAssets"]
INSTANT_SHARES_TAGS = ["CommonStockSharesOutstanding"]
INSTANT = {
    "equity": ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "debt": ["DebtLongtermAndShorttermCombinedAmount", "LongTermDebt", "LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"],
}
SEC_SRC = C.src("SEC", "XBRL company facts (quarterly and annual figures with their filing dates)", "https://www.sec.gov/edgar/search/")
YAHOO_SRC = C.src("Yahoo Finance", "daily closes (split-adjusted), stock splits, profile", "https://finance.yahoo.com/")
YAHOO_FIN_SRC = C.src("Yahoo Finance", "annual statements (no filing date: each year counted from 90 days after its end)", "https://finance.yahoo.com/")


def _d(iso):
    return dt.date.fromisoformat(str(iso)[:10])


def available(end, filed, form, span):
    """The date a figure could first be known: its filing date, or the form's deadline if that is earlier (a figure carried
    by a later filing as a comparative keeps the date it was first due)."""
    days = DEADLINE.get(str(form or "").split("/")[0], 90 if span == "annual" else 45)
    due = _d(end) + dt.timedelta(days=days)
    return min(due, _d(filed)) if filed else due


def quarters(rows):
    """SEC rows (one tag) -> [(end, value, available)] per fiscal quarter, Q4 derived from the annual figure."""
    q = {r["end"]: (r.get("begin") or "", r["value"], available(r["end"], r.get("filed"), r.get("form"), "quarter")) for r in rows if r["span"] == "quarter"}
    for r in rows:
        if r["span"] != "annual" or r["end"] in q or not r.get("begin"):
            continue
        inside = sorted((e, v) for e, (b, v, _) in q.items() if b >= r["begin"] and e <= r["end"])
        if len(inside) == 3 and (_d(r["end"]) - _d(inside[-1][0])).days > 60:
            q[r["end"]] = (inside[-1][0], r["value"] - sum(v for _, v in inside), available(r["end"], r.get("filed"), r.get("form"), "annual"))
    return sorted((e, v, a) for e, (_, v, a) in q.items())


def ttm(qs):
    """[(end, value, available)] quarters -> trailing-twelve-month sums of four contiguous quarters (60-120 d gaps, span < 300 d)."""
    out = []
    for i in range(3, len(qs)):
        w = qs[i - 3:i + 1]
        if all(60 <= (_d(w[j][0]) - _d(w[j - 1][0])).days <= 120 for j in range(1, 4)) and (_d(w[-1][0]) - _d(w[0][0])).days < 300:
            out.append((w[-1][0], sum(x[1] for x in w), max(x[2] for x in w)))
    return out


def _versioned_avail(rows, span_kind):
    """Assign point-in-time availability dates per period end from each filing's reported date (deadline only if missing)."""
    by_end = {}
    for r in rows:
        by_end.setdefault(r["end"], []).append(r)
    out = []
    for end, vers in by_end.items():
        vers = sorted(vers, key=lambda r: r.get("filed") or "")
        for r in vers:
            kind = span_kind(r) if callable(span_kind) else span_kind
            avail = _d(r["filed"]) if r.get("filed") else available(end, None, r.get("form"), kind)
            out.append((r, avail))
    return out


def _latest_end(pts):
    return max((p[0] for p in pts), default="")


def _distinct_ends(pts):
    return len({p[0] for p in pts})


def ttm_pit(rows):
    """Point-in-time TTM series [(end, value, available)] preserving original filings and applying restatements only from their filing date."""
    q_vers = _versioned_avail([r for r in rows if r.get("span") == "quarter"], "quarter")
    a_vers = _versioned_avail([r for r in rows if r.get("span") == "annual" and r.get("begin")], "annual")
    events = {}
    for r, avail in q_vers:
        events.setdefault(avail, []).append(("q", r["end"], r.get("begin") or "", float(r["value"])))
    for r, avail in a_vers:
        events.setdefault(avail, []).append(("a", r["end"], r.get("begin") or "", float(r["value"])))
    cur_q, cur_a, derived_q, out = {}, {}, {}, []
    for t in sorted(events):
        new_a = []
        for kind, end, begin, val in events[t]:
            if kind == "q":
                cur_q[end] = (begin, val)
                derived_q.pop(end, None)
            else:
                cur_a[end] = (begin, val)
                new_a.append(end)
        for a_end in new_a:
            if a_end in cur_q:
                continue
            a_begin, a_val = cur_a[a_end]
            if not a_begin:
                continue
            inside = sorted((e, v) for e, (b, v) in cur_q.items() if b >= a_begin and e <= a_end)
            if len(inside) == 3 and (_d(a_end) - _d(inside[-1][0])).days > 60:
                derived_q[a_end] = (inside[-1][0], a_val - sum(v for _, v in inside))
        eff_q = {**derived_q, **cur_q}
        w = sorted(eff_q)[-4:]
        if len(w) == 4 and all(60 <= (_d(w[j]) - _d(w[j - 1])).days <= 120 for j in range(1, 4)) and (_d(w[-1]) - _d(w[0])).days < 300:
            total = sum(eff_q[e][1] for e in w)
            if not out or out[-1][0] != w[-1] or out[-1][1] != total:
                out.append((w[-1], total, t))
    return out


def instants(rows):
    return sorted((r["end"], r["value"], available(r["end"], r.get("filed"), r.get("form"), "annual" if str(r.get("form", "")).startswith(ANNUAL_FORMS) else "quarter"))
                  for r in rows if r["span"] == "instant")


def instants_pit(rows):
    """Point-in-time instant balance-sheet series [(end, value, available)] with restatements effective on their filing date."""
    vers = _versioned_avail([r for r in rows if r.get("span") == "instant"],
                            lambda r: "annual" if str(r.get("form", "")).startswith(ANNUAL_FORMS) else "quarter")
    return sorted(((r["end"], float(r["value"]), avail) for r, avail in vers), key=lambda p: (p[2], p[0]))


class AsOf:
    """The latest-period figure known on a date: among the figures available by then, the one with the latest period end."""

    def __init__(self, pts):
        self.pts = sorted(pts, key=lambda p: (p[2], p[0]))
        self.keys = [p[2] for p in self.pts]
        self.best = []
        b = None
        for p in self.pts:
            b = p if b is None or p[0] >= b[0] else b
            self.best.append(b)

    def at(self, day, max_age=MAX_AGE):
        i = bisect.bisect_right(self.keys, day)
        if not i:
            return None
        p = self.best[i - 1]
        if max_age and p[2] != dt.date.min and (day - _d(p[0])).days > max_age:
            return None
        return p


def split_factor(splits, filed):
    """Product of the split ratios dated after `filed` (a share count reported then is on the pre-split basis)."""
    f = 1.0
    for d, ratio in splits:
        if d > str(filed)[:10] and ratio and ratio > 0:
            f *= ratio
    return f


def quantile(sorted_vals, q):
    """Linear interpolation between closest ranks (numpy's default)."""
    if not sorted_vals:
        return None
    pos = (len(sorted_vals) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def percentile_of(vals, x):
    """Share of the values at or below x, in percent."""
    return 100.0 * sum(1 for v in vals if v <= x) / len(vals) if vals else None


def ordinal(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


NM = "NM"                               # a multiple that means nothing: nothing earned, or no equity
OVER = {"pe": "net_income", "pb": "equity", "ps": "revenue"}


def multiple(measure, mcap, known):
    """One measure of one day from the market value and known(name), the figure public that day or None. None: a figure is
    missing; NM: the denominator is zero or negative. fcf_yield is in percent and keeps its sign."""
    def over(a, b):
        return None if a is None or b is None else NM if b <= 0 else a / b
    if measure in OVER:
        return over(mcap, known(OVER[measure]))
    if measure == "fcf_yield":
        fcf = known("fcf")
        return over(None if fcf is None else 100.0 * fcf, mcap)
    debt, cash = known("debt"), known("cash")
    ev = None if None in (mcap, debt, cash) else mcap + debt - cash
    if ev is not None and ev <= 0:
        return NM
    if measure == "ev_sales":
        return over(ev, known("revenue"))
    oi, da = known("operating_income"), known("da")
    return over(ev, known("ebitda") if oi is None or da is None else oi + da)


def multiples(closes, shares, figures, measure):
    """[(day, close)] + AsOf share counts + {name: AsOf} figures -> [(day, multiple or None)]."""
    out = []
    for day, px in closes:
        d = _d(day)
        sh = shares.at(d)
        val = None
        if sh and px:
            val = multiple(measure, px * sh[1], lambda k, on=d: p[1] if k in figures and (p := figures[k].at(on)) else None)
        out.append((day, None if val == NM else val))
    return out


# ---------------------------------------------------------------- data
def _parse_sec_tag_rows(rows, instant, point_in_time):
    tag_rows = {}
    for r in rows or []:
        base_form = str(r.get("form") or "").split("/")[0]
        if base_form and base_form not in VALID_FORMS:
            continue
        span = "instant" if instant else r.get("span")
        if not instant and span == "annual" and base_form and base_form not in ANNUAL_FORMS:
            continue
        if r.get("value") is None or not r.get("period_ending") or span not in ("quarter", "annual", "instant") or r.get("unit") not in ("USD", "shares"):
            continue
        key = (span, str(r["period_ending"])[:10])
        filed = str(r.get("reported_date") or "")[:10]
        rec = {
            "span": span, "end": key[1], "begin": str(r.get("period_beginning") or "")[:10],
            "value": float(r["value"]), "filed": filed, "form": str(r.get("form") or ""),
        }
        if point_in_time:
            tag_rows.setdefault(key, {})[filed] = rec
        else:
            tag_rows.setdefault(key, {}).setdefault("", rec)
    return tag_rows


def _sec_rows(sym, tags, instant=False, cache_key=None, point_in_time=False, strict=False):
    """[{span, end, begin, value, filed, form}] for one line item; 12 hours on disk. strict: a request that failed with nothing
    to show for it is raised, not kept as an empty answer."""
    def run():
        merged, seen_keys, by_tag, err = {}, set(), [], None
        single_tag = (tags == INSTANT["debt"])
        for tag in tags:
            try:
                api_kw = {"point_in_time": "true"} if point_in_time else {}
                rows = C.api(C.V5, "equity/compare/company_facts", provider="sec", symbol=sym, fact=tag,
                             instantaneous="true" if instant else None, **api_kw)
            except C.CompositeError as e:
                if getattr(e, "transient", False) or any(w in str(e).lower() for w in TRANSIENT_ERRS):
                    raise
                err = e
                continue
            unit = "shares" if tags in (TAGS["shares"], INSTANT_SHARES_TAGS) else "USD"
            tag_rows = _parse_sec_tag_rows([r for r in rows or [] if r.get("unit") == unit], instant, point_in_time)
            if single_tag:
                if tag_rows:
                    by_tag.append(tag_rows)
                continue
            for key, vers in tag_rows.items():
                if key not in seen_keys:
                    seen_keys.add(key)
                    merged[key] = list(vers.values())
        if single_tag and by_tag:
            max_end = max(k[1] for tr in by_tag for k in tr)
            chosen = next(tr for tr in by_tag if (_d(max_end) - _d(max(k[1] for k in tr))).days <= 60)
            merged = {key: list(vers.values()) for key, vers in chosen.items()}
            covered = {k[1] for k in chosen}
            cov_sorted = sorted(covered)

            def _in_era_gap(end):
                if end in covered:
                    return False
                prv = max((c for c in cov_sorted if c < end), default=None)
                nxt = min((c for c in cov_sorted if c > end), default=None)
                return prv is None or nxt is None or (_d(nxt) - _d(prv)).days > 400

            while True:
                # Backfill uncovered historical eras (including multi-year gaps behind stray old filings on the current tag)
                # without patching single missing quarters inside an already-covered era from a different debt convention.
                pre_tags = [{k: v for k, v in tr.items() if _in_era_gap(k[1])} for tr in by_tag]
                pre_tags = [pt for pt in pre_tags if pt]
                if not pre_tags:
                    break
                pre_max = max(k[1] for pt in pre_tags for k in pt)
                pre_chosen = next(pt for pt in pre_tags if (_d(pre_max) - _d(max(k[1] for k in pt))).days <= 60)
                for key, vers in pre_chosen.items():
                    merged[key] = list(vers.values())
                    covered.add(key[1])
                cov_sorted = sorted(covered)
        if not merged and err is not None and (strict or "CIK" in str(err)):
            raise err
        flat = [rec for vers in merged.values() for rec in vers]
        have = set() if point_in_time else {(r["span"], r["end"]) for r in flat}         # a period the new registrant gives again was public when the old one filed it
        flat += [r for r in filed_lines.older(sym, tags) if (r["span"] == "instant") == bool(instant) and (r["span"], r["end"]) not in have]
        return sorted(flat, key=lambda r: (r["end"], r["span"], r["filed"]))
    from composite.equity import filed_lines            # imported late: composite imports this module
    prefix = "secval11_pit_" if point_in_time else "secval8_"
    return C.cached_disk(C.disk_name(prefix, sym + "_" + (cache_key or tags[0])), 12 * 3600, run)


class SplitsUnavailable(C.CompositeError):
    """The split history did not answer and no saved copy exists: SEC per-share history cannot be split-adjusted, so a
    per-share figure (and every band built on it) is left blank with this note instead of being drawn on a wrong basis."""


def _splits(sym, ttl=7 * 86400):
    def run():
        try:
            rows = C.api(C.V5, "equity/fundamental/historical_splits", provider="yfinance", symbol=sym) or []
        except C.CompositeError as e:
            if C.kind_of(e) not in ("not_covered", "input") and "no split data" not in str(e).lower():     # Yahoo: a company that never split
                raise                                 # a failed fetch is never saved as "no splits" (the saved list is served)
            rows = []
        return [(str(r.get("date"))[:10], float(r["numerator"]) / float(r["denominator"])) for r in rows
                if r.get("numerator") and r.get("denominator")]
    return C.cached_disk(C.disk_name("splits_", sym), ttl, run)


def _fill_da(sym, da_ttm, oi_rows, point_in_time=True):
    """Fill missing or stale combined D&A periods with SEC Depreciation + AmortizationOfIntangibleAssets."""
    oi_latest = max((r["end"] for r in oi_rows or ()), default="")
    da_latest = _latest_end(da_ttm)
    if da_ttm and (not oi_latest or (_d(oi_latest) - _d(da_latest)).days <= 180):
        return da_ttm
    with C.cf.ThreadPoolExecutor(max_workers=2) as ex:
        dep_f = ex.submit(_sec_rows, sym, DA_DEP_TAGS, False, "da_dep", point_in_time)
        amo_f = ex.submit(_sec_rows, sym, DA_AMORT_TAGS, False, "da_amort", point_in_time)
        dep_ttm = ttm_pit(dep_f.result()) if point_in_time else ttm(quarters(dep_f.result()))
        amo_ttm = ttm_pit(amo_f.result()) if point_in_time else ttm(quarters(amo_f.result()))
    have_ends = {e for e, _, _ in da_ttm}
    events = {}
    for e, v, a in dep_ttm:
        if e not in have_ends:
            events.setdefault(a, []).append(("d", e, v))
    for e, v, a in amo_ttm:
        if e not in have_ends:
            events.setdefault(a, []).append(("a", e, v))
    dep_ends = {e for e, _, _ in dep_ttm}
    amo_ends = {e for e, _, _ in amo_ttm}
    cur_d, cur_a = {}, {}
    extra = []
    for t in sorted(events):
        touched = set()
        for kind, e, v in events[t]:
            (cur_d if kind == "d" else cur_a)[e] = v
            touched.add(e)
        for e in sorted(touched):
            if (e in dep_ends and e not in cur_d) or (e in amo_ends and e not in cur_a):
                continue
            extra.append((e, cur_d.get(e, 0.0) + cur_a.get(e, 0.0), t))
    return sorted(list(da_ttm) + extra, key=lambda p: (p[2], p[0]))


def _share_points(rows, splits):
    """Split-adjusted share count [(end, value, available)] preserving filing versions while preferring 10-Q/10-QT quarters."""
    by_end = {}
    for r in rows:
        if r["value"] <= 0:
            continue
        is_q = r["span"] == "quarter" and not r["form"].startswith(ANNUAL_FORMS)
        is_a = r["span"] == "annual"
        is_i = r["span"] == "instant"
        if not (is_q or is_a or is_i):
            continue
        by_end.setdefault(r["end"], []).append((0 if is_q else 1 if is_i else 2, r))
    chosen = []
    for vers in by_end.values():
        best_rank = min(rank for rank, _ in vers)
        chosen.extend(r for rank, r in vers if rank == best_rank)
    ver_pts = _versioned_avail(chosen, lambda r: "annual" if r["form"].startswith(ANNUAL_FORMS) else "quarter")
    return [(r["end"], r["value"] * split_factor(splits, r["filed"] or r["end"]), avail) for r, avail in ver_pts]


def sec_figures(sym, items=None):
    """{name: [(end, value, available)]}: TTM flows, instants, quarterly/instant share counts (split-restated). Raises when SEC has no CIK."""
    all_names = list(TAGS) + list(INSTANT)
    names = [k for k in all_names if items is None or k in items]
    with C.cf.ThreadPoolExecutor(max_workers=4) as ex:
        got = dict(zip(names, ex.map(lambda k: _sec_rows(sym, INSTANT.get(k) or TAGS[k], k in INSTANT, point_in_time=True), names)))
    if not any(got.values()):
        raise C.CompositeError(f"SEC has no XBRL figures for {sym}.")
    out = {}
    for k in ("revenue", "net_income", "operating_income"):
        if k in got:
            out[k] = ttm_pit(got[k])
    if "da" in got:
        out["da"] = _fill_da(sym, ttm_pit(got["da"]), got.get("operating_income"), point_in_time=True)
    for k in INSTANT:
        if k in got:
            out[k] = instants_pit(got[k])
    if "net_income" in got:
        ref_end = max([_latest_end(pts) for k, pts in out.items() if k != "net_income" and isinstance(pts, list) and pts]
                      + [r["end"] for k, rs in got.items() if k != "net_income" for r in rs], default="")
        ni_end = _latest_end(out["net_income"])
        if not out["net_income"] or (ref_end and (_d(ref_end) - _d(ni_end)).days > 180):
            pl_rows = _sec_rows(sym, NET_INCOME_FALLBACK, cache_key="net_income_pl", point_in_time=True)
            pl_ttm = ttm_pit(pl_rows)
            if pl_ttm and (not out["net_income"] or _latest_end(pl_ttm) > ni_end):
                out["net_income"] = pl_ttm
                got["net_income"] = pl_rows
                out["_pl"] = True
    if not any(v for k, v in out.items() if not k.startswith("_")):
        raise C.CompositeError(f"SEC has no usable USD financial lines for {sym}.", kind="not_covered")
    if "shares" in got:
        from composite.equity import filed_lines        # imported late: composite imports this module
        got["shares"] = filed_lines.whole_counts(sym, got["shares"])
        try:
            splits = _splits(sym)                     # a saved list is served (flagged stale) when the fetch fails
        except C.CompositeError as e:
            raise SplitsUnavailable(
                f"Bands not drawn: Yahoo Finance's split history for {sym} did not answer and no saved copy exists, so SEC "
                "share counts cannot be split-adjusted (a wrong per-share basis would shift the bands). Reload in a minute.",
                kind=C.kind_of(e) if C.kind_of(e) in ("rate_limited", "timeout", "unavailable") else "upstream",
                retry_after=e.retry_after) from None
        # the backend derives a fiscal Q4 "quarter" as annual minus three quarters, which is meaningless for an average share
        # count (AAPL Q4 2026: -30 million): quarters from 10-Q/10-QT filings only, and the annual average at the fiscal year end
        sh_pts = _share_points(got["shares"], splits)
        latest_other = max((_latest_end(pts) for k, pts in out.items() if isinstance(pts, list) and pts), default="")
        sh_latest = _latest_end(sh_pts)
        if not sh_pts or (latest_other and (_d(latest_other) - _d(sh_latest)).days > 180):
            have_ends = {p[0] for p in sh_pts}
            inst_rows = [r for r in _sec_rows(sym, INSTANT_SHARES_TAGS, instant=True, cache_key="shares_inst", point_in_time=True)
                         if r["end"] not in have_ends]
            sh_pts.extend(_share_points(inst_rows, splits))
        out["shares"] = sorted(sh_pts, key=lambda p: (p[2], p[0]))
    out["_annual"] = got
    return out


def _yahoo(sym, kind):
    try:
        return C.api(C.V5, f"equity/fundamental/{kind}", provider="yfinance", symbol=sym, period="annual", limit=5) or []
    except C.CompositeError as e:
        C.partial_from(e, f"Yahoo Finance {kind.replace('_', ' ')}")
        return []


def _num(r, *keys):
    for k in keys:
        v = r.get(k)
        if isinstance(v, (int, float)):
            return float(v)
    return None


def yahoo_figures(sym, rate=1.0, skip=()):
    """The same figures from Yahoo annual statements, each counted from 90 days after the fiscal year end; amounts x rate. skip: the
    year ends reported in another currency."""
    inc, bal = ([r for r in _yahoo(sym, kind) if str(r.get("period_ending"))[:10] not in skip] for kind in ("income", "balance"))
    if not inc and not bal:
        raise C.CompositeError(f"Yahoo Finance has no annual statements for {sym}.")
    out = {k: [] for k in ("net_income", "operating_income", "da", "ebitda", "equity", "debt", "cash", "shares", "revenue")}
    for rows, fields in ((inc, {"net_income": ("net_income_common_stockholders", "net_income"), "operating_income": ("operating_income", "ebit"),
                                "da": ("reconciled_depreciation",), "ebitda": ("ebitda", "normalized_ebitda"),
                                "revenue": ("total_revenue", "operating_revenue")}),
                         (bal, {"equity": ("common_stock_equity", "stockholders_equity"), "debt": ("total_debt",), "cash": ("cash_and_cash_equivalents",),
                                "shares": ("ordinary_shares_number", "share_issued")})):
        for r in rows:
            end = str(r.get("period_ending") or "")[:10]
            if not end:
                continue
            avail = _d(end) + dt.timedelta(days=YAHOO_LAG)
            for k, keys in fields.items():
                v = _num(r, *keys)
                if v is not None:
                    out[k].append((end, v if k == "shares" else v * rate, avail))
    for k in out:
        out[k].sort()
    return out


def _profile(sym):
    try:
        return (C._profiles([sym]) or {}).get(sym) or {}
    except C.CompositeError as e:
        C.partial_from(e, "Yahoo Finance profile")
        return {}


def _subject(symbol):
    from composite.equity import ratio_rules    # imported late: composite imports this module
    sym = (C._syms(symbol, 1) or ["AAPL"])[0]
    prof = _profile(sym)
    return sym, prof, ratio_rules.kind_of(prof.get("industry"))


def _adr_scale(yfigs, prof, px_ccy, last_px, *, domestic=False):
    """Detect ADR / share-class mismatches (market cap vs Yahoo ordinary shares) and return scale factor."""
    mc = (prof or {}).get("market_cap")
    sh = yfigs.get("shares") or []
    if not (mc and last_px and sh and sh[-1][1] > 0):
        return 1.0
    minor = C.MINOR_UNITS.get(px_ccy)
    px_major = last_px * minor[1] if minor else last_px
    if px_major <= 0:
        return 1.0
    ratio = (mc / px_major) / sh[-1][1]
    # A domestic annual filing can predate a sizeable offering or buyback.
    low, high = (.55, 1.8) if domestic else (.8, 1.2)
    return ratio if ratio < low or ratio > high else 1.0


def quoted_shares(figs, prof, ccy, last):
    """Scale once, where both the latest comparable close and the filing forms are known."""
    foreign = any(str(r.get("form", "")).startswith(("20-F", "40-F"))
                  for rows in figs.get("_annual", {}).values() for r in rows)
    if foreign and not (ccy and last and (C.num((prof or {}).get("market_cap")) or 0) > 0 and figs.get("shares")):
        raise C.CompositeError("ADR share ratio could not be verified", kind="not_covered")
    if not foreign and not figs.get("shares"):
        return figs, 1
    scale = _adr_scale(figs, prof, ccy, last, domestic=not foreign)
    if scale != 1:
        figs = dict(figs, shares=[(e, n * scale, a) for e, n, a in figs["shares"]])
    return figs, scale


def _yahoo_pack(sym, px_ccy, prof=None, last_px=None):
    from composite.equity.financials import yahoo_currencies    # imported late: composite imports this module
    named = yahoo_currencies(sym)
    fin_ccy = named.get("")
    if not fin_ccy:
        raise C.CompositeError(f"Yahoo Finance does not name the currency of the statements of {sym}, so no multiple is computed.", kind="not_covered")
    home = C.non_us_listing(sym) and C.MINOR_UNITS.get(px_ccy, (px_ccy,))[0] == fin_ccy
    if not px_ccy or not last_px or (not home and not (prof or {}).get("market_cap")):
        raise C.CompositeError("ADR share ratio could not be verified", kind="not_covered")
    conv = ""
    yfigs = yahoo_figures(sym, 1.0, {d for d, c in named.items() if c != fin_ccy})
    yfigs["_currency"] = fin_ccy
    scale = _adr_scale(yfigs, prof, px_ccy, last_px)
    if scale != 1.0:
        yfigs["shares"] = [(e, v * scale, a) for e, v, a in yfigs["shares"]]
        conv += "; ADR/share-class adjusted"
    return yfigs, "Yahoo annual statements (each year from 90 days after its end)" + conv, [YAHOO_FIN_SRC, YAHOO_SRC]


def _sec_failed(e):
    """An SEC failure for a U.S. company whose answer goes on from Yahoo's statements: said as a substitute source,
    unless SEC simply has nothing for this input (not_covered / input), where Yahoo is the usual basis. The note names
    the kind of failure only: the error's own text (backend URLs, a provider's detail) never reaches a card's notes."""
    kind = C.kind_of(e)
    if kind not in ("not_covered", "input"):
        C.note_fallback("Yahoo annual statements", f"SEC EDGAR did not answer just now ({kind.replace('_', ' ')})")


def _figures(sym, px_ccy, prof=None, items=None, last_px=None):
    """(figures, basis text, sources, is_sec): SEC for U.S. filers, else Yahoo (converted to trading currency and share class)."""
    if not C.non_us_listing(sym) and not sym.startswith("^"):
        try:
            figs = sec_figures(sym, items=items)
        except SplitsUnavailable:
            raise                                     # blank with the note, never a silent switch of basis
        except C.CompositeError as e:
            _sec_failed(e)                            # a switch of basis is said (status fallback), never silent
        else:
            figs, scale = quoted_shares(figs, prof, px_ccy, last_px)
            basis = "SEC filings (point-in-time by filing date)" + ("; ADR/share-class adjusted" if scale != 1 else "")
            return figs, basis, [SEC_SRC, YAHOO_SRC], True
    yfigs, basis, sources = _yahoo_pack(sym, px_ccy, prof=prof, last_px=last_px)
    return yfigs, basis, sources, False


# ---------------------------------------------------------------- views
def _with_filings(sym, figs, need, start):
    """figs with debt, cash, operating income and depreciation read out of each filing as a whole (composite.equity.filed_lines), as in the ratio grid: a single tag of the
    company facts holds a part of the debt or of depreciation at many companies. Unchanged where the filings give none."""
    from composite.equity import filed_lines            # imported late: composite imports this module
    try:
        filed = filed_lines.load(sym)
    except C.CompositeError as e:
        C.partial_from(e, "SEC EDGAR filed figures")
        return figs | {k: [] for k in ("da",) if k in need} | ({"debt": [("0001-01-01", None, dt.date.min)]} if "debt" in need else {})        # fail closed on unverified debt and partial DA
    told = filed.series((start - dt.timedelta(days=MAX_AGE)).isoformat()) if filed else {}
    return figs | {k: told[k] for k in need if k in told and (k == "debt" or any(v is not None for _, v, _ in told[k]))}


def _denom_ok(figs, measure):
    if measure == "pe":
        return bool(figs.get("net_income")), [figs.get("net_income") or []]
    if measure == "pb":
        return bool(figs.get("equity")), [figs.get("equity") or []]
    if measure in ("ps", "ev_sales"):
        return bool(figs.get("revenue")), [figs.get("revenue") or []]
    if figs.get("operating_income") and figs.get("da"):
        return True, [figs["operating_income"], figs["da"]]
    if figs.get("ebitda"):
        return True, [figs["ebitda"]]
    return False, []


def _sec_needs_fallback(figs, measure, today, closes_len):
    if not figs.get("shares"):
        return True
    ok, series_list = _denom_ok(figs, measure)
    if not ok:
        return True
    cash_need = [figs.get("cash") or []] if measure in ("ev_ebitda", "ev_sales") else []
    if any(not s for s in cash_need):
        return True
    all_req = [figs["shares"]] + series_list + cash_need
    if any((today - _d(_latest_end(s))).days > MAX_AGE for s in all_req):
        return True
    if closes_len > 100 and any(_distinct_ends(s) < 4 for s in series_list + [figs["shares"]]):
        return True
    return False


def _nm_warning(measure, cur_day, last_d, as_of, shares_as_of, raw_at_end):
    label = MEASURES[measure]
    if not shares_as_of.at(last_d):
        return f"Share count stopped after {cur_day} — switch to another source or period."
    if measure == "pe":
        p = as_of["net_income"].at(last_d)
        if not p:
            return f"TTM net income stopped after {cur_day} — switch to EV / Sales, P / S or P / B."
        if p[1] <= 0:
            return f"TTM net income is negative/zero since {cur_day} — switch to EV / Sales, P / S or P / B."
    elif measure == "ev_ebitda":
        oi = as_of["operating_income"].at(last_d) if "operating_income" in as_of else None
        da = as_of["da"].at(last_d) if "da" in as_of else None
        eb = None if any(p and p[1] is None for p in (oi, da)) else oi[1] + da[1] if (oi and da) else (as_of["ebitda"].at(last_d)[1] if "ebitda" in as_of and as_of["ebitda"].at(last_d) else None)
        if eb is None:
            return f"TTM EBITDA figures stopped after {cur_day} — switch to EV / Sales, P / S or P / B."
        if eb <= 0:
            return f"TTM EBITDA is negative/zero since {cur_day} — switch to EV / Sales, P / S or P / B."
    elif measure == "pb":
        p = as_of["equity"].at(last_d)
        if not p:
            return f"Book equity stopped after {cur_day} — switch to EV / Sales or P / S."
        if p[1] <= 0:
            return f"Book equity is negative/zero since {cur_day} — switch to EV / Sales or P / S."
    elif measure in ("ps", "ev_sales"):
        p = as_of["revenue"].at(last_d)
        if not p or p[1] <= 0:
            return f"TTM revenue unavailable/non-positive after {cur_day}."
    if raw_at_end is not None and raw_at_end > MAX_MULT[measure]:
        return f"{label} exceeded {MAX_MULT[measure]:.0f}x (near-zero denominator; last shown {cur_day}) — switch to EV / Sales, P / S or P / B."
    return f"No valid {label} after {cur_day}."


def _by_lines(sym, prof, measure, yrs, today, start, closes):
    """The multiples off single lines of the company facts, or Yahoo's yearly statements: {"rows": [(day, multiple, NM or None)], "basis", "sources", "tail", "warn"}.
    For the days before the statements of the ratio grid begin, and for a company without them."""
    req_map = {"pe": ["net_income"], "pb": ["equity"], "ps": ["revenue"],
               "ev_sales": ["revenue", "debt", "cash"], "ev_ebitda": ["operating_income", "da", "debt", "cash"]}
    need = list(req_map[measure])
    figs, basis, sources, from_sec = _figures(sym, prof.get("currency"), prof=prof, items=need + ["shares"], last_px=closes[-1][1])
    if from_sec and measure in ("ev_ebitda", "ev_sales"):
        figs = _with_filings(sym, figs, need, start)
    if from_sec and _sec_needs_fallback(figs, measure, today, len(closes)):
        try:
            yfigs, ybasis, ysources = _yahoo_pack(sym, prof.get("currency"), prof=prof, last_px=closes[-1][1])
            y_ok, y_ser = _denom_ok(yfigs, measure)
            s_ok, s_ser = _denom_ok(figs, measure)
            y_cash = bool(yfigs.get("cash")) if measure in ("ev_ebitda", "ev_sales") else True
            y_latest = _latest_end(y_ser[0]) if y_ok else ""
            s_latest = _latest_end(s_ser[0]) if s_ok else ""
            y_fresh = (y_ok and bool(yfigs.get("shares")) and y_cash
                       and (today - _d(y_latest)).days <= MAX_AGE
                       and (today - _d(_latest_end(yfigs["shares"]))).days <= MAX_AGE)
            sec_shares_bad = (not figs.get("shares")) or (today - _d(_latest_end(figs["shares"]))).days > MAX_AGE
            sec_denom_bad = (not s_ok) or any((today - _d(_latest_end(s))).days > MAX_AGE for s in s_ser)
            sec_cash_bad = measure in ("ev_ebitda", "ev_sales") and (not figs.get("cash") or (today - _d(_latest_end(figs["cash"]))).days > MAX_AGE)
            if y_fresh and (sec_shares_bad or sec_denom_bad or sec_cash_bad or _distinct_ends(y_ser[0]) > _distinct_ends(s_ser[0]) or y_latest > s_latest):
                figs, basis, sources, from_sec = yfigs, ybasis, ysources, False
        except C.CompositeError:
            pass
    if measure == "ev_ebitda" and figs.get("ebitda") and not (figs.get("operating_income") and figs.get("da")):
        need = ["ebitda", "debt", "cash"]
    missing = [k for k in need + ["shares"] if not figs.get(k)]
    if missing:
        raise C.CompositeError(f"{MEASURES[measure]} for {sym}: no {', '.join(m.replace('_', ' ') for m in missing)} figures in {basis.split(' (')[0]}.")
    as_of_map = {k: AsOf(figs[k]) for k in need}
    sh_as_of = AsOf(figs["shares"])
    from composite.equity import statement_fx
    quoted = prof.get("currency")
    major, unit = C.MINOR_UNITS.get(quoted, (quoted, 1))
    currency = figs.get("_currency") or ("USD" if from_sec else major)
    if not major:
        raise C.CompositeError("No trading currency for the closing prices.")
    if major != currency:
        fx = statement_fx.rates(major, currency, start)
        sources = [*sources, fx.source]
        basis += f"; closes converted from {major} to {currency} at each day's rate"
        closes = [(d, px * (fx.on(_d(d)) or 0) * unit) for d, px in closes]
    elif unit != 1:
        closes = [(d, px * unit) for d, px in closes]
    raw_series = multiples(closes, sh_as_of, as_of_map, measure)
    missing_fx = {d for d, px in closes if not px}
    if missing_fx:
        C.note_blank("No matching daily exchange rate for some closing prices")
    def _has_inputs(day):
        d = _d(day)
        if any((p := s.at(d)) and p[1] is None for s in as_of_map.values()):        # a filing that leaves the line open
            return False
        if not sh_as_of.at(d):
            return False
        if measure in ("ev_ebitda", "ev_sales") and not (as_of_map["debt"].at(d) and as_of_map["cash"].at(d)):
            return False
        if measure == "ev_ebitda" and "operating_income" in as_of_map:
            return bool(as_of_map["operating_income"].at(d) and as_of_map["da"].at(d))
        key = {"pe": "net_income", "pb": "equity", "ps": "revenue", "ev_sales": "revenue", "ev_ebitda": "ebitda"}[measure]
        return bool(as_of_map[key].at(d))

    tail = (" · net income incl. noncontrolling interests (ProfitLoss)" if figs.get("_pl") else "")
    return {"rows": [(d, NM if v is None and d not in missing_fx and _has_inputs(d) else v) for d, v in raw_series], "basis": basis, "sources": sources, "tail": tail,
            "warn": lambda cur_day, last_d, raw: _nm_warning(measure, cur_day, last_d, as_of_map, sh_as_of, raw)}


def _by_grid(sym, prof, measure, start, closes):
    """The same out of the statements of the ratio grid, read as the grid reads the days of its columns: {"rows", "why": {day: reason for a blank}, "basis", "sources", "tail",
    "young": do the statements begin with the company itself?}. None
    without those statements; a CompositeError with the grid's reason where it has them and no multiple can be worked out: the single lines would only hide it."""
    from composite.equity import ratio_valuation, ratios as R      # imported late: composite imports this module
    try:
        got, st, _, _ = R.engine(sym, "annual", "auto", R.company_kind(sym))
        splits = R._splits(sym)
        reader = ratio_valuation.Reader(sym, st, got["currency"], splits, prof, ratio_valuation.filed_again(sym, st, splits), start, closes[-1][1])
    except C.CompositeError as e:
        if C.kind_of(e) not in ("not_covered", "input"):
            C.partial_from(e, "the statements of the ratio grid")
        return None
    rows = [] if reader.why else ratio_valuation.daily(reader, closes, measure)
    if all(v is None for _, v, _, _ in rows):
        raise C.CompositeError(f"{MEASURES[measure]} for {sym}: {reader.why or (rows[-1][2] if rows else 'no twelve months of figures were public on any day of the window.')}".rstrip(".") + ".", kind="not_covered")
    marks = sorted({m for *_, m in rows if m})
    sec = st.provider == "sec"
    fx = f"; prices in {reader.major} turned into {got['currency']} at the rate of each day" if reader.fx is not None else ""
    basis = ("SEC filings (point-in-time by filing date)" if sec else f"Yahoo Finance statements (each period from {YAHOO_LAG} days after its end)") + fx
    return {"rows": [r[:2] for r in rows], "why": {d: w for d, _, w, _ in rows if w}, "basis": basis, "tail": "".join(f" · {m.rstrip('.')}" for m in marks), "young": len(st.years) < 5,
            "sources": C.uniq_sources([SEC_SRC if sec else YAHOO_FIN_SRC, YAHOO_SRC, *([reader.fx.source] if reader.fx else [])])}


def _gaps(whys):
    """One note for each stretch of days without a multiple, with the reason the ratio grid gives for such a day."""
    out = []
    for d in sorted(whys):
        text = whys[d].replace(d, "then")
        if out and out[-1][2] == text and (_d(d) - _d(out[-1][1])).days <= 10:
            out[-1][1] = d
        else:
            out.append([d, d, text])
    return [f"Blank {a} to {b}: {text}" if a != b else f"Blank on {a}: {text}" for a, b, text in out]


OVERLAP = 0.05                          # the older days are drawn when the two readings are this close where they overlap
NM_TEXT = {"pe": "Trailing net income", "pb": "Book equity", "ps": "Trailing revenue", "ev_sales": "Enterprise value or trailing revenue", "ev_ebitda": "Enterprise value or trailing EBITDA"}


def _joined(grid, ask, first):
    """The grid's days, and before them those of the lines (ask() reads them) where the two agree; (rows, basis, sources, tail, warn)."""
    since = grid["rows"][0][0]
    warn, before, tail, sources = None, [], grid["tail"], grid["sources"]
    if first < since and not grid["young"]:        # a company just listed: its average share count is of before and after the listing, so of no use beside a balance sheet
        try:
            old = ask()
        except C.CompositeError:
            old = None
        now = dict(grid["rows"])
        apart = sorted(abs(v / now[d] - 1) for d, v in (old["rows"] if old else ()) if isinstance(v, float) and isinstance(now.get(d), float))
        if apart and quantile(apart, 0.5) <= OVERLAP:
            before, tail = [r for r in old["rows"] if r[0] < since], f"{tail} · before {since} from single lines of the filings{old['tail']}"
            sources = C.uniq_sources(list(sources) + list(old["sources"]))
        else:
            tail += f" · starts {since}: " + ("older figures in the filings are not on the same definitions" if apart else "no older figures")
    return before + grid["rows"], grid["basis"], sources, tail, warn


def bands(symbol="AAPL", measure="pe", years="5", today=None, **_):
    sym, prof, kind = _subject(symbol)
    measure = measure if measure in MEASURES else "pe"
    yrs = int(years) if str(years) in ("3", "5", "10") else YEARS
    if kind == "bank" and measure in ("ev_ebitda", "ev_sales"):
        raise C.CompositeError(f"{MEASURES[measure]} carries no meaning for a bank (deposits are its raw material, not debt): pick P/E, P/S or P/B.")
    if kind == "mortgage_reit" and measure in ("ev_ebitda", "ev_sales"):
        raise C.CompositeError(f"{MEASURES[measure]} carries no meaning for a mortgage REIT (borrowing is its trade, not corporate leverage): pick P/E, P/S or P/B.")
    today = today or dt.date.today()
    start = C.minus_months(today, 12 * yrs)
    closes = (C.history([sym], start) or {}).get(sym) or []
    if not closes:
        raise C.CompositeError(f"Yahoo Finance returned no prices for {sym}.")
    grid = _by_grid(sym, prof, measure, start, closes)
    ask = lambda: _by_lines(sym, prof, measure, yrs, today, start, closes)  # noqa: E731
    if grid:
        rows, basis, sources, tail, warn = _joined(grid, ask, closes[0][0])
    else:
        old = ask()
        rows, basis, sources, tail, warn = (old[k] for k in ("rows", "basis", "sources", "tail", "warn"))
    whys = grid["why"] if grid else {}
    kept = {d: px for d, px in closes}
    cap = MAX_MULT[measure]
    clipped, neg_days, miss_days = (sum(1 for _, v in rows if on(v)) for on in (lambda v: isinstance(v, float) and v > cap, lambda v: v == NM, lambda v: v is None))
    raw_last = rows[-1][1]
    series = [(d, v if isinstance(v, float) and 0 < v <= cap else None) for d, v in rows]
    pts = [(d, v) for d, v in series if v is not None]
    if not pts:
        raise C.CompositeError(f"{MEASURES[measure]} for {sym}: no positive denominator in the last {yrs} years (negative earnings or book value give no multiple).", kind="not_covered")
    vals = sorted(v for _, v in pts)
    p10, med, p90 = (quantile(vals, q) for q in (0.1, 0.5, 0.9))
    cur_day, cur = pts[-1]
    pct = percentile_of(vals, cur)
    xs = [d for d, _ in series]
    label = MEASURES[measure]
    stale_now = raw_last == NM or (_d(series[-1][0]) - _d(cur_day)).days > 14
    if stale_now:
        cur_name = f"{label}  n/m now (last {cur:.1f}x on {cur_day})"
        summary = {"current": None, "median": round(med, 3), "p10": round(p10, 3), "p90": round(p90, 3),
                   "percentile": None, "last_valid": round(cur, 3), "last_valid_date": cur_day}
        if raw_last == NM and measure.startswith("ev_"):
            warning = f"{NM_TEXT[measure]} is zero or negative. Last meaningful multiple on {cur_day}."
        elif warn:
            warning = warn(cur_day, _d(series[-1][0]), raw_last if isinstance(raw_last, float) else None)
        elif raw_last is None:
            warning = f"No {label} since {cur_day}. {whys.get(series[-1][0], '')}".strip()
        elif raw_last == NM:
            warning = f"{NM_TEXT[measure]} is negative or zero since {cur_day}: choose another multiple."
        else:
            warning = f"{label} exceeded {cap:.0f}x (near-zero denominator; last shown {cur_day}): choose another multiple."
    else:
        cur_name = f"{label}  {cur:.1f}x ({ordinal(round(pct))} percentile)"
        summary = {"current": round(cur, 3), "median": round(med, 3), "p10": round(p10, 3), "p90": round(p90, 3), "percentile": round(pct, 1)}
        warning = None
    flat = lambda v: [round(v, 3)] * len(xs)  # noqa: E731
    traces = [
        {"type": "scatter", "mode": "lines", "name": "10th percentile", "x": xs, "y": flat(p10), "line": {"width": 0}, "showlegend": False, "hoverinfo": "skip"},
        {"type": "scatter", "mode": "lines", "name": f"10th-90th percentile  {p10:.1f}x - {p90:.1f}x", "x": xs, "y": flat(p90), "line": {"width": 0},
         "fill": "tonexty", "fillcolor": "rgba(57,135,229,0.13)", "hoverinfo": "skip"},
        {"type": "scatter", "mode": "lines", "name": f"Median  {med:.1f}x", "x": xs, "y": flat(med), "line": {"width": 1.5, "dash": "dash", "color": C.PALETTE[2]}, "hoverinfo": "skip"},
        {"type": "scatter", "mode": "lines", "name": cur_name, "x": xs, "y": [None if v is None else round(v, 3) for _, v in series],
         "line": {"width": 2, "color": C.PALETTE[0]}, "connectgaps": False, "hovertemplate": "%{y:.1f}x<extra>" + label + "</extra>"},
    ]
    lay = C._layout(True)
    lay["yaxis"]["ticksuffix"] = "x"
    notes = ([f"{neg_days} days without a positive denominator left blank"] if neg_days else []) + \
            ([f"{miss_days} days without required filings left blank"] if miss_days and not whys else []) + \
            ([f"{clipped} days above {cap:.0f}x clipped"] if clipped else [])
    tail += (" · " + " · ".join(notes)) if notes else ""
    lay["annotations"] = [C._note(f"{sym} · {label} ({yrs}Y) to {cur_day} · {basis}{tail}")]
    results = [{"date": d, "multiple": None if v is None else round(v, 3), "close": round(kept[d], 2)} for d, v in reversed(series)]
    out = {"data": traces, "layout": lay, "sources": sources, "results": results, "summary": summary,
           "convention": f"{yrs}Y window · {basis}{tail}"}
    if prof.get("currency"):
        out["currency"] = prof["currency"]              # of the closes, as quoted: GBp in London
    if warning:
        out["warning"] = warning
    if whys:
        out["notes"] = _gaps(whys)
    return out


log = logging.getLogger("terminal.valuation")
PEER_MIN = 3
PEER_WAIT = 10.0                        # seconds the chart waits for its peers once its own line is ready
PEER_FIELDS = ("pe", "ev_ebitda", "ev_sales", "pb")        # P/S: Comparable companies has none


def peer_median(sym, measure):
    """(median, the peers that have the multiple, the company's own on the same basis, sources, what did not answer) from
    Comparable companies, whose peers and figures these are (no ceiling: a median does not need one)."""
    from composite.core.cache import Partial, _collect
    token = C._SWR_NOTES.set([])                         # the age of its saved copies, and what it says about single peers, stay on its own card
    try:
        got = _collect(lambda: C.comps(symbol=sym))
    finally:
        C._SWR_NOTES.reset(token)
    lacking = got.missing if isinstance(got, Partial) else []
    got = got.value if isinstance(got, Partial) else got
    peers = [(r["symbol"], v) for r in got["results"] if r.get("symbol") and not r.get("_hl") and not r.get("_pin")
             and (v := C.num(r.get(measure))) is not None and v > 0]
    own = next((C.num(r.get(measure)) for r in got["results"] if r.get("_hl")), None)
    return quantile(sorted(v for _, v in peers), 0.5), [s for s, _ in peers], own, got.get("sources") or [C.src("Yahoo Finance", "peer multiples", C.YAHOO_URL)], lacking


def with_peers(out, sym, measure, found, day):
    """The answer of bands() with the current peer median, or with the reason why there is none."""
    med, peers, own, sources, lacking = found
    label = MEASURES[measure]
    if lacking:
        C.note_partial([f"{x} (current peer median)" for x in lacking])
    if len(peers) < PEER_MIN:
        return dict(out, notes=list(out.get("notes") or []) + [f"No current peer median: {len(peers)} of the peers {'has' if len(peers) == 1 else 'have'} a {label} ({PEER_MIN} needed)."])
    xs = out["data"][-1]["x"]
    line = {"type": "scatter", "mode": "lines", "name": f"Current peer median  {med:.1f}x (N={len(peers)}{f'; {sym} {own:.1f}x' if own else ''})", "x": xs, "y": [round(med, 3)] * len(xs),
            "line": {"width": 1.5, "dash": "longdash", "color": C.PALETTE[3]}, "hoverinfo": "skip"}
    note = (f"Current peer median: {med:.1f}x, the median {label} of {len(peers)} peers ({', '.join(peers)}), trailing figures as Yahoo Finance gave them on {day}. "
            + (f"On that basis {sym} is at {own:.1f}x. " if own else "") +
            "One level drawn across the window, not a history of the peers.")
    return dict(out, data=out["data"] + [line], notes=list(out.get("notes") or []) + [note], sources=C.uniq_sources(list(out["sources"]) + sources),
                summary=dict(out["summary"], peer_median=round(med, 3), peer_n=len(peers), peer_date=day, own_on_peer_basis=own and round(own, 3)))


def bands_view(symbol="AAPL", measure="pe", years="5", **_):
    """bands() and, beside it, the current median of the company's peers. The peers never hold back or fail the chart."""
    from composite.equity.comps import NO_PEERS
    sym = (C._syms(symbol, 1) or ["AAPL"])[0]
    m = measure if measure in MEASURES else "pe"
    ex = C.cf.ThreadPoolExecutor(max_workers=1)
    try:
        ask = ex.submit(peer_median, sym, m) if m in PEER_FIELDS else None
        out = bands(symbol, measure, years)
        if ask is None:
            return dict(out, notes=list(out.get("notes") or []) + [f"No current peer median for {MEASURES[m]}: Comparable companies does not have it."])
        try:
            left = C.time_left()
            found = ask.result(timeout=PEER_WAIT if left is None else max(0.1, min(PEER_WAIT, left - 3)))
        except C.cf.TimeoutError:
            C.note_partial(["the current peer median (still being collected)"])
            return out
        except C.CompositeError as e:
            if C.kind_of(e) in ("not_covered", "input") or NO_PEERS in str(e):
                return dict(out, notes=list(out.get("notes") or []) + ["No current peer median: Comparable companies finds no peers."])
            C.partial_from(e, "the current peer median (Comparable companies)")
            return out
        except Exception:  # noqa: BLE001 - a fault in the peers is no reason to lose the chart
            log.exception("peer median of %s", sym)
            C.note_partial(["the current peer median (Comparable companies)"])
            return out
        return with_peers(out, sym, m, found, C._today().isoformat())
    finally:
        ex.shutdown(wait=False)


def _round4(v):
    """Floats rounded to 4 places, NaN/Inf floats as None; anything that is not a float is left as it is."""
    if not isinstance(v, float):
        return v
    x = C.finite(v)
    return None if x is None else round(x, 4)


def dupont_rows(cols, bank=False):
    """Fiscal-year columns of the ratio engine (composite.equity.ratios) -> rows newest first, in percent, times and units
    of currency. The ratios are the engine's own, so this card and the ratio grid cannot differ, but for the net margin of a year in which a
    business was sold: all net income here, so that the parts multiply to ROE. None where the engine says NM."""
    from composite.equity import ratios as R    # imported late: it imports this module

    def num(v):
        return None if v == R.NM else v
    rows = []
    for c in cols:
        x, year, bal, bal0 = c["cells"], c["year"], c["bal"], c["bal0"]
        t = year.get("tax_rate")
        row = {"fiscal_year_end": c["end"], "net_margin": R.ratio(year.get("ni"), year.get("revenue"), 100), "asset_turnover": x["asset_turnover"],
               "equity_multiplier": R.ratio(R.mean(bal.get("assets"), bal0.get("assets")), R.thin(bal, bal0)), "roe": x["roe"],
               "tax_rate": None if bank or t is None else t * 100, "nopat": None if bank else year.get("nopat"),
               "invested_capital": None if bank else R.mean(bal.get("invested"), bal0.get("invested")), "roic": None if bank else x["roic"]}
        rows.append({k: _round4(num(v)) for k, v in row.items()})
    return rows


def roic_dupont(symbol="AAPL", **_):
    from composite.equity import financials as F    # imported late: composite imports this module
    from composite.equity import ratio_rules, ratio_valuation
    from composite.equity import ratios as R
    sym = (C._syms(symbol, 1) or ["AAPL"])[0]
    kind = R.company_kind(sym)
    lender = not ratio_rules.invested_capital_means_something(kind)
    got, st, cols, _notes = R.engine(sym, "annual", "auto", kind, per_share=False)
    cols = [c for c in cols if c["key"] != "LTM"]
    restated, left = ratio_valuation.filed_again(sym, st, R._splits(sym)), {}
    for c in cols:                      # blank where the grid is: returns that would mix the company with and without a business
        why = dict.fromkeys(restated.blanks(c["end"], c["ago"], False), R.RESTATED) | R.uneven(restated, c["end"], c["ago"])[0]
        for k in ("roic", "asset_turnover"):
            if why.get(k) and c["cells"][k] is not None:
                c["cells"][k] = None
                left.setdefault(why[k].rstrip("."), {})[c["end"][:4]] = True
    sec = got["provider"] == "sec"
    basis = f"{'SEC EDGAR' if sec else 'Yahoo Finance'} annual statements ({got['currency']})"
    extra = [R.LONG_ONLY] if not lender and any(c["bal"].get("long_only") for c in cols) else []
    held = [c["end"][:4] for c in cols if c["year"].get("ni_clean")]
    if held:
        extra.append(f"net margin with the profit of the business sold, so that the parts multiply to ROE; Financial ratios leaves it out ({', '.join(held)})")
    mixed = [c["end"][:4] for c in cols if "net_margin" in R.sold(c["now"], c["before"], *(restated.lighter("annual", c[k]) for k in ("end", "ago")))]
    if mixed:
        extra.append(f"net margin with the profit of a business sold that revenue leaves out, so Financial ratios leaves it blank ({', '.join(mixed)})")
    next_to_none = [c["end"][:4] for c in cols if R.thin(c["bal"], c["bal0"]) == 0.0]
    if next_to_none:
        extra.append(f"equity multiplier and ROE blank where average equity is next to nothing ({', '.join(next_to_none)})")
    extra += [f"ROIC and asset turnover blank in {', '.join(years)}: {text[0].lower()}{text[1:]}" for text, years in left.items()]
    if not lender:
        debt_left = {}
        for c in cols:
            if c["cells"]["roic"] is None and (why_d := c["bal"].get("no_debt") or c["bal0"].get("no_debt")):
                debt_left.setdefault(why_d.rstrip("."), {})[c["end"][:4]] = True
        extra += [f"ROIC and invested capital blank in {', '.join(years)}: debt left open ({text})" for text, years in debt_left.items()]
        extra += [text for text, on in ((ratio_valuation.EBIT.get(st.ebit), st.ebit in ratio_valuation.EBIT), (ratio_valuation.LEASED, st.with_leases)) if on]
    return _dupont_out(sym, dupont_rows(cols, lender), lender, basis, [F.SEC_SRC if sec else F.YAHOO_SRC], got["currency"], extra)


def _dupont_out(sym, rows, lender, basis, sources, ccy=None, extra=()):
    if not rows:
        raise C.CompositeError(f"No annual net income figures for {sym}.")
    rows = [dict(r, **{k: None if r[k] is None else round(r[k] / 1e6, 1) for k in ("nopat", "invested_capital")}) for r in rows]   # millions
    note = (f"{sym} · {basis} · ROE = net margin x asset turnover x equity multiplier, on the average of the balances at the start and the end of the year"
            + (" · lender: ROIC not computed (deposits and borrowings are its trade, not invested capital)" if lender else
               " · ROIC = operating income x (1 - tax rate) / average (debt + equity - cash), debt without leases where the source tells them apart; tax rate clipped to 0-35%")
            + "".join(f" · {x}" for x in extra))
    return {"results": rows, "sources": sources, "note": note, "convention": note, **({"currency": ccy} if ccy else {}),
            "as_of": C.newest_date(r["fiscal_year_end"] for r in rows)}      # the latest fiscal year shown


def static_sources(name, p):
    sym = str((p or {}).get("symbol") or "AAPL").upper()
    us = "." not in sym and not sym.startswith("^")
    if name == "roic_dupont":
        return [SEC_SRC] if us else [YAHOO_FIN_SRC]
    return [SEC_SRC, YAHOO_SRC] if us else [YAHOO_FIN_SRC, YAHOO_SRC]
