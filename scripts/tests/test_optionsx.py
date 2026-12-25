"""Offline GEX with hand-priced contracts and two independent option feeds."""

import datetime as dt
from unittest.mock import patch

from _common import check, done

import composite as C
import optionsx as ox
from option_math import quote_time_et

DAY = dt.date(2026, 12, 18)
EXP = "2027-12-18"
QUOTE = "2026-12-18T21:00:00Z"  # 16:00 New York


def contract(root, strike, side, oi, expiry=EXP, **fields):
    code = f"{root}{expiry[2:].replace('-', '')}{side[0].upper()}{int(strike * 1000):08d}"
    return dict(contract_symbol=code, expiration=expiry, option_type=side, open_interest=oi, strike=strike,
                underlying_price=100, implied_volatility=0.20, volume=20, **fields)


def view(primary, nasdaq, symbol="AAPL", provider="yahoo", **params):
    with patch.object(ox, "_chain", return_value=(primary, provider)), patch.object(C, "api", return_value=nasdaq), \
            patch.object(C, "cached", side_effect=lambda key, ttl, run: run()):
        return C.dispatch("gex_strike", {"symbol": symbol, "today": DAY, **params})


# The only compatible fill is the ATM put. The call already has Yahoo OI.
# 1y ATM, d1 = 0.1, gamma = phi(0.1)/20 = 0.01984762737.
# (10,000 - 4,000) * gamma * 100 * 100^2 * 0.01 / 1e6 = +1.19085764 $mn/1%.
chain = [contract("AAPL", 100, "call", 10000), contract("AAPL", 100, "put", None)]
chain += [contract("AAPL", k, "call", 0) for k in range(101, 109)]
chain += [contract("AAPL1", 109, "call", 0), contract("AAPL1", 100, "put", 20000)]
for row in chain:
    row.update(quote_time=QUOTE, last_trade_time="2026-12-18T10:00:00", open_interest_date="2026-12-18")
fills = [contract("AAPL", 100, "put", 4000), contract("AAPL1", 100, "put", 9000),
         contract("AAPL1", 101, "call", 500), contract("AAPL", 102, "call", 0),
         contract("AAPL", 103, "call", 800, open_interest_date="2026-12-17"),
         contract("AAPL", 104, "call", 500), contract("AAPL", 104, "call", 600),
         contract("AAPL", 105, "put", 500), contract("AAPL", 106, "call", 500, expiry="2027-12-17"),
         contract("AAPL", 107, "call", 500, contract_size=10), contract("AAPL", 109, "call", 500)]
for more in ([], [contract("AAPL", 100, "call", 300)]):
    out = view(chain, fills + more)
    check(out["status"] == "fallback" and [s["name"] for s in out["sources"]] == ["Yahoo Finance", "Nasdaq"],
          "a single valid fill suffices even when Yahoo covers as many contracts as Nasdaq")
    check([(r["strike"], r["gex_mn"]) for r in out["results"]] == [(100, 1.191)] and out["summary"]["net_gex_mn"] == 1.2,
          "Yahoo retained with or without a competing quote, adjusted, stale, conflicting and nonstandard OI excluded")
    check(out["summary"]["oi_coverage_pct"] == 20 and out["summary"]["oi_sources"] == {"Yahoo Finance": 1, "Nasdaq": 1},
          "two positive contracts out of ten standard contracts")
    check(all(s in out["convention"] for s in ("20.0%", "Yahoo Finance 1", "Nasdaq 1", "dealer direction assumed")),
          "coverage, sources and dealer assumption visible")
    check(out["as_of"] == QUOTE and chain[1]["open_interest"] is None, "quote supersedes last trade without mutating cache")

no_fill = view(chain, [contract("AAPL", 100, "put", 0), contract("AAPL1", 100, "put", 6000)])
check(no_fill["status"] == "ok" and len(no_fill["sources"]) == 1 and no_fill["summary"]["oi_coverage_pct"] == 10,
      "an explicit Nasdaq zero and an adjusted series cannot trigger attribution or increase coverage")

# At 09:00 ET, an AM root has half an hour left and a PM root seven hours.
# For 1,000 ATM calls, GEX = 10 * phi(0.1 * sqrt(T)) / (20 * sqrt(T)), T in years.
today = DAY.isoformat()
for root in ("SPX", "NDX", "RUT", "VIX", "VIXW", "SPY"):
    raw = contract(root, 100, "call", 1000, today, as_of="2026-12-18T14:00:00Z")
    timed = view([raw], [], root)
    expected = 7.056 if root == "SPY" else 26.403
    check(timed["results"][0]["gex_mn"] == expected, f"{root} settles at its own ET clock")

intraday = [contract("SPY", 100, "call", 1000, today, last_trade_time="2026-12-18T19:30:00+00:00"),
            contract("SPY", 100, "put", 500, today, last_trade_time="2026-12-18T15:00:00-05:00")]
for ordered in (intraday, intraday[::-1]):
    check(view(ordered, [], "SPY")["as_of"] == "2026-12-18T15:00:00-05:00",
          "latest displayed trade uses the instant across offsets regardless of contract order")

mixed = [contract("SPX", 90, "put", 50000, today), contract("SPXW", 100, "call", 1000, today)]
mixed[0]["last_trade_time"] = "2026-12-18T09:00:00"
mixed[1]["last_trade_time"] = "2026-12-18T14:30:00+00:00"
live = view(mixed, [], "^SPX")
check(live["as_of"] == mixed[1]["last_trade_time"] and live["results"][0]["gex_mn"] == 7.323,
      "newest same-day instant anchors the PM weekly even on the SPX underlying")
check(live["summary"]["max_pain"] == 100 and live["summary"]["oi_sources"] == {"Yahoo Finance": 1},
      "settled AM series absent from Max Pain and coverage")
roll = view([contract("SPY", 90, "put", 50000, today, quote_time=QUOTE),
             contract("SPY", 100, "call", 1000, "2027-01-15", quote_time=QUOTE)], [], "SPY")
check(roll["summary"]["expiries"] == ["2027-01-15"] and roll["summary"]["max_pain"] == 100,
      "roll to the next monthly at exactly 16:00 ET")
undated = view([contract("SPY", 100, "call", 1000)], [], "SPY")
check(undated.get("as_of_na") and undated["results"][0]["gex_mn"] == 0.198, "undated historical input uses close without inventing as_of")

# Missing OI is different from a confirmed zero on an inactive series.
small = [contract("SPY", 100, "call", 1000), contract("SPY", 100, "put", None)]
for r in small:
    r.pop("volume")
    r["as_of"] = QUOTE
small_fill = view(small, [contract("SPY", 100, "put", 500, as_of=QUOTE)], "SPY")
check(small_fill["results"][0]["gex_mn"] == 0.099 and small_fill["summary"]["oi_coverage_pct"] == 100,
      "missing OI can be filled even without a volume signal")
for missing in ("", None, "NaT", float("nan")):
    undated_fill = view(small, [contract("SPY", 100, "put", 500, as_of=missing)], "SPY")
    check(ox._oi_date(missing) is None and undated_fill["summary"]["oi_coverage_pct"] == 100,
          f"missing Nasdaq vintage {missing!r} cannot create a spurious date mismatch")
anonymous = dict(contract("SPY", 100, "put", 500), contract_symbol=None)
for suspect in ([anonymous, contract("SPY1", 100, "put", 800)], [dict(anonymous, underlying_symbol="AAPL")],
                [dict(anonymous, as_of="2026-12-17")], [dict(anonymous, contract_symbol="SPY271217P00100000")]):
    rejected = view(small, suspect, "SPY")
    check(rejected["status"] == "ok" and rejected["summary"]["oi_coverage_pct"] == 50,
          "no ambiguous, wrong-underlying or mismatched-date fill")


def substitute(*args, _headers_out, **kwargs):
    _headers_out.update({"x-terminal-source": "Yahoo Finance", "x-terminal-fallback": "Cboe blocked; Yahoo 2026-12-18 15:00 ET, IV calculated from mids"})
    return [contract("SPY", 100, "call", 1000, today)]


with patch.object(C, "api", side_effect=substitute), patch.object(C, "cached", side_effect=lambda key, ttl, run: run()):
    header = C.dispatch("gex_strike", {"symbol": "SPY", "today": DAY})
    check(header["as_of"] == "2026-12-18 15:00" and header["results"][0]["gex_mn"] == 18.669,
          "Yahoo substitute uses the quote clock in its response header, one hour to settlement")

for root, after in (("SPX", "14:31"), ("NDX", "14:31"), ("RUT", "14:31"), ("VIX", "14:31"), ("SPY", "21:01")):
    later = f"2026-12-18T{after}:00Z"
    rolled = view([contract(root, 90, "put", 20, today, last_trade_time="2026-12-18T14:00:00Z"),
                   contract(root, 100, "call", 10, "2027-01-15", last_trade_time=later)], [], root)
    check(rolled["summary"]["expiries"] == ["2027-01-15"] and rolled["as_of"] == later,
          f"{root} rolls on a newer trade outside the quiet front month")

for ticker in ("BRK-B", "BRK.B"):
    parsed = ox._rows([contract("BRKB", 100, "call", 100, underlying_symbol="BRK-B"),
                       contract("BRKB1", 105, "put", 500)], "yahoo", ticker)
    check([r["root"] for r in parsed] == ["BRKB"], f"{ticker} admits only the standard OCC root")

evening = view(small, [contract("SPY", 100, "put", 500, as_of="2026-12-19T01:00:00Z")], "SPY")
check(evening["summary"]["oi_coverage_pct"] == 100, "UTC evening fill matches the prior New York date")
padded = view([contract("SPY", 90, "put", 20, today, quoted_at=" 2026-12-18 "),
               contract("SPY", 100, "call", 10, "2027-01-15", quoted_at=" 2026-12-18 ")], [], "SPY")
check(padded["summary"]["expiries"] == ["2027-01-15"], "padded session dates denote the close")

check(quote_time_et("2026-03-08 02:15").isoformat() == "2026-03-08T03:00:00-04:00", "shift DST gap forward")
check(quote_time_et("2026-11-01 01:15").isoformat() == "2026-11-01T01:15:00-04:00", "choose first DST fold")

# Row-0 invalid underlying_price (0, NaN, bool, negative) must not abort the chain when later rows have a valid spot.
for bad_spot in (0, float("nan"), True, -5.0):
    dirty = [dict(contract("SPY", 100, "call", 1000), underlying_price=bad_spot),
             contract("SPY", 100, "put", 500)]
    out_spot = view(dirty, [], "SPY")
    check(out_spot["results"] and out_spot["summary"]["spot"] == 100.0, f"skip invalid row-0 spot {bad_spot!r}")

done("test_optionsx")
