"""Dated Market Scatter through dispatch, with local closes and Yahoo key statistics supplied offline."""

from datetime import date
from unittest.mock import patch

from _common import check, check_as_of, covered, done, refused

import composite as C
import xwidgets

FIELDS = ("symbol", "name", "sector", "currency", "as_of", "price_return", "pe", "fwd_pe", "ev_ebitda",
          "rev_growth", "op_margin", "net_margin", "roe", "mcap_usd", "note")
bars = {
    "A": [("2026-03-30", 100), ("2026-06-30", 110)],
    "B": [("2026-03-30", 100), ("2026-06-30", 130)],
    "C": [("2026-04-01", 100), ("2026-07-01", 180)],
    "SHEL.L": [("2025-07-10", 200), ("2026-07-10", 180)],
    "BP.L": [("2025-07-09", 400), ("2026-07-09", 500)],
    "BANK.L": [("2025-07-10", 100), ("2026-07-10", 170)],
    "OLD.L": [("2025-06-02", 100), ("2026-06-02", 210)],
    "GBPUSD=X": [("2026-07-10", 1.25)],
}
pe = {"A": 20, "B": 40, "C": None}


def metrics(base, path, **params):
    assert path == "equity/fundamental/metrics"
    return [dict(symbol=s, currency="GBP" if s.endswith(".L") else "USD", pe_ratio=pe.get(s, 15),
                 forward_pe=14, market_cap=None if s == "BP.L" else 2e9, enterprise_value=2.4e9,
                 enterprise_to_ebitda=10 if s == "SHEL.L" else 20, operating_margin=0.15)
            for s in params["symbol"].split(",")]


def profiles(syms):
    return {s: {"sector": "Financials" if s in ("BANK.L", "B") else "Energy",
                "industry": "Banks - Diversified" if s == "BANK.L" else "Oil & Gas"} for s in syms}


def meta(syms):
    return {s: {"name": s + " Company", "currency": "GBp" if s.endswith(".L") else "USD",
                "type": "etf" if s == "SPY" else "equity"} for s in syms}


def history(syms, start):
    return C.PriceHistory({s: bars.get(s, []) for s in syms})


for bad in ("A", "a,A", ",".join(f"S{i}" for i in range(21)), "A,B,^GSPC", "A,GBPUSD=X", "A,BTC-USD", "A,B,?"):
    refused("market_scatter", {"symbols": bad}, "input")

with patch.multiple(C, api=metrics, history=history, _profiles=profiles, _meta=meta), patch.dict(C._METRICS, clear=True):
    refused("market_scatter", {"symbols": "A,SPY"}, "input")
    us = C.dispatch("market_scatter", {"symbols": "a,B,C,A", "y": "pe"})
    covered("market_scatter", "us", us)
    check_as_of("market_scatter", us, "2026-06-30", "newer unplotted price does not date the chart")
    check([r["price_return"] for r in us["results"]] == [0.10, 0.30, 0.80], "local price returns as fractions")
    check(us["median_x"] == 0.20 and us["median_y"] == 30.0, "only the two paired observations set both medians")
    check("P/E" in us["results"][2]["note"] and us["results"][2]["pe"] is None, "missing P/E explained")
    check(us["layout"]["meta"] == {"clickParam": "__open"} and
          sorted(p[0] for trace in us["data"] for p in trace["customdata"]) == ["A", "B"], "open plotted tickers only")
    vx, hy = us["layout"]["shapes"]
    check(vx["x0"] == vx["x1"] == 0.20 and hy["y0"] == hy["y1"] == 30 and
          vx["line"]["dash"] == hy["line"]["dash"] == "dash", "both median rules in axis units")
    check(len({t["marker"]["color"] for t in us["data"]}) == 2 and
          len({t["marker"]["sizeref"] for t in us["data"]}) == 1, "different sectors share a cap scale")

    with patch.object(C, "_today", return_value=date(2026, 7, 10)):
        uk = C.dispatch("market_scatter", {"symbols": "SHEL.L,BP.L,BANK.L,OLD.L,NONE.L", "x": "y1", "y": "ev_ebitda"})
    covered("market_scatter", "gbp", uk)
    check_as_of("market_scatter", uk, "2026-07-10")
    shell, bp, bank, old, missing = uk["results"]
    check(shell["currency"] == "GBp" and shell["mcap_usd"] == 2.5, "GBP 2bn at 1.25 converts to USD 2.5bn")
    check(bank["ev_ebitda"] is None and "bank" in bank["note"], "bank EV exclusion retained")
    check(old["as_of"] == "2026-06-02" and "stale" in old["note"] and old["price_return"] is None, "stale bar identified")
    check(missing["as_of"] is None and "missing prices" in missing["note"], "missing price explained")
    check(uk["median_x"] == 0.075 and uk["median_y"] == 15, "only Shell and BP set UK medians")
    solid, hollow = uk["data"]
    check(solid["text"] == ["SHEL.L"] and solid["marker"]["size"] == [2.5] and solid["marker"]["sizemode"] == "area",
          "bubble area uses USD billions")
    check(hollow["text"] == ["BP.L"] and hollow["marker"]["symbol"] == "circle-open" and
          bp["mcap_usd"] is None and "hollow" in bp["note"], "missing cap gets an open circle and explanation")
    check(all(tuple(r) == FIELDS for r in us["results"] + uk["results"]), "fixed schema across metrics and missing data")
    # YTD starts at the previous year-end, 1M at the close one month before the latest bar.
    with patch.dict(bars, {s: [("2025-12-31", 50), ("2026-05-29", 80), ("2026-06-30", 100)] for s in ("A", "B")}):
        for x, expected in (("ytd", 1.0), ("m1", 0.25)):
            margin = C.dispatch("market_scatter", {"symbols": "A,B", "x": x, "y": "op_margin"})
            check(margin["median_x"] == expected and margin["median_y"] == 0.15, f"{x} price return vs operating margin")
            check(margin["layout"]["yaxis"]["tickformat"] == ".1%", "margin plotted as a percentage")
    try:
        C.dispatch("market_scatter", {"symbols": "A,C", "y": "pe"})
    except C.CompositeError as exc:
        check(exc.kind == "not_covered", "an informative error with fewer than two pairs")
    else:
        check(False, "one plotted pair is insufficient")

cols = xwidgets.widgets()["x_market_scatter"]["data"]["table"]["columnsDefs"]
check(tuple(c["field"] for c in cols) == FIELDS, "widget and response have the same columns")
done("market_scatter")
