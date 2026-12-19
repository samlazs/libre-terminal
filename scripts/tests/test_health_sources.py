"""Isolated regressions for source and coverage failures in the card sweep."""

import asyncio
import datetime as dt
from unittest.mock import patch

from _common import check, done

import health_check as hc
import policy_path as pp
import run_backend as rb
from dashboards.layouts import DASHBOARDS
from openbb_imf.views import port_watch_charts as charts
from openbb_tmx.models.etf_countries import TmxEtfCountriesFetcher
from openbb_tmx.models.etf_sectors import TmxEtfSectorsFetcher
from openbb_yfinance.utils import helpers as yh
from pandas import DataFrame

# The dashboard keeps its symbol. Only the health request uses a disclosed Canadian probe.
for wid, symbol, sample in (("etf_countries_tmx_obb", "SPY", "XIU"), ("tmx_derivatives_options_covered_calls_tmx_obb", "AAPL", "RY")):
    group = {"name": "Symbol", "paramName": "symbol", "value": symbol}
    item = {"backend": "v5", "widgetId": wid, "groups": ["Symbol"]}
    member = {"b": "v5", "w": wid, "mk": ["ca"], "sym": "tmx"}
    board = {"groups": [group], "tabs": [{"items": [item]}]}
    layout = {"dashboards": [board], "concepts": {"fund": {"members": [member]}}}
    catalog = {"v5": {wid: {"endpoint": "/api/v1/probe", "params": [{"paramName": "symbol"}]}}}
    card = next(hc.cards(layout, catalog, {"v5": "http://localhost"}))
    check(card["url"].endswith("?symbol=" + sample) and sample + ".TO" in card["title"] and group["value"] == symbol,
          "Canadian-only health sample is disclosed, formatted and isolated")
    group["value"] = "BMO.TO"
    check(next(hc.cards(layout, catalog, {"v5": "http://localhost"}))["url"].endswith("?symbol=BMO"), "respect an actual TSX selection")

rb.install_tmx_etf_weights([])
for fetcher, key in ((TmxEtfCountriesFetcher, "country"), (TmxEtfSectorsFetcher, "sector")):
    rows = fetcher.transform_data(None, [{"symbol": "XIU", key: name, "weight": w} for name, w in [("Major", 98.34), ("Other", 0)]])
    check(abs(rows[0].weight - 0.9834) < 1e-10 and rows[1].weight == 0, "zero allocation is a real zero, percent converted once")

rb.install_imf_map_coordinates([])
events = [{"eventname": "Earthquake", "latitude": -8.3101, "longitude": 121.3517, "alertlevel": "RED"},
          {"eventname": "Old", "lat": 0, "long": 0, "alertlevel": "GREEN"},
          {"eventname": "Invalid", "latitude": 95, "longitude": 0}, {"eventname": "Unknown"}]
fig = charts.build_disruptions_map(events)
check([(list(t.lat), list(t.lon)) for t in fig.data] == [([-8.3101], [121.3517]), ([0], [0])], "IMF published coordinates and legacy fields")
check("lat" not in events[0] and not charts.build_disruptions_map(events[2:]).data, "no mutation or invented locations")

check(rb.copper_candidates(dt.date(2026, 12, 19))[:3] == ["HGZ26.CMX", "HGF27.CMX", "HGG27.CMX"], "COMEX months roll over at year end")
asked = []


async def quotes(symbols):
    asked.append(symbols)
    return DataFrame([{"expiration": "2027-03", "price": 5.481, "basis": "previous close"}])


async def history(symbol, date):
    return DataFrame([{"date": date, "price": 3.5}])


with patch.object(yh, "get_futures_curve", history), patch.object(yh, "get_futures_symbols", return_value=[]) as chain:
    rb.install_yfinance_futures_curve_fix([])
    rb.install_futures_curve_fix([])
    with patch.object(yh, "get_futures_quotes", quotes):
        for _ in range(2):
            result = asyncio.run(yh.get_futures_curve("HG"))
            check(result.iloc[0]["price"] == 5.481 and result.attrs["partial_chain"], "bounded copper fallback uses quoted data")
        check(len(asked) == 2 and len(asked[0]) == 13, "partial chain never cached as complete")
        chain.return_value = ["HGH27.CMX"]
        asyncio.run(yh.get_futures_curve("HG"))
        check(asked[-1] == ["HGH27.CMX"], "published chain wins when it recovers")
        check(asyncio.run(yh.get_futures_curve("HG", "2024-10-11")).iloc[0]["date"] == "2024-10-11", "historical requests stay historical")

with patch.object(pp.fred_public, "observations", side_effect=pp.fred_public.FredPublicError("HTTP 403")), \
     patch.object(pp, "_cftc_fixing", return_value=("2026-11-18", 3.61)) as alternate:
    check(pp._fixing_with_src("USD", dt.date(2026, 11, 19)) == ((3.61, "2026-11-18", "EFFR"), True)
          and alternate.call_args.args == ("EFFR",), "public FRED failure falls back to the same overnight index")

settlements = [s for d in DASHBOARDS for t in d["tabs"] for s in t["auto"] if isinstance(s, dict) and s["ep"] == "deribit/market/settlements"]
check(len(settlements) == 1 and "13025" in settlements[0]["manual"], "disabled Deribit calls are disclosed and retryable")
done("test_health_sources")
