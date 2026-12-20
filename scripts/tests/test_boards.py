"""Offline checks for crypto calendar windows and published index return conventions."""

import datetime as dt
from unittest.mock import patch

from _common import check, done

import composite as C
import xwidgets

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

for symbol in ("^GDAXI", "^BVSP"):
    check(C.returns_basis([symbol]) == "gross_tr", f"{symbol} embeds gross dividends")
for symbol in ("^GSPC", "^N225", "^FTSE", "^STOXX50E", "^FCHI", "^HSI", "FTSEMIB.MI", "000001.SS"):
    check(C.returns_basis([symbol]) == "price", f"{symbol} excludes dividends")


def history(symbols, start, interval="1d"):
    hist = C.PriceHistory({s: [("2024-01-29", 100), ("2024-02-29", 110)] for s in symbols})
    hist.divs = {s: {"2024-02-29": 5} for s in symbols}
    return hist


with patch.object(C, "history", history):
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
        moves = chart["data"][0]["x"] if view is C.perf_bars else [trace["y"][-1] for trace in chart["data"]]
        check(moves == [10, 10], f"{view.__name__} uses both published levels without dividend adjustments")
    gross = C.board(symbols="^GDAXI,^BVSP")
    check("gross" in gross["convention"].lower() and not gross.get("warning"), "gross-only board")
    check("basis" not in C.board(preset="us_equity")["results"][1], "ordinary boards keep their columns")

with patch.object(C, "history", return_value={"^GSPC": bars}):
    warning = C.board(preset="global_indices").get("warning", "")
    check("mixed" in warning.lower() and "no price" in warning, "mixed basis and missing prices both disclosed")

cols = xwidgets.widgets()["x_board"]["data"]["table"]["columnsDefs"]
check(any(c["field"] == "basis" and c["headerName"] == "Basis" and c["hide"] and c["showIfAny"] for c in cols),
      "show the Basis column only for boards supplying it")
done("test_boards")
