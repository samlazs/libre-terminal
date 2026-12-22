"""Annualized FX forward carry (terminal/composite/markets/fx_carry.py), offline: forward prints in the shape the backend sends,
flat 5-minute prices, and carries worked out by hand."""

import datetime as dt
from unittest.mock import patch

from _common import check, check_as_of, done, refused

import composite as c
import xwidgets
from composite.markets import fx_carry as F
from dashboards import layouts

TODAY = "2026-12-22"
PRICES = {"EURUSD=X": 1.0700, "GBPUSD=X": 1.2770, "JPY=X": 162.0, "MXN=X": 20.0, "CAD=X": 1.44, "CHF=X": 0.87, "AUDUSD=X": 0.65, "NZDUSD=X": 0.54}
DUE = "2027-03-18"          # 90 days from 18 December 2026, spot date of a trade of the 16th


def trade(ccy, rate, due=DUE, at="2026-12-16T15:00:30Z", usd=1_000_000.0, flip=False, **over):
    """One print. rate is in the pair's own quote; flip reports it, and the legs, the other way round."""
    own = usd / rate if F.CCYS[ccy].direct else usd * rate
    legs = [(own, ccy), (usd, "USD")][:: -1 if flip else 1]
    return dict({"product_type": "Forward", "action_type": "NEWT", "event_type": "TRAD", "execution_timestamp": at, "expiration_date": due, "exchange_rate": 1 / rate if flip else rate,
                 "notional_1": legs[0][0], "notional_currency_1": legs[0][1], "notional_2": legs[1][0], "notional_currency_2": legs[1][1]}, **over)


def spots(ccy, *rates):
    return [trade(ccy, r, due="2026-12-18") for r in rates]


def three(ccy, *rates, **kw):
    return [trade(ccy, r, **kw) for r in rates]


EUR = spots("EUR", 1.0689, 1.0690, 1.0691) + three("EUR", 1.0730, 1.0731, 1.0735)
GBP = spots("GBP", 1.2769, 1.2770, 1.2771) + three("GBP", 1.2775, 1.2776, 1.2777)
JPY = spots("JPY", 161.99, 162.0, 162.01) + three("JPY", 160.7, 160.8, 160.9, flip=True)
SWAPS = {"USD": 4.345, "EUR": 2.717, "JPY": 1.497}


def swap(rate, day="2026-12-21", tenor="3M"):
    return {"tenor": tenor, "rate": rate, "as_of_date": day}


def ask(files, tenor="3M", today=TODAY, swaps=None, bars=None, step=300, **params):
    """files: {day: rows, or the error that day raises}; a day not given has no file. swaps: {currency: rows or error}."""
    c.reset_runtime_caches()
    swaps = {k: [swap(v)] for k, v in SWAPS.items()} if swaps is None else swaps

    def api(base, path, **q):
        if path == "cftc/fx_forward_trades":
            check(q["action_type"] == "NEWT" and q["product_type"] == "Forward", "new deliverable forwards only")
            got = files.get(q["date"], c.CompositeError(f"No PPD file published for CFTC/FX on {q['date']}."))
        else:
            got = swaps.get(q["currency"], [])
        if isinstance(got, Exception):
            raise got
        return got

    def fetch(url, **kw):
        sym = url.split("/chart/")[1].split("?")[0]
        got = (bars or {}).get(sym)
        if isinstance(got, Exception):
            raise got
        lo = int(url.split("period1=")[1].split("&")[0])
        times = list(range(lo, lo + 8 * 86400, step))
        return {"chart": {"result": [{"timestamp": times, "indicators": {"quote": [{"close": [got or PRICES[sym]] * len(times)}]}}]}}
    with patch.object(c, "api", side_effect=api), patch.object(c, "fetch", side_effect=fetch):
        out = c.dispatch("fx_carry", dict(params, tenor=tenor, today=today))
    return out, {r["currency"]: r for r in out["results"]}


# ================================================================ the formula
check(round(F.carry_pct(1.0690, 1.0731, 90, "EUR"), 4) == -1.5283, "EUR/USD, dollars per euro, ACT/360: -(1.0731 - 1.0690) / 1.0731 x 360 / 90")
check(round(F.carry_pct(162.0, 160.8, 90, "JPY"), 4) == -2.9851, "USD/JPY, yen per dollar, ACT/360: +(160.8 - 162) / 160.8 x 360 / 90")
check(round(F.carry_pct(1.2770, 1.2776, 90, "GBP"), 4) == -0.1905, "GBP/USD, dollars per pound, ACT/365: -(1.2776 - 1.2770) / 1.2776 x 365 / 90")
check(F.carry_pct(20.0, 20.1, 90, "MXN") > 0 and F.carry_pct(0.65, 0.649, 90, "AUD") > 0, "a currency cheaper forward than spot earns, either way it is quoted")
check({k: v.basis for k, v in F.CCYS.items()} == {"EUR": 360, "JPY": 360, "CHF": 360, "MXN": 360, "GBP": 365, "CAD": 365, "AUD": 365, "NZD": 365}, "day counts")


def settles(text, lag=2, **kw):
    return F.spot_date(dt.datetime.fromisoformat(text + "+00:00"), lag, **kw).isoformat()


check(settles("2026-12-16T15:00") == "2026-12-18" and settles("2026-12-17T15:00") == "2026-12-21" and settles("2026-12-17T15:00", 1) == "2026-12-18", "two weekdays, one for USD/CAD")
check(settles("2026-12-23T15:00") == "2026-12-28" and settles("2026-12-30T15:00") == "2027-01-04", "over Christmas Day and New Year's Day")
check(settles("2026-11-24T15:00") == "2026-11-27" and settles("2026-11-25T15:00") == "2026-11-27" and settles("2026-11-25T15:00", 1) == "2026-11-27",
      "Thanksgiving counts on the way to spot, but spot never settles on it")
check(settles("2027-01-15T15:00") == "2027-01-19" and settles("2027-01-15T15:00", us_days=False) == "2027-01-20" and not F.CCYS["MXN"].us_days
      and all(v.us_days for k, v in F.CCYS.items() if k != "MXN"), "a U.S. holiday the day after the trade (18 January) moves the peso's spot date, and no other's")
closed = [d for d in (dt.date(2026, 1, 1) + dt.timedelta(days=i) for i in range(730)) if d.weekday() < 5 and F.us_holiday(d)]
check([d.isoformat()[5:] for d in closed] == ["01-01", "01-19", "02-16", "05-25", "06-19", "09-07", "10-12", "11-11", "11-26", "12-25",
                                              "01-01", "01-18", "02-15", "05-31", "07-05", "09-06", "10-11", "11-11", "11-25"],
      f"the Federal Reserve's holidays of 2026 and 2027: a Saturday one is not moved, a Sunday one is kept on Monday ({closed})")
check(settles("2026-12-16T21:59") == "2026-12-18" and settles("2026-12-16T22:00") == "2026-12-21", "17:00 in New York ends the day")
check(settles("2026-12-20T23:30") == settles("2026-12-18T23:30") == settles("2026-12-21T15:00") == "2026-12-23", "Friday night and Sunday evening are Monday's trades")

# ================================================================ the table
out, by = ask({"2026-12-16": EUR + GBP + JPY})
check_as_of("fx_carry", out, "2026-12-16", "trades of the 16th")
e, j, g = by["EUR"], by["JPY"], by["GBP"]
check(e["carry"] == -1.53 and e["spot"] == 1.069 and e["forward"] == 1.0731 and e["days"] == 90 and e["trades"] == 3 and e["basis"] == "ACT/360",
      f"the median trade; spot is the price (1.0700) moved to the repository's own spot trades (1.0690) ({e})")
check(j["carry"] == -2.99 and j["spot"] == 162.0 and j["forward"] == 160.8 and j["pair"] == "USD/JPY", f"yen per dollar, though reported as dollars per yen ({j})")
check(g["carry"] == -0.19 and g["basis"] == "ACT/365F" and g["pair"] == "GBP/USD", f"sterling's year is 365 days ({g})")
# parity from 4.345% and 2.717%, both ACT/360: 1 - 1.0067925 / 1.0108625 = 0.402626%, x 4 = -1.6105; yen 1.497% ACT/365: -2.8579
check(e["ois_carry"] == -1.61 and e["gap_bp"] == 8 and j["ois_carry"] == -2.86 and j["gap_bp"] == -13, f"OIS-implied carry and the gap ({e} {j})")
check("ois_carry" not in g and any("No 3M overnight index swap since 2026-12-15 for: GBP." in n for n in out["notes"]), "no swap of the term: blank and said")
check(any("No usable trade from the repository for 2026-12-15, 2026-12-17, 2026-12-18, 2026-12-21:" in n for n in out["notes"]), "days without a file are named")
check([r["currency"] for r in out["results"]][:3] == ["GBP", "EUR", "JPY"] and len(out["results"]) == 8 and "carry" not in by["CHF"] and by["CHF"].get("trades") is None, "highest first, blank rows last")
check(out["status"] == "ok" and [s["name"] for s in out["sources"]] == ["CFTC", "Yahoo Finance", "CFTC"], "days without a file are no failure")

near = spots("MXN", 19.99, 20.0, 20.01)
split = three("MXN", 20.1, 20.1, 20.1) + three("MXN", 20.12)
out, by = ask({"2026-12-21": EUR[:3] + three("EUR", 1.0730, 1.0731, 1.0735, at="2026-12-21T09:00:00Z"), "2026-12-16": near + split})
check_as_of("fx_carry", out, "2026-12-21", "trades of the 21st")
check(by["MXN"]["trades"] == 2 and "carry" not in by["MXN"] and any("MXN (2)" in n for n in out["notes"]), "an order split over three accounts is one trade; two trades are too few")
check(by["EUR"]["days"] == 85 and by["EUR"]["trade_date"] == "2026-12-21", "days run from each trade's own spot date (23 December)")
out, by = ask({"2026-12-16": EUR, "2026-12-17": [trade("EUR", 1.0731, usd=50_000.0)]})
check(any("No usable trade" in n and "2026-12-17" in n for n in out["notes"]), "a file with nothing usable is not told as a day without a file")
for what, answer in (("no file", c.CompositeError("No PPD file published")), ("an empty file", [])):
    c.reset_runtime_caches()
    with patch.object(c, "api", side_effect=[answer, EUR]) as api, patch.object(c, "PARTIAL_HOLD", 0):
        check(F._day("2026-12-21") == {} and set(F._day("2026-12-21")) == {"EUR"} and api.call_count == 2, f"{what} is held only briefly, not three hours")
out, by = ask({"2026-12-16": EUR, "2026-12-17": EUR[3:] + three("EUR", 1.0732)})
check(by["EUR"]["trades"] == 4, "a trade in two days' files is one trade")
CHF = spots("CHF", 0.8699, 0.87, 0.8701) + three("CHF", 0.8605, 0.8606, 0.8607)
AUD = spots("AUD", 0.6499, 0.65, 0.6501) + three("AUD", 0.6494, 0.6495, 0.6496)
out, by = ask({"2026-12-16": CHF + AUD + spots("MXN", 19.99, 20.0, 20.01) + three("MXN", 20.1, 20.11, 20.12)},
              swaps={"USD": [swap(4.345)], "CHF": [swap(-0.045)], "MXN": [swap(6.29)]})
# both ACT/360: 1 - 1.0108625 / 0.9998875 = -1.097623%, x 4; and 1 - 1.0108625 / 1.015725 = 0.478722%, x 4
check(by["CHF"]["ois_carry"] == -4.39 and by["MXN"]["ois_carry"] == 1.91, f"francs and pesos have swaps too ({by['CHF']} {by['MXN']})")
check(any("No overnight index swap curve is available here for: AUD." in n for n in out["notes"]) and not any("index swap since" in n for n in out["notes"]), "no curve at all is said apart")
out, by = ask({"2026-12-16": EUR}, swaps={"EUR": [swap(2.717)]})
check("ois_carry" not in by["EUR"] and any("for: USD." in n and "Without a dollar swap" in n for n in out["notes"]), "no dollar swap")
out, by = ask({"2026-12-16": EUR + spots("CAD", 1.44, 1.4401) + three("CAD", 1.433, 1.4331, 1.4332)})
check("carry" not in by["CAD"] and any("to place spot: " in n and "CAD" in n for n in out["notes"]), "no spot-dated trades: spot cannot be placed, blank")

odd = [trade("EUR", 0.9700), trade("EUR", 1.0731, usd=50_000.0), trade("EUR", 1.0732, product_type="FX Swap"), trade("EUR", 1.0733, action_type="TERM"),
       trade("EUR", 1.0734, event_type="COMP"), trade("EUR", 1.0736, exchange_rate=1.2), trade("EUR", 1.0737, notional_2=None), trade("EUR", 1.0738, exchange_rate=None),
       trade("EUR", 1.0739, due="soon"), trade("EUR", 1.0740, at=""), trade("EUR", 1.0741, notional_currency_2="GBP"), trade("EUR", 1.0742, due="2027-06-18")]
out, by = ask({"2026-12-16": EUR + odd})
check(by["EUR"]["trades"] == 3 and by["EUR"]["carry"] == -1.53, f"off-market, retail, swap, cancelled, unreadable and other-term prints are left out ({by['EUR']})")
month = three("EUR", 1.0702, 1.0703, 1.0704, due="2027-01-18")
out, by = ask({"2026-12-16": EUR + month}, tenor="1m")
check(by["EUR"]["days"] == 31 and by["EUR"]["carry"] == -1.41 and "ois_carry" not in by["EUR"], f"1M: -(1.0703 - 1.0690) / 1.0703 x 360 / 31; a 3M swap does not stand in ({by['EUR']})")
out, by = ask({"2026-12-16": EUR}, swaps={"USD": [swap(4.345)], "EUR": [swap(2.717, day="2026-12-10")]})
check("ois_carry" not in by["EUR"], "a swap older than the trades is not used")
check([d for d in F._weekdays(dt.date(2026, 12, 22))] == ["2026-12-21", "2026-12-18", "2026-12-17", "2026-12-16", "2026-12-15"], "five weekdays before today")

# ================================================================ failures
slow = c.CompositeError("slow", kind="timeout")
out, by = ask({"2026-12-16": EUR, "2026-12-17": slow}, swaps={"USD": slow, "EUR": [swap(2.717)]})
check(out["status"] == "partial" and by["EUR"]["carry"] == -1.53 and "ois_carry" not in by["EUR"], "a day or a curve not answering: partial, the rest stands")
check(not any("index swap since" in n or ("No usable trade" in n and "2026-12-17" in n) for n in out["notes"]), "a request that failed is not told as no swap, or no file")
out, by = ask({"2026-12-16": EUR + JPY}, bars={"JPY=X": slow})
check(out["status"] == "partial" and "carry" not in by["JPY"] and by["EUR"]["carry"] == -1.53, "no spot for one currency: that row is blank")
for what, kw, kind in (("every day failing", {"files": {d: slow for d in F._weekdays(dt.date(2026, 12, 22))}}, "timeout"), ("every spot failing", {"files": {"2026-12-16": EUR}, "bars": dict.fromkeys(PRICES, slow)}, "timeout"),
                       ("no file at all", {"files": {}}, "not_covered"),
                       ("no file at all, a spot failing", {"files": {}, "bars": {"JPY=X": slow}}, "not_covered"), ("too few trades anywhere", {"files": {"2026-12-16": EUR[:4]}}, "not_covered"),
                       ("too few trades, a day failing", {"files": {"2026-12-16": EUR[:4], "2026-12-17": slow}}, "timeout"),
                       ("too few trades, a spot failing", {"files": {"2026-12-16": EUR[:4] + JPY}, "bars": {"JPY=X": slow}}, "timeout")):
    try:
        ask(**kw)
        check(False, f"{what} must fail")
    except c.CompositeError as e:
        check(e.kind == kind, f"{what}: {kind} ({e.kind}: {e})")
check(F.priced([["2026-12-16T15:20:00+00:00", DUE, 1.07]], ([int(dt.datetime(2026, 12, 16, 15, tzinfo=dt.timezone.utc).timestamp())], [1.07]), "EUR") == ([], 0), "a trade 20 minutes after the last price is not priced")
refused("fx_carry", {"tenor": "6M"}, "input")

# ================================================================ wiring
card = xwidgets.widgets()["x_fx_carry"]
check(card["endpoint"] == "/x/fx_carry", "the card")
auto = next(t for d in layouts.DASHBOARDS for t in d["tabs"] if t["name"] == "Forwards, Vol & Positioning")["auto"]
check(auto[-1]["ep"] == "x:fx_carry", "last on Currencies > Forwards, Vol & Positioning, so no card id moves")
done("test_fx_carry")
