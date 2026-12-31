"""Offline checks for crypto calendar windows and published index return conventions."""

import datetime as dt
from unittest.mock import patch

from _common import check, done

import composite as C
import xwidgets
from composite.core.http import FAILURES, failed_in
from composite.markets.boards import board as price_board
from composite.markets.prices import INDEX_BASIS

# Sunday 31 March 2024 ends 365 daily closes from 2 April 2023 and 90 from 2 January 2024.
# Omit a February close so a fixed row count would reach back a day too far in both windows.
start = dt.date(2023, 4, 1)
prices = {"2023-04-01": 999, "2023-04-02": 10, "2023-04-08": 90, "2023-07-21": 85, "2023-07-22": 80, "2024-01-01": 11,
          "2024-01-02": 30, "2024-02-29": 40, "2024-03-31": 70}
bars = []
for i in range(366):
    day = (start + dt.timedelta(days=i)).isoformat()
    if day != "2024-02-10":
        bars.append((day, prices.get(day, 50)))

for symbol in ("BTC-USD", "ETH-USDT", "BTC-EUR", "BTC-GBP", "ETH-BTC"):
    row = C._quote_row(symbol, symbol, bars)
    check((row["low52"], row["high52"], row["range52"]) == (10, 90, 75), f"{symbol} calendar range")
    check(row["spark"] == [30] + [50] * 56 + [40] + [50] * 30 + [70], f"{symbol} leap day and weekend closes")
    check("note" not in row, f"{symbol} history spans both windows")

for symbol in ("AAPL", "^GSPC", "BTC=F", "EURUSD=X", "^TNX"):
    row = C._quote_row(symbol, symbol, bars)
    check((row["low52"], row["high52"], row["range52"]) == (11, 80, 85.5), f"{symbol} trading range")
    check(row["spark"] == [v for _, v in bars[-63:]], f"{symbol} trading sparkline")

short = C._quote_row("Bitcoin", "BTC-USD", bars[-30:])
check(all(key in short.get("note", "") for key in ("52W", "3M")), "both short windows disclosed")
check(len(short["spark"]) == 30 and short["low52"] == 50, "short history uses only available closes")
partial = C._quote_row("Bitcoin", "BTC-USD", bars[-89:])
check("52W" in partial.get("note", "") and "3M" not in partial["note"], "exact 3M start needs only a 52W warning")
with patch.object(C, "history", return_value={"BTC-USD": bars[-30:]}):
    warning = C.board(symbols="BTC-USD").get("warning", "")
    check(all(key in warning for key in ("BTC-USD", "52W", "3M")), "short history is visible outside the hidden Note column")

for symbol in ("^NDX", "^DJI", "^IXIC", "^RUT", "^MID", "^OMXC25", "^OMXH25"):
    check(INDEX_BASIS.get(symbol) == "price", f"{symbol} has an explicit price basis")
for symbol in ("^GDAXI", "^BVSP", "OBX.OL", "^TA125.TA"):
    check(C.returns_basis([symbol]) == "gross_tr", f"{symbol} embeds gross dividends")
for symbol in ("^GSPC", "^N225", "^FTSE", "^STOXX50E", "^FCHI", "^HSI", "FTSEMIB.MI", "000001.SS"):
    check(C.returns_basis([symbol]) == "price", f"{symbol} excludes dividends")


def history(symbols, start, interval="1d"):
    hist = C.PriceHistory({s: [("2024-01-29", 100), ("2024-02-29", 110)] for s in symbols})
    hist.divs = {s: {"2024-02-29": 5} for s in symbols}
    return hist


with patch.object(C, "history", history), patch.object(C, "moves", history):          # the contract behind a future: test_contracts.py
    custom = C.board(symbols="^GDAXI,^GSPC,^NDX,AAPL")
    check([r.get("basis") for r in custom["results"]] == ["Gross TR", "Price", "Price", "Price"], "custom mixed board labels")
    check("basis" not in C.board(preset="global_indices", symbols="SPY")["results"][0], "custom symbols override preset")
    with patch.object(C, "_meta", return_value={}):
        watch = C.watchlist(symbols="OBX.OL,^NDX,BTC-USD")
        check([r.get("basis") for r in watch["results"]] == ["Gross TR", "Price", "Price"], "mixed watchlist labels")
        check(all(word in watch.get("warning", "") for word in ("Mixed", "BTC-USD", "52W", "3M")), "watchlist combines both warnings")
        mixed = C.watchlist(symbols="^GDAXI,^GSPC,^TNX")
        check([r.get("basis") for r in mixed["results"]] == ["Gross TR", "Price", None], "watchlist yields have no price basis")
    risk = C.board(preset="risk_monitor")
    check([r.get("basis") for r in risk["results"] if r.get("symbol") == "^TNX"] == [None], "risk monitor omits yield basis")
    board = C.board(preset="global_indices")
    rows = {r["symbol"]: r for r in board["results"] if "symbol" in r}
    for s, row in rows.items():
        check(row.get("basis") == ("Gross TR" if s in ("^BVSP", "^GDAXI") else "Price"), f"{s} basis label")
    check("mixed" in board.get("warning", "").lower(), "board warns of mixed bases")
    check(abs(rows["^GDAXI"]["w1"] - 0.10) < 1e-10, "gross index uses published levels without adjustments")
    for view in (C.performance, C.perf_bars):
        chart = view(symbols="^GDAXI,^GSPC", period="1M")
        note = chart["layout"]["annotations"][0]["text"].lower()
        check(all(word in note for word in ("mixed", "price", "gross")), f"{view.__name__} identifies mixed returns")
        check("mixed" in chart.get("warning", "").lower(), f"{view.__name__} warns outside the chart")
        labels = chart["data"][0]["y"] if view is C.perf_bars else [t["name"] for t in chart["data"]]
        check(any(("^GDAXI (TR)" if view is C.perf_bars else "DAX (Germany) (TR)") in label for label in labels) and sum("(TR)" in label for label in labels) == 1,
              f"{view.__name__} marks only the gross return series")
        moves = chart["data"][0]["x"] if view is C.perf_bars else [trace["y"][-1] for trace in chart["data"]]
        check(moves == [10, 10], f"{view.__name__} uses both published levels without dividend adjustments")
    ranked = C.perf_bars(symbols="^GDAXI,^GSPC,^TNX", period="1M")["layout"]
    lines = ranked["annotations"][0]["text"].split("<br>")
    check(lines[-2].startswith("Not ranked (yields; see") and lines[-2].endswith(":") and "^TNX" in lines[-1] and ranked["margin"]["b"] == 26 + 14 * len(lines),
          f"a ranking names the yields it leaves out on a line of their own, with room for every line ({lines})")
    gross = C.board(symbols="^GDAXI,^BVSP")
    check("gross" in gross["convention"].lower() and not gross.get("warning"), "gross-only board")
    check("basis" not in C.board(preset="us_equity")["results"][1], "ordinary boards keep their columns")
    # a future's changes are those of one contract, and the board says so
    said = "price change of today's front-month contract"
    check(C.board(symbols="CL=F,NG=F")["convention"] == "Futures: " + said, "all-futures board")
    both = C.board(symbols="CL=F,^GSPC,^TNX")["convention"]
    check(both == "Price return; futures: " + said, f"futures beside an index keep the index's own convention ({both})")
    check("utures" not in C.board(symbols="^GSPC,AAPL")["convention"] and "convention" not in C.board(symbols="^TNX"), "no futures, no roll note")
    for view in (C.performance, C.perf_bars):
        notes = {p: view(symbols="CL=F,GC=F", period=p)["layout"]["annotations"][0]["text"] for p in ("1D", "1M", *(("5Y",) if view is C.performance else ()))}
        check(notes["1M"] == "Futures: " + said and "jumps" not in notes["1D"] and "jumps" in notes.get("5Y", "jumps"), f"{view.__name__}: whose price it is, beyond one day ({notes})")

with patch.object(C, "history", return_value={"^GSPC": bars}):
    warning = C.board(preset="global_indices").get("warning", "")
    check("mixed" in warning.lower() and "no price" in warning, "mixed basis and missing prices both disclosed")

for wid in ("x_board", "x_watchlist"):
    cols = xwidgets.widgets()[wid]["data"]["table"]["columnsDefs"]
    check(any(c["field"] == "basis" and c["headerName"] == "Basis" and c["hide"] and c["showIfAny"] for c in cols),
          f"{wid} shows the Basis column only when supplied")
# ---- a board asked for while the data service is not there yet: three rows are stored here, five are not. It is not Yahoo that has no price.
today = dt.date.today()
for symbol in ("^VIX", "^VVIX", "^VXN"):
    stored = [((today - dt.timedelta(days=i)).isoformat(), 15.0 + i % 5) for i in range(500, 0, -1)]
    C._sym_hist_save(symbol, "1d", stored[0][0], stored, {})


def unanswered(what, **asked):
    """The board while no history comes. what: "refused" (no service took the question) or "other" (it was asked, and had none)."""
    seen = FAILURES.set({what})
    try:
        with patch.object(C, "_fetch_history", lambda symbols, *_a, **_k: C.PriceHistory({s: [] for s in symbols})):
            return price_board(**asked), None
    except C.CompositeError as e:
        return None, e
    finally:
        FAILURES.reset(seen)


answer, error = unanswered("refused", preset="volatility")
check(answer is None and failed_in(error) == "refused" and "Yahoo" not in str(error), f"the card waits for the service instead of naming Yahoo: {error}")
answer, error = unanswered("other", symbols="^VIX,^VVIX,^VXN,NONE1,NONE2,NONE3,NONE4,NONE5")
check(error is None and "5 of 8 rows have no price from Yahoo Finance" in answer["warning"] and sum(r.get("price") is not None for r in answer["results"]) == 3, f"Yahoo without an answer is still said, beside the stored rows: {error}, {(answer or {}).get('warning')}")

done("test_boards")
