"""Calendar-based Legacy COT scores across weekly and semiweekly reports."""

import asyncio
from bisect import bisect_right
from collections import Counter
from datetime import date, timedelta
from functools import wraps

from openbb_cftc.models import cot, cot_index as ci, cot_movers as cm, cot_positioning as cp
from openbb_cftc.utils import cot_markets
from openbb_core.app.model.abstract.error import OpenBBError
from openbb_core.provider.abstract.annotated_result import AnnotatedResult
from openbb_core.provider.utils.errors import EmptyDataError
from pydantic.fields import FieldInfo


def _basis(query):
    return {"report_family": "legacy", "basis": "futures_only" if query.futures_only else "combined"}


def _span(days):
    return f"Δ{days}d" if days is not None else None


def _anchor(dates, target, tolerance):
    """Dates are ascending. At equal distances prefer the newer report."""
    if len(dates) < 2:
        return None
    wanted = dates[-1] - timedelta(days=target)
    i = bisect_right(dates, wanted, hi=len(dates) - 1)
    candidates = [j for j in (i - 1, i) if 0 <= j < len(dates) - 1]
    if not candidates:
        return None
    best = min(candidates, key=lambda j: (abs((dates[j] - wanted).days), -j))
    return best if abs((dates[best] - wanted).days) <= tolerance else None


def _change(score, previous):
    return round(score - previous, 1) if score is not None and previous is not None else None


def _rolling_scores(nets, lookback_weeks, group, dates, indices=None):
    """Score each requested report on (report date - W weeks, report date]."""
    width = timedelta(weeks=lookback_weeks)
    scores = []
    for i in range(len(dates)) if indices is None else indices:
        start = bisect_right(dates, dates[i] - width, hi=i + 1)
        window = [v for v in nets[start:i + 1] if v is not None]
        score = ci.positioning_score(window) if nets[i] is not None else None
        scores.append(ci._exposure_score(score, group))
    return scores


def build_series(rows, lookback_weeks, *, snapshot=False):
    """Share dated nets and scoring between history and the market snapshot."""
    reports = {}
    for row in rows:
        try:
            day = date.fromisoformat(str(row.get("report_date_as_yyyy_mm_dd"))[:10])
        except ValueError:
            continue
        reports[day] = row
    dates = sorted(reports)
    indices = range(len(dates))
    if snapshot and dates:
        # Only the current, previous and weekly readings need scores. Retain
        # the full input history for the window ending on each of those days.
        weekly = _anchor(dates, 7, 1)
        indices = sorted(set(indices[-2:]) | ({weekly} if weekly is not None else set()))
    result = []
    for i in indices:
        interest = ci._number(reports[dates[i]].get("open_interest_all"))
        result.append({"report_date": dates[i].isoformat(), "open_interest": int(interest) if interest is not None else None})
    for group, (long_field, short_field) in ci.TRADER_GROUPS.items():
        nets = []
        for day in dates:
            row = reports[day]
            longs, shorts = ci._number(row.get(long_field)), ci._number(row.get(short_field))
            nets.append(longs - shorts if longs is not None and shorts is not None else None)
        scores = _rolling_scores(nets, lookback_weeks, group, dates, indices)
        for i, item, score in zip(indices, result, scores, strict=True):
            net, interest = nets[i], item["open_interest"]
            item[f"{group}_net"] = int(net) if net is not None else None
            item[f"{group}_net_pct_oi"] = round(100 * net / interest, 2) if net is not None and interest else None
            item[f"{group}_score"] = score
    return result


def _comparisons(series, group):
    dates = [date.fromisoformat(row["report_date"]) for row in series]
    days = (dates[-1] - dates[-2]).days if len(dates) > 1 else None
    key = f"{group}_score"
    score = series[-1][key] if series else None
    out = {"delta_days": days, "delta_span": _span(days),
           "change_prev": _change(score, series[-2][key] if days is not None else None)}
    for name, period, target, tolerance in (("weekly", "1w", 7, 1), ("monthly", "1m", 30, 5)):
        i = _anchor(dates, target, tolerance)
        out[f"{name}_anchor_date"] = series[i]["report_date"] if i is not None else None
        out[f"change_{period}"] = _change(score, series[i][key] if i is not None else None)
    return out


def readout(series, group):
    latest = series[-1] if series else {}
    score = latest.get(f"{group}_score")
    out = {"score": score, "zone": ci.zone_for(score, group),
           "is_extreme": score is not None and (score <= ci.EXTREME_LOW or score >= ci.EXTREME_HIGH),
           "net": latest.get(f"{group}_net"), "net_pct_oi": latest.get(f"{group}_net_pct_oi"),
           **_comparisons(series, group)}
    for field in ("score", "net_pct_oi"):
        values = [v for row in series if (v := row.get(f"{group}_{field}")) is not None]
        out[f"{field}_low"] = min(values, default=None)
        out[f"{field}_high"] = max(values, default=None)
    return out


def score_market(market, rows, lookback_weeks):
    series = build_series(rows, lookback_weeks, snapshot=True)
    if not series:
        return None
    latest = series[-1]
    out = {"market": market["label"], "report_date": latest["report_date"], "open_interest": latest["open_interest"]}
    for group in ci.TRADER_GROUPS:
        changes = _comparisons(series, group)
        out.update({k: changes[k] for k in ("delta_days", "delta_span", "weekly_anchor_date")})
        out[group] = latest[f"{group}_score"]
        out[f"{group}_zone"] = ci.zone_for(out[group], group)
        out[f"{group}_net_pct_oi"] = latest[f"{group}_net_pct_oi"]
        out[f"{group}_change"] = changes["change_prev"]
        out[f"{group}_change_1w"] = changes["change_1w"]
    return out


async def _extract_index(query, credentials, **kwargs):
    async def one(market):
        request = cot.CftcCotQueryParams(code=market["code"], report_type="legacy", measure="positions",
                                         futures_only=query.futures_only, limit=None)
        try:
            rows = await cot.CftcCotFetcher.aextract_data(request, credentials)
        except (OpenBBError, EmptyDataError):
            return None
        return score_market(market, rows, query.lookback_weeks)

    scores = await asyncio.gather(*(one(m) for m in cot_markets.markets_for(query.asset_class)))
    results = [r for r in scores if r]
    if not results:
        raise EmptyDataError("No curated COT market returned a scoreable report history.")
    return results


def _cycle(rows):
    latest = max((r["report_date"] for r in rows), default=None)
    current = [r for r in rows if r["report_date"] == latest]
    counts = Counter(r["delta_days"] for r in current if r.get("delta_days") is not None)
    # A tied mode favors the shorter span, independent of market order.
    days = min(counts, key=lambda d: (-counts[d], d), default=None)
    eligible = [r for r in current if days is not None and r.get("delta_days") == days]
    return eligible, {"report_date": latest, "cycle_delta_days": days, "cycle_delta_span": _span(days),
                      "stale_markets": [r["market"] for r in rows if r["report_date"] != latest],
                      "cycle_mismatches": [r["market"] for r in current if days is None or r.get("delta_days") != days]}


def _index(query, data, **kwargs):
    basis = _basis(query)
    order = {m["label"]: i for i, m in enumerate(cot_markets.COT_MARKETS)}
    rows = sorted(data, key=lambda r: order.get(r["market"], len(order)))
    eligible, cycle = _cycle(rows)
    changes = [{"market": r["market"], "trader_group": g, "score": r[g], "change": r[f"{g}_change"]}
               for r in eligible for g in ci.TRADER_GROUPS if r.get(f"{g}_change") is not None]
    changes.sort(key=lambda m: abs(m["change"]), reverse=True)
    names = {r["market"] for r in rows}
    classes = {m["asset_class"]: cot_markets.COT_ASSET_CLASSES[m["asset_class"]]
               for m in cot_markets.COT_MARKETS if m["label"] in names}
    return AnnotatedResult(result=[ci.CftcCotIndexData.model_validate({**r, **basis}) for r in rows],
                           metadata={**basis, **cycle, "lookback_weeks": query.lookback_weeks, "asset_classes": classes,
                                     "markets": len(rows), "extremes": sum(map(ci.is_extreme, rows)), "largest_changes": changes[:8]})


def _movers(query, data, **kwargs):
    basis = _basis(query)
    eligible, cycle = _cycle(data)
    ranked = cm.build_movers(eligible, query.limit)
    by_market = {r["market"]: r for r in eligible}
    groups = {label: key for key, label in ci.GROUP_LABELS.items()}
    for move in ranked:
        row = by_market[move["market"]]
        group = groups[move["trader_group"]]
        move.update(basis, report_date=row["report_date"], delta_days=row["delta_days"], delta_span=_span(row["delta_days"]),
                    weekly_anchor_date=row.get("weekly_anchor_date"), change_1w=row.get(f"{group}_change_1w"))
    extremes = sum(s <= ci.EXTREME_LOW or s >= ci.EXTREME_HIGH for s in map(cm.mover_score, ranked))
    return AnnotatedResult(result=[cm.CftcCotMoversData.model_validate(r) for r in ranked],
                           metadata={**basis, **cycle, "lookback_weeks": query.lookback_weeks, "markets": len(data),
                                     "largest_move": ranked[0]["change"] if ranked else None, "extremes": extremes})


def _positioning(query, data, **kwargs):
    market, rows = data
    basis = _basis(query)
    series = build_series(rows, query.lookback_weeks)
    first = series[0]["report_date"] if series else None
    last = series[-1]["report_date"] if series else None
    weeks = (date.fromisoformat(last) - date.fromisoformat(first)).days // 7 + 1 if series else 0
    return AnnotatedResult(result=[cp.CftcCotPositioningData.model_validate({**r, **basis}) for r in series],
                           metadata={**basis, "market": market["label"], "contract": market["contract"],
                                     "asset_class": market["asset_class"], "lookback_weeks": query.lookback_weeks,
                                     "reports": len(series), "weeks": weeks, "report_date": last, "window_start": first,
                                     **{group: readout(series, group) for group in ci.TRADER_GROUPS}})


def _declare(model, fields):
    for name, (kind, title) in fields.items():
        if name not in model.model_fields:
            model.__annotations__[name] = kind | None
            model.model_fields[name] = FieldInfo(annotation=kind | None, default=None, title=title, description=title)
    model.model_rebuild(force=True)


def install(applied):
    raw = cot.CftcCotFetcher
    index, movers, positioning = ci.CftcCotIndexFetcher, cm.CftcCotMoversFetcher, cp.CftcCotPositioningFetcher
    if index.aextract_data is _extract_index:
        return
    common = {"report_family": (str, "CFTC report family"), "basis": (str, "Report basis")}
    dated = {**common, "delta_days": (int, "Days since previous report"), "delta_span": (str, "Report span"),
             "weekly_anchor_date": (date, "Weekly comparison date")}
    _declare(ci.CftcCotIndexData, {**dated, **{f"{g}_change_1w": (float, f"{label} weekly score change")
                                             for g, label in ci.GROUP_LABELS.items()}})
    _declare(cm.CftcCotMoversData, {**dated, "report_date": (date, "Report date"), "change_1w": (float, "Weekly score change")})
    _declare(cp.CftcCotPositioningData, common)
    cot_markets.COT_MARKETS = tuple(
        dict(m, code="CFTC_067651", contract="WTI-PHYSICAL") if m["label"] == "WTI Oil" else m
        for m in cot_markets.COT_MARKETS
    )
    original = raw.aextract_data

    @wraps(original)
    async def extract_raw(query, credentials, **kwargs):
        code = (query.code or "").strip().removeprefix("CFTC_")
        if query.start_date is None and not code[:3].isdigit():
            anchor = min(query.end_date, date.today()) if query.end_date else date.today()
            query = query.model_copy(update={"start_date": anchor - timedelta(days=14)})
        return await original(query, credentials, **kwargs)

    # Fetcher.__init_subclass__ binds extract_data from aextract_data, and fetch_data invokes extract_data: patch both.
    raw.aextract_data = raw.extract_data = staticmethod(extract_raw)
    ci.score_market = score_market
    cp._rolling_scores, cp.build_series, cp.readout = _rolling_scores, build_series, readout
    index.aextract_data = index.extract_data = staticmethod(_extract_index)
    index.transform_data = staticmethod(_index)
    movers.transform_data = staticmethod(_movers)
    positioning.transform_data = staticmethod(_positioning)
    for fetcher in (raw, index, movers, positioning):
        fetcher._terminal_cache_rev = "cot_semiweekly_v1"
    applied.append("COT calendar windows, comparable report spans and NYMEX WTI")
