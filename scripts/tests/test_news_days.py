"""terminal/news_days.py: the session a story belongs to, the day table and chart, one day's stories (offline)."""

import datetime as dt
from unittest.mock import patch

from _common import check, check_as_of, covered, done

import composite as C
import news
import news_days as D

UTC = dt.timezone.utc
S = D.Sessions("AAPL", ["2026-12-17", "2026-12-18", "2026-12-21", "2026-12-23"])
at = lambda *a: dt.datetime(*a, tzinfo=UTC)  # noqa: E731

# ---- New York closes at 21:00 UTC in winter
check(S.of(at(2026, 12, 18, 20, 59)) == "2026-12-18" and S.of(at(2026, 12, 18, 21, 0)) == "2026-12-18", "up to the close: that day")
check(S.of(at(2026, 12, 18, 21, 1)) == "2026-12-21" and S.of(at(2026, 12, 19, 15, 0)) == "2026-12-21", "after Friday's close, and at the weekend: Monday")
check(S.of(at(2026, 12, 22, 15, 0)) == "2026-12-23", "a day Yahoo has no price for goes with the next one")
check(S.of(at(2026, 12, 23, 21, 30)) == D.NEXT and S.of(at(2026, 12, 1, 12, 0)) is None, "after the last close; before the first")
check(S.of(at(2026, 12, 22, 5, 0), "2026-12-21") == "2026-12-21", "a story with a date and no time stays on its date")
check(S.may_be("2026-12-21") == ["2026-12-21", "2026-12-23"] and S.may_be("2026-12-23") == ["2026-12-23", "next"] and S.may_be("2026-12-19") == ["2026-12-21"] and S.may_be("2020-01-01") == [],
      "a date without a time may lie before or after that day's close; a weekend date can only be the next session's")
check(S.span("2026-12-21") == (at(2026, 12, 18, 21, 0), at(2026, 12, 21, 21, 0)) and S.span("next") == (at(2026, 12, 23, 21, 0), None) and S.span("2026-12-20") is None, "the hours of a session")
summer = D.Sessions("7203.T", ["2026-07-15", "2026-07-16"])
check(summer.of(at(2026, 7, 15, 6, 31)) == "2026-07-16" and summer.of(at(2026, 7, 15, 6, 29)) == "2026-07-15", "Tokyo closes at 15:30 there")
check(D.exchange("RY.TO")[3] == "S&P/TSX" and D.exchange("2222.SR") is None and D.Sessions("2222.SR", ["2026-07-15"]).city == "", "a listing whose hours are not known")
check(set(news.HOME) - set(D.EXCHANGES) <= {"IR"}, f"every exchange the news knows has hours: {set(news.HOME) - set(D.EXCHANGES)}")
check(D.since("2026-12-18", "2026-12-21") is None and D.since("2026-12-21", "2026-12-23") == "2026-12-21", "a weekend is no gap; a missing Tuesday is")
check(D.picked("AAPL@2026-12-18", "AAPL") == "2026-12-18" and D.picked("AAPL@2026-12-18", "MSFT") == "" and D.picked("AAPL@next", "AAPL") == "next" and D.picked("AAPL@<b>", "AAPL") == "", "a day belongs to its company")
check(S.resolve("2026-12-18T21:30:00Z") == "2026-12-21" and S.resolve("2026-12-19") == "2026-12-21" and S.resolve("2026-12-18") == "2026-12-18" and S.resolve("next") == "next" and S.resolve("2026-12-24") == "next"
      and S.resolve("2020-01-01") is None and S.resolve("2026-12-18T99:00:00Z") is None, "a story's time names the session it was published in")
check(D.listed("bbd.b", "TO") == "BBD-B.TO" and D.listed("RY.TO", "TO") == "RY.TO" and D.listed("aapl") == "AAPL", "Canada (TMX) tickers")

# ---- a session missing from Yahoo's daily prices: its close is the previous close of the live quote (NVDA, 2026-12-23: -1.8% over two days was +3.3% on the day)
quote = {"NVDA": {"timestamp": [int(at(2026, 12, 23, 18).timestamp())], "chartPreviousClose": 134.93}, "OLD": {"timestamp": [int(at(2026, 12, 21, 18).timestamp())], "chartPreviousClose": 9.0},
         "HOL": {"timestamp": [int(at(2026, 12, 23, 18).timestamp())], "chartPreviousClose": 50.0}, "BAD": {"timestamp": [], "chartPreviousClose": None}}
gap = lambda c: [("2026-12-18", c), ("2026-12-21", c), ("2026-12-23", 139.36)]  # noqa: E731
with patch.object(C, "fetch", return_value=quote) as asked:
    C._cache.clear()
    got = D.mended({"NVDA": gap(141.44), "OLD": gap(10.0), "HOL": gap(50.0), "BAD": gap(8.0), "AAPL": [("2026-12-22", 1.0), ("2026-12-23", 2.0)], "ONE": [("2026-12-23", 1.0)]})
    check(got["NVDA"] == [("2026-12-18", 141.44), ("2026-12-21", 141.44), ("2026-12-22", 134.93), ("2026-12-23", 139.36)], f"the missing session is put back: {got['NVDA']}")
    check(len(got["OLD"]) == len(got["HOL"]) == len(got["BAD"]) == 3, "a quote of another day, a holiday (the same close) and no quote change nothing")
    check(asked.call_count == 1 and "AAPL" not in asked.call_args[0][0] and "ONE" not in asked.call_args[0][0], "one question, for the symbols with a gap only")
with patch.object(C, "fetch", side_effect=C.CompositeError("down")):
    C._cache.clear()
    check(D.mended({"NVDA": gap(141.44)})["NVDA"] == gap(141.44), "without the quote the change says since when it counts")
C._cache.clear()

# ---- the table and the chart
today = dt.datetime.now(UTC).date()
weekdays = [d for d in (today - dt.timedelta(days=i) for i in range(110, 0, -1)) if d.weekday() < 5]
bars = [[d.isoformat(), 1, 1, 1, 100 * (1.01 if i % 2 else 1.0), 1000.0, None] for i, d in enumerate(weekdays)]
bars[-1][4], bars[-1][5] = bars[-2][4] * 1.10, 3000.0
last, prior = bars[-1][0], bars[-2][0]
noon = lambda day: dt.datetime.fromisoformat(day + "T15:00:00+00:00")  # noqa: E731
story = {"title": "Zeta Works signs <b>a</b> supply deal", "url": "https://x.test/1", "date": noon(last), "publisher": "Reuters", "tier": 2, "feed": "gnews", "summary": ""}
filing = {"title": "ZETA · Results of operations (earnings release) · 8-K Item 2.02", "url": "https://sec.test/i", "document": "https://sec.test/d.htm", "date": noon(prior), "time_known": True, "publisher": "SEC EDGAR (8-K)",
          "tier": 1, "feed": "sec_8k", "form": "8-K", "boost": 1.0}
subj = news.equity_subject("ZETA", {"name": "Zeta Works Inc"})
index = C.PriceHistory({"^GSPC": [(b[0], 50.0) for b in bars]})
with patch.object(C, "_ohlc", return_value=bars), patch.object(C, "history", return_value=index), patch.object(C, "is_security", return_value=True), patch.object(news, "equity_subject", return_value=subj), \
        patch.object(news, "collect", return_value=([story], {"gnews"})) as collect, patch.object(D, "filed", return_value=[filing]):
    out = C.dispatch("news_days", {"symbol": "ZETA"})
    check_as_of("news_days", out, last)
    covered("news_days", "us", out)
    top = out["results"][0]
    check(len(out["results"]) == D.SESSIONS and top["day"] == last and round(top["chg_pct"], 3) == 0.1 and top["index_pct"] == 0 and top["times_usual"] > 9 and top["volume_ratio"] == 3 and top["stories"] == 1, f"newest day: {top}")
    check(top["headline"] == story["title"] and top["pick"] == f"ZETA@{last}" and out["results"][1]["filings"] == "8-K" and out["results"][1]["headline"].startswith("Results"), "headline, or the filing")
    check(out["results"][-1]["stories"] is None, "a day the feeds no longer reach has no count, not zero")
    check("not a cause" in " ".join(out["notes"]), "same day, never a cause")
    fig = C.dispatch("news_price", {"symbol": "ZETA", "day": f"ZETA@{last}"})
    check_as_of("news_price", fig, last)
    covered("news_price", "us", fig)
    names = {t["name"]: t for t in fig["data"]}
    check(names["Unusual rise"]["x"] == [last] and names["Company filing"]["x"] == [prior] and names["Press"]["customdata"] == [[f"ZETA@{last}"]], "marks")
    check("<b>" not in "".join(names["Close"]["text"]) and "&lt;b&gt;" in names["Close"]["text"][-1], "no markup of a headline reaches the chart")
    check(fig["layout"]["meta"]["clickParam"] == "day" and fig["layout"]["shapes"][0]["x0"] == last, "a click picks a day; the picked one is marked")
    check(not C.dispatch("news_price", {"symbol": "ZETA", "day": f"AAPL@{last}"})["layout"].get("shapes"), "another company's day is not")

    # one day's stories
    got = C.dispatch("news", {"symbol": "ZETA", "day": f"ZETA@{last}"})
    check([r["title"] for r in got["results"]] == [story["title"]] and got["day"]["day"] == last and round(got["day"]["chg_pct"], 3) == 0.1, f"the day's own story: {got['results']}")
    check([r["document"] for r in C.dispatch("news", {"symbol": "ZETA", "day": f"ZETA@{prior}"})["results"]] == ["https://sec.test/d.htm"], "the day before: the filing alone")
    subj.queries = [('"Zeta Works" when:7d', "en-US", "US")]
    old = bars[-40][0]
    empty = C.dispatch("news", {"symbol": "ZETA", "day": f"ZETA@{old}"})
    q = collect.call_args[0][0].queries[0][0]
    check(collect.call_args[0][1] == [] and "when:" not in q and f"after:{(dt.date.fromisoformat(bars[-41][0]) - dt.timedelta(days=1))}" in q and "before:" in q, f"an older day is one search for its dates: {q}")
    check(empty["results"] == [] and "between these two closes" in empty["empty"], "nothing found is said")
    # AAPL reported after the close of 2026-11-02; Google gives such stories a date and no time
    late = dict(story, title="Zeta Works beats estimates after hours", date=dt.datetime.fromisoformat(prior + "T12:00:00+00:00"), time_known=False)
    collect.return_value = ([story, late], {"gnews"})
    for day in (prior, last):
        got = C.dispatch("news", {"symbol": "ZETA", "day": f"ZETA@{day}"})["results"]
        check([r.get("undated") for r in got if r["title"] == late["title"]] == [True] and not any(r.get("undated") for r in got if r["title"] != late["title"]), f"a story with a date alone stands on both days it can belong to, and says so ({day})")
    collect.return_value = ([story], {"gnews"})
    plain = C.dispatch("news", {"symbol": "ZETA", "day": f"AAPL@{last}"})
    check("day" not in plain, "a day picked for another company changes nothing")
    try:
        C.dispatch("news", {"symbol": "ZETA", "day": "ZETA@2020-01-01"})
        check(False, "a day before the first session is refused")
    except C.CompositeError as e:
        check("five months" in str(e), "with the reason")
# a Canadian listing, from the dashboard whose tickers carry no suffix, a session earlier
shorter = C.PriceHistory({"^GSPTSE": [(b[0], 50.0) for b in bars[:-1]]})
with patch.object(C, "_ohlc", return_value=bars[:-1]) as ohlc, patch.object(C, "history", return_value=shorter), patch.object(C, "is_security", return_value=True), \
        patch.object(news, "equity_subject", return_value=subj), patch.object(news, "collect", return_value=([], set())), patch.object(D, "filed", return_value=[]):
    check_as_of("news_days", C.dispatch("news_days", {"symbol": "ZETA", "listing": "TO"}), prior)
    check_as_of("news_price", C.dispatch("news_price", {"symbol": "ZETA", "listing": "TO"}), prior)
    check(ohlc.call_args[0][0] == "ZETA.TO", "priced on its own exchange")
    covered("news_days", "eur", C.dispatch("news_days", {"symbol": "ZETA.DE"}))
    covered("news_price", "eur", C.dispatch("news_price", {"symbol": "ZETA.DE"}))
# ---- a Canadian issuer's releases: TMX files market round-ups under it too
rows = [{"title": t, "date": "2026-12-21T09:00:00-05:00", "url": f"https://x.test/{len(t)}"} for t in ("RBC announces change to prime rate", "Royal Bank of Canada declares dividends: Black Friday deals", "Stocks Surge Into Year End as Volatility Gauges Tumble")]
bank = news.equity_subject("RY.TO", {"name": "Royal Bank of Canada"})
oil = news.equity_subject("CNQ.TO", {"name": "Canadian Natural Resources Limited", "sector": "Energy"})
with patch.object(news, "_tmx_releases", return_value=news.release_items([{"title": "At 13.99 Million Barrels a Day, U.S. Crude Output Edged Up in September", "date": "2026-12-02T09:00:00-05:00", "url": "https://x.test/o"}])):
    check(oil.match("U.S. Crude Output Edged Up", "tmx")[0] == 1 and D.filed("CNQ.TO", oil) == [], "a story about what drives the sector is no release of the company")
with patch.object(news, "_tmx_releases", return_value=news.release_items(rows)):
    kept = D.filed("RY.TO", bank)
check([it["title"] for it in kept] == [r["title"] for r in rows[:2]], f"only releases that name the company: {[it['title'] for it in kept]}")
check(len(news.rank(bank, kept, hours=24 * 14, now=at(2026, 12, 22, 12))) == 2, "and the day's list shows each release the chart marks")

for sym in ("", "^GSPC"):
    try:
        C.dispatch("news_days", {"symbol": sym})
        check(False, "a company is needed")
    except C.CompositeError as e:
        check("company" in str(e), f"{sym or 'nothing'}: says what to choose")

done("test_news_days")
