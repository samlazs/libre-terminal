"""A future's change is the change of one contract, never the step from one delivery month to the next.

The closes are Yahoo's own answers of the evening of 2026-12-30 (22:30 New York). Expected values worked by hand from the dated contracts:
natural gas Feb 27 2.761 / 2.748 - 1 = +0.473%, where the continuous symbol gave 2.761 / 3.080 - 1 = -10.36% (January expired on the 29th);
platinum Apr 27 1448.4 / 1370.1 - 1 = +5.715%, where the name still said January."""
import datetime as dt
import time
from unittest.mock import patch
from zoneinfo import ZoneInfo

from _common import check, done

import composite as C
from composite.markets import contracts as K

NY = ZoneInfo("America/New_York")
TODAY = dt.date(2026, 12, 30)


def at(day, hour=0, minute=0):
    return int(dt.datetime(*map(int, day.split("-")), hour, minute, tzinfo=NY).timestamp())


def answer(symbol, closes, evening=None):
    ts = [at(d) for d, _ in closes] + ([at("2026-12-30", 22, 4)] if evening else [])
    return {"symbol": symbol, "timestamp": ts, "close": [c for _, c in closes] + ([evening] if evening else [])}


DAYS = ["2025-12-31", "2026-12-23", "2026-12-28", "2026-12-29", "2026-12-30"]
YAHOO = {
    "NG=F": answer("NG=F", list(zip(DAYS, [3.686, 3.543, 2.987, 3.080, 2.748], strict=True)), 2.761),
    "NGF27.NYM": answer("NGF27.NYM", list(zip(DAYS, [4.4, 3.543, 2.987, 3.080, None], strict=True))),
    "NGG27.NYM": answer("NGG27.NYM", list(zip(DAYS, [4.1, 3.181, 2.771, 2.766, 2.748], strict=True)), 2.761),
    "NGH27.NYM": answer("NGH27.NYM", list(zip(DAYS, [3.7, 2.5, 2.2, 2.172, 2.142], strict=True)), 2.133),
    "PL=F": answer("PL=F", list(zip(DAYS[1:], [1343.9, 1367.5, 1391.9, 1379.2], strict=True)), 1448.4),
    "PLF27.NYM": answer("PLF27.NYM", list(zip(DAYS[1:], [1343.4, 1367.0, 1391.4, 1379.2], strict=True)), 1389.2),
    "PLJ27.NYM": answer("PLJ27.NYM", list(zip(DAYS[1:], [1342.9, 1364.9, 1388.6, 1370.1], strict=True)), 1448.4),
    "CC=F": {"symbol": "CC=F", "timestamp": [at("2026-12-30", 13, 29)], "close": [5251.0]},
    "CCH27.NYB": answer("CCH27.NYB", list(zip(DAYS[1:], [5730.0, 5637.0, 5526.0, 5251.0], strict=True))),
    "CCK27.NYB": answer("CCK27.NYB", list(zip(DAYS[1:], [5800.0, 5714.0, 5597.0, 5305.0], strict=True))),
    "CT=F": {"symbol": "CT=F", "timestamp": None, "close": None},                      # ICE opens later: nothing for a while
    "CTH27.NYB": answer("CTH27.NYB", list(zip(DAYS[1:], [89.45, 83.9, 83.03, 84.51], strict=True)), 84.52),
    "CTK27.NYB": answer("CTK27.NYB", list(zip(DAYS[1:], [90.55, 85.1, 84.25, 85.77], strict=True)), 85.79),
}
asked = []


def spark(symbols):
    asked.append(symbols)
    return {s: YAHOO[s] for s in symbols if s in YAHOO}


def near(a, b, tol=5e-6):
    return a is not None and abs(a - b) <= tol


with patch.object(K, "_spark", spark):
    got = K.read(["NG=F", "PL=F", "CC=F", "CT=F"], TODAY)
check(got["NG=F"][:2] == ("NGG27.NYM", "Feb 2027"), f"the front's price is February's, although January's closes stand before it ({got['NG=F'][:2]})")
check(got["PL=F"][:2] == ("PLJ27.NYM", "Apr 2027"), "found by price: Yahoo's own name for it still said January")
check(got["CC=F"].contract == "CCH27.NYB" and len(got["CC=F"].closes) == 4, "a front with a single bar has its contract's history")
check("CT=F" not in got, "an empty front is no contract by itself")
check(got["NG=F"].closes[-2:] == [("2026-12-30", 2.748), ("2026-12-31", 2.761)], "a trade after 18:00 New York is of the next session, beside the day's settlement")
check(all(len(a) <= K.MOST for a in asked) and any("NG=F" in a and "NGG27.NYM" in a for a in asked), "a front and its months are asked in one request of at most twenty")
with patch.object(K, "_spark", spark):
    kept = K.read(["CT=F"], TODAY, known={"CT=F": "CTH27.NYB"})["CT=F"]
check(kept.month == "Mar 2027" and kept.closes[-1] == ("2026-12-31", 84.52), "an empty front keeps the contract it had")

# no month has the price: the price stands alone
odd = dict(YAHOO, **{"NG=F": answer("NG=F", [("2026-12-29", 3.08), ("2026-12-30", 2.9)])})
lost = K.front("NG=F", odd, K.candidates("NG=F", TODAY))
check(lost == (None, None, [("2026-12-30", 2.9)]), "a price that fits no month comes without any earlier close")
same = {"X": answer("X", [("2026-12-29", 5.0), ("2026-12-30", 6.0)]), "A": answer("A", [("2026-12-29", 5.0), ("2026-12-30", 6.0)]), "B": answer("B", [("2026-12-29", 5.5), ("2026-12-30", 6.0)])}
check(K.front("X", same, [("A", "Jan 2027"), ("B", "Feb 2027")]).contract == "A", "two months at one price: the one the front followed the day before")
same["B"] = answer("B", [("2026-12-29", 5.0), ("2026-12-30", 6.0)])
check(K.front("X", same, [("A", "Jan 2027"), ("B", "Feb 2027")]).contract is None, "two months that cannot be told apart: not known")

check([c for c, _ in K.candidates("ES=F", TODAY)] == ["ESZ26.CME", "ESH27.CME", "ESM27.CME"], "quarterly contracts")
check([c for c, _ in K.candidates("BZ=F", TODAY)][:4] == ["BZZ26.NYM", "BZF27.NYM", "BZG27.NYM", "BZH27.NYM"], "Brent's front is months ahead and is among them")
check(K.candidates("QQQQ=F", TODAY) == [] and K.is_future("cl=f") and not K.is_future("CLF"), "an unknown root has no candidates")
check(K.session_day(at("2027-01-01", 19)) == "2027-01-04" and K.session_day(at("2026-12-30", 17, 59)) == "2026-12-30", "a holiday evening belongs to Monday")
check(K.bars(answer("Z", [("2026-12-30", 10.0)]) | {"timestamp": [at("2026-12-30"), at("2026-12-30", 16, 59)], "close": [10.0, 10.4]}) == [("2026-12-30", 10.0)],
      "a late trade does not replace the day's settlement")

# ---- the boards: every change of a future is its own contract's
OTHER = {"^GSPC": [("2025-12-31", 6845.5), ("2026-12-23", 7378.7), ("2026-12-29", 7393.7), ("2026-12-30", 7331.44)]}


def history(symbols, start, interval="1d"):
    check(interval != "1d" or not any(s.endswith("=F") for s in symbols), f"no daily change is counted over a continuous symbol ({symbols})")
    return C.PriceHistory({s: OTHER.get(s, []) for s in symbols})


with patch.object(K, "_spark", spark), patch.object(C, "history", history), patch.object(C, "_today", lambda: TODAY):
    out = C.board(symbols="NG=F,PL=F,^GSPC")
    ng, pl, spx = out["results"]
    check(near(ng["chg_pct"], 0.0047307) and near(ng["chg"], 0.013), f"natural gas: +0.47%, not -10.36% ({ng['chg_pct']})")
    check(near(ng["w1"], 2.761 / 3.181 - 1) and near(ng["ytd"], 2.761 / 4.1 - 1), "a week and the year too: February against February")
    check(near(pl["chg_pct"], 0.0571491) and pl["name"].endswith("Apr 27"), "platinum: +5.71%, and the row names April")
    check(ng["_contract"] == "Feb 2027" and "_contract" not in spx and near(spx["chg_pct"], -0.0084207), "an index is no contract")
    line = C.performance(symbols="NG=F", period="YTD")["data"][0]
    check(near(line["y"][-1] / 100, ng["ytd"]), "the chart of the year ends on the board's figure")
    bars = C.perf_bars(symbols="NG=F,PL=F", period="1D")["data"][0]
    check(sorted(bars["x"]) == [0.47, 5.71], f"the ranking has the board's figures ({bars['x']})")
    n = len(asked)
    C.board(symbols="NG=F,PL=F")
    check(len(asked) == n, "kept for the next card")
    entry = C._sym_hist_load("NG=F@contract", "1d")
    entry["t"] = time.time() - C.HIST_TTL - 5
    with patch.object(C, "background", lambda fn, *a, **k: fn(*a)):
        C.board(symbols="NG=F")
    check(len(asked) == n + 1 and C._sym_hist_load("NG=F@contract", "1d")["t"] > time.time() - 60, "an older copy is shown and refreshed behind it")
with patch.object(K, "_spark", lambda symbols: {s: odd[s] for s in symbols if s in odd}), patch.object(C, "history", history):
    C.reset_runtime_caches()
    C._sym_hist_path("NG=F@contract").unlink(missing_ok=True)
    out = C.board(symbols="NG=F,^GSPC")
    row = out["results"][0]
    check(row["price"] == 2.9 and row["_fmt"]["price"]["suffix"] == " $/MMBtu" and all(row[k] is None for k in ("chg", "chg_pct", "w1", "m1", "ytd", "y1", "low52")),
          "contract not known: the price stands, no change does")
    check("NG=F" in out["warning"] and "delivery months" in out["warning"], f"and the board says why ({out.get('warning')})")


def down(symbols):
    raise C.CompositeError("throttled", kind="rate_limited")


with patch.object(K, "_spark", down), patch.object(C, "history", history):
    C.reset_runtime_caches()
    C._sym_hist_path("PL=F@contract").unlink(missing_ok=True)
    rows = C.board(symbols="PL=F,^GSPC")["results"]
    check(rows[0]["price"] is None and rows[1]["price"] == 7331.44, "futures refused: the other rows stand")
done("test_contracts")
