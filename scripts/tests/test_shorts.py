"""Settlement snapshots from FINRA and SEC. All fixtures are local and figures hand-computed."""

import io
import zipfile
from unittest.mock import patch

from _common import check, check_as_of, done, refused
from _fixtures import serve

import composite as C
from composite.equity import sec_events

SI = "short_interest_chart"
FTD = "sec_ftd"


def position(day, current, previous, days):
    return dict(symbolCode="JPM", settlementDate=day, currentShortPositionQuantity=current,
                previousShortPositionQuantity=previous, daysToCoverQuantity=days)


positions = [position("2026-10-30", 80, 100, 1.25), position("2026-11-13", 100, 80, 2.5),
             position("2026-10-15", 100, 0, None), position("invalid", 5, 2, 1),
             dict(position("2026-11-30", 999, 100, 3), symbolCode="OTHER")]
with serve({"consolidatedShortInterest": positions}):
    si = C.dispatch(SI, {"symbol": "jpm"})
check_as_of("short_interest_chart", si, "2026-11-13")
check([r["shares"] for r in si["results"]] == [100, 80, 100], "only JPM positions, most recent settlement first")
check([r["change_pct"] for r in si["results"]] == [25, -20, None], "20/80, -20/100, no percent from zero")
check([r["days_to_cover"] for r in si["results"]] == [2.5, 1.25, None], "reported days to cover")
check(si["data"][0]["x"] == ["2026-10-15", "2026-10-30", "2026-11-13"]
      and si["data"][0]["y"] == [100, 80, 100] and si["data"][1]["y"] == [None, 1.25, 2.5]
      and si["data"][1]["yaxis"] == "y2", "shares and days use separate axes, oldest first")
check("Reg SHO" in si["convention"] and "twice" in si["convention"], "interest distinguished from volume")

revised = dict(position("2026-11-30", 60, 40, 1.5), symbolCode="BRKB", revisionFlag="Y")
with serve({"consolidatedShortInterest": [revised, dict(revised, revisionFlag=None, currentShortPositionQuantity=50)]}):
    cls = C.dispatch(SI, {"symbol": "BRK-B"})
check_as_of("short_interest_chart", cls, "2026-11-30", "share class")
check(len(cls["results"]) == 1 and cls["results"][0]["change_pct"] == 50, "prefer revised settlement to original")


def archive(*rows):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("cnsfails.txt", "SETTLEMENT DATE|CUSIP|SYMBOL|QUANTITY (FAILS)|DESCRIPTION|PRICE\n"
                   + "\n".join(rows) + "\nTrailer total quantity of shares 999\n")
    return buf.getvalue()


page = "".join(f'<a href="/files/data/fails-deliver-data/cnsfails{half}.zip">data</a>'
               for half in ("202609b", "202610b", "202611a", "202610a", "202611b", "202611a"))
files = {"fails-deliver-data$": page,
         "202611b.zip": archive("20261117|123|SPY|4|Fund|7.25", "20261116|123|SPY|10|Fund|6.50",
                                 "20261119|456|AAPL|800|Apple|100", "20261118|123|SPY|bad|Fund|30"),
         "202611a.zip": archive("20261103|123|SPY|12|Fund|."),
         "202610b.zip": archive("20261016|456|AAPL|7|Apple|10"),
         "202610a.zip": archive("20261001|123|SPY|15|Fund|2.01")}
with serve(files) as hits, patch.object(C, "fetch", wraps=C.fetch) as fetch:
    ftd = C.dispatch(FTD, {"symbol": "SPY"})
    apple = C.dispatch(FTD, {"symbol": "AAPL"})
    check(hits.calls == 5, "one index and four distinct latest files shared across symbols")
    check(all(c.kwargs.get("provider") == sec_events.PROVIDER for c in fetch.call_args_list),
          "SEC requests share EDGAR pacing and declared user agent")
check_as_of("sec_ftd", ftd, "2026-11-17")
check_as_of("sec_ftd", apple, "2026-11-19", "latest settlement specific to AAPL")
check([r["shares"] for r in ftd["results"]] == [4, 10, 12, 15], "outstanding shares, never summed across dates")
check([r["notional_usd"] for r in ftd["results"]] == [29, 65, None, 30.15], "daily quantity times price or blank")
check(ftd["data"][0]["y"] == [15, 12, 10, 4] and ftd["data"][1]["y"] == [30.15, None, 65, 29],
      "chronological shares and dollar values")
check([r["shares"] for r in apple["results"]] == [800, 7], "other tickers use their own balances")
check("cumulative" in ftd["convention"] and "15–30" in ftd["convention"], "balance and publication lag stated")
cached = [p for p in C.CACHE_DIR.rglob("*") if p.is_file()]
check(0 < sum(p.stat().st_size for p in cached) < 5_000_000 and all(p.suffix == ".json" and
      b"PK\x03\x04" not in p.read_bytes() for p in cached), "compact parsed cache only, no ZIPs")
C.reset_runtime_caches()
with serve({}) as offline:
    replay = C.dispatch(FTD, {"symbol": "SPY"})
    check(offline.calls == 0 and replay["results"] == ftd["results"], "parsed disk index survives a cold lookup")
for view, out in ((SI, si), (FTD, ftd)):
    check(out["sources"] == C.static_sources(view) and out["units"], f"{view} states sources and units")
refused("short_interest_chart", {"symbol": "SAP.DE"}, "not_covered")
refused("sec_ftd", {"symbol": "SAP.DE"}, "not_covered")
done("test_shorts")
