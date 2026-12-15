"""G1 calendar fixtures for the weekly to semiweekly Legacy COT transition."""

import asyncio
from datetime import date, timedelta
from unittest.mock import patch

from _common import check, done

import columns
import run_backend as rb
from openbb_cftc.models import cot, cot_index as ci, cot_movers as cm, cot_positioning as cp
from openbb_cftc.utils import cot_markets as markets


def report(day, net):
    row = {"report_date_as_yyyy_mm_dd": f"{day}T00:00:00.000", "open_interest_all": "1000"}
    for long, short in ci.TRADER_GROUPS.values():
        row.update({long: str(200 + net), short: "200"})
    return row


market = {"label": "WTI Oil", "contract": "WTI-PHYSICAL", "asset_class": "hard_commodities", "code": "CFTC_067651"}
rb.install_cot_canada([])
rb.install_cot_semiweekly([])
rb.install_cot_canada([])
rb.install_cot_semiweekly([])
check([m for m in markets.COT_MARKETS if m["label"] == "WTI Oil"] == [market], "NYMEX WTI once")
check(sum(m["code"] == "CFTC_090741" for m in markets.COT_MARKETS) == 1, "CAD retained once")
index, movers, positioning, raw = ci.CftcCotIndexFetcher, cm.CftcCotMoversFetcher, cp.CftcCotPositioningFetcher, cot.CftcCotFetcher
for fetcher in (index, movers, positioning, raw):
    check(fetcher._terminal_cache_rev == "cot_semiweekly_v1", "invalidate old COT answers")
    check(fetcher.transform_query({"code": "all"} if fetcher is raw else {}).futures_only == (fetcher is not raw), "basis defaults")

end = date(2026, 12, 16)
# Mon/Wed reports. The -120 exactly 364 days back is outside today's window but inside Monday's.
# Both eligible extremes fall before the last 52 reports. Monday 30 scores 150/200 = 75.
history = [report(end - timedelta(days=d), {364: -120, 359: -20, 357: 80, 2: 30, 0: 55}.get(d, 10))
           for d in range(365) if d % 7 in (0, 2)]
scored = ci.score_market(market, history, 52)
check((scored["large_specs"], scored["commercials"]) == (75.0, 25.0), "55 within [-20,80], hedging inverted")
check(scored["large_specs_change"] == 0.0, "prior report scored against its own [-120,80]")
series = cp.build_series(history, 52)
check([r["large_specs_score"] for r in series[-2:]] == [75.0, 75.0] and series[-1]["commercials_score"] == 25.0,
      "same dated scores in history, no future reports in Monday's range")

transition = [report(date(2026, 12, d), n) for d, n in [(8, 0), (14, 100), (16, 75), (21, 25)]]
for size, days, anchor, prev, weekly in [(2, 6, "08", 50, 50), (3, 2, "08", -25, 25), (4, 5, "14", -50, -75)]:
    row = ci.score_market(market, transition[:size], 52)
    info = cp.readout(cp.build_series(transition[:size], 52), "large_specs")
    for item in (row, info):
        check((item["delta_days"], item["delta_span"]) == (days, f"Δ{days}d"), "actual elapsed report dates")
        check(item["weekly_anchor_date"] == f"2026-12-{anchor}", "weekly anchor across transition")
    check((info["change_prev"], info["change_1w"], info["change_1m"]) == (prev, weekly, None), "separate deltas")
    check((row["large_specs_change"], row["large_specs_change_1w"]) == (prev, weekly), "index uses same anchors")

ties = [report(end - timedelta(days=d), n) for d, n in [(31, 0), (29, 100), (8, 40), (6, 30), (0, 70)]]
info = cp.readout(cp.build_series(ties, 52), "large_specs")
check((info["weekly_anchor_date"], info["change_1w"]) == ("2026-12-10", 40), "6d beats 8d")
check((info["monthly_anchor_date"], info["change_1m"]) == ("2026-11-17", -30), "29d beats 31d")
exact = ties + [report(end - timedelta(days=32), 100), report(end - timedelta(days=30), 50), report(end - timedelta(days=7), 80)]
info = cp.readout(cp.build_series(exact, 52), "large_specs")
check((info["change_1w"], info["change_1m"]) == (-10, 20), "7d and 30d beat nearby reports")
info = cp.readout(cp.build_series([report(end - timedelta(days=d), d) for d in [36, 24, 9, 5, 0]], 52), "large_specs")
check(all(info[k] is None for k in ("monthly_anchor_date", "change_1m", "weekly_anchor_date", "change_1w")), "no nearby anchor")
first = ci.score_market(market, transition[:1], 52)
check(first["delta_span"] is first["delta_days"] is first["large_specs_change"] is None, "first report has no comparison")
check(ci.score_market(market, [*transition[:2], report(end, 200)], 52)["large_specs_change"] == 0,
      "future high of 200 cannot change Monday's score of 100")
missing = {**transition[-1], "noncomm_positions_long_all": None}
check(ci.score_market(market, transition[:-1] + [missing], 52)["large_specs"] is None, "no stale score for a missing net")


async def extraction():
    check(raw.extract_data is raw.aextract_data and index.extract_data is index.aextract_data, "fetch_data invokes patched extract_data")
    with patch.object(raw, "aextract_data", return_value=history) as fetch, patch.object(markets, "markets_for", return_value=[market]):
        out = await index.fetch_data({"futures_only": False}, None)
        q = fetch.call_args.args[0]
        check(q.limit is None and q.futures_only is False and q.report_type == "legacy", "full history, explicit basis through fetch_data")
        check(out.metadata["basis"] == "combined" and out.result[0].delta_span == "Δ2d", "fetch_data runs full patched index pipeline")
    with patch("openbb_cftc.utils.store.get_response", return_value=history) as cache:
        for code, start, end_d, expected in [
            ("all", None, None, date.today() - timedelta(days=14)),
            ("oil", None, None, date.today() - timedelta(days=14)),
            ("oil", None, date(2025, 6, 15), date(2025, 6, 1)),
            ("oil", end, None, end),
            ("CFTC_067651", None, None, "1995-01-01"),
            ("067651", None, None, "1995-01-01"),
        ]:
            params = {"code": code, "start_date": start, "end_date": end_d, "futures_only": True}
            q = raw.transform_query(params)
            await raw.extract_data(q, None)
            check(f"between '{expected}'" in cache.call_args.args[0] and q.start_date == start, "raw date defaults, end_date anchor, and overrides")


asyncio.run(extraction())
mixed = [dict(scored, market="Stale", report_date="2026-12-14", large_specs_change=100),
         dict(scored, market="Slow", delta_days=5, delta_span="Δ5d", large_specs_change=95),
         dict(scored, market="Fast", large_specs_change=5), dict(scored, market="Next", large_specs_change=-10)]
for futures_only, basis in [(True, "futures_only"), (False, "combined")]:
    for fetcher, data in [(index, mixed), (movers, mixed), (positioning, (market, history))]:
        out = fetcher.transform_data(fetcher.transform_query({"futures_only": futures_only}), data)
        check(out.metadata["report_date"] == "2026-12-16", "newest cycle")
        for record in (out.metadata, out.result[-1].model_dump()):
            check((record["report_family"], record["basis"]) == ("legacy", basis), "basis and family survive validation")
        if fetcher is index:
            check({r["market"] for r in out.metadata["largest_changes"]} == {"Next", "Fast"} and len(out.result) == 4,
                  "index retains the markets and restricts its ranking to the comparable cycle")
        if fetcher is movers:
            check([r.market for r in out.result] == ["Next", "Fast"], "rank comparable markets only")
            check(out.metadata["stale_markets"] == ["Stale"] and out.metadata["cycle_mismatches"] == ["Slow"], "excluded markets disclosed")
            check(out.metadata["cycle_delta_span"] == "Δ2d" and all(r.report_date == end and r.delta_span == "Δ2d" for r in out.result),
                  "movers carry cycle and span")
        if fetcher is positioning:
            check(out.metadata["large_specs"]["change_prev"] == 0, "independent prior score through transform")

for pair in (mixed[1:3], mixed[2:0:-1]):
    out = movers.transform_data(movers.transform_query({}), pair)
    check([r.market for r in out.result] == ["Fast"], "shorter span wins a tied mode regardless of input order")
out = movers.transform_data(movers.transform_query({}), [first])
check(not out.result and out.metadata["cycle_delta_span"] is None, "no cadence without a prior report")

for route, model in [("cot_index", ci.CftcCotIndexData), ("cot_movers", cm.CftcCotMoversData), ("cot_positioning", cp.CftcCotPositioningData)]:
    fields = columns.PATCH_FIELDS[f"cftc_{route}_cftc_obb"]
    check({"basis", "report_family"} <= fields <= model.model_fields.keys(), "registered provider fields")
    check(fields <= columns.UNIT_HEADERS[f"cftc/{route}"].keys(), "registered headers")
check(columns.UNIT_HEADERS["cftc/cot"]["change_in_open_interest_all"] == "OI chg (prev)", "raw prior report")
check(all(columns.UNIT_HEADERS["cftc/cot_index"][f"{g}_change"].endswith("Δprev") for g in ci.TRADER_GROUPS)
      and columns.UNIT_HEADERS["cftc/cot_movers"]["change"] == "Score Δprev", "prior report headers distinguish weekly anchors")
done("test_cot_semiweekly")
