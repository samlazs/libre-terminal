"""Offline tests for terminal/multpl.py: HTML table parsing, unit declarations, dual-axis layout, and W5 envelope."""

import datetime as dt

from _common import check, done

import composite as c
import multpl

SAMPLE_PE_HTML = """
<html><body>
<table id="datatable">
  <tr><th>Date</th><th>Value</th></tr>
  <tr><td>Nov 20, 2026</td><td>&#x2002; † 23.55</td></tr>
  <tr><td>Nov 1, 2026</td><td>&#x2002; 25.73</td></tr>
  <tr><td>Nov 1, 2026</td><td>&#x2002; 99.99</td></tr>
  <tr><td>bad date</td><td>12.3</td></tr>
  <tr><td>Oct 1, 2026</td><td>n/a</td></tr>
  <tr><td>Jan 1, 1871</td><td>&#x2002; 11.10</td></tr>
</table>
</body></html>
"""

SAMPLE_YIELD_HTML = """
<html><body>
<table id="datatable">
  <tr><th>Date</th><th>Value</th></tr>
  <tr><td>Nov 20, 2026</td><td>† 1.17%</td></tr>
  <tr><td>Dec 31, 2020</td><td>-1,234.50%</td></tr>
  <tr><td>Jan 1, 1900</td><td>$4,500.25</td></tr>
</table>
</body></html>
"""

rows = multpl.parse_table(SAMPLE_PE_HTML)
check(rows == [("1871-01-01", 11.10, False), ("2026-11-01", 25.73, False), ("2026-11-20", 23.55, True)],
      f"parse_table sorts ascending, dedups dates, strips en-space and detects dagger: {rows}")

yrows = multpl.parse_table(SAMPLE_YIELD_HTML)
check(yrows == [("1900-01-01", 4500.25, False), ("2020-12-31", -1234.50, False), ("2026-11-20", 1.17, True)],
      f"parse_table handles %, $, commas, negatives: {yrows}")

check(multpl.parse_table("<html><body><p>no table</p></body></html>") == [], "missing datatable returns empty list")

FAKE_DATA = {
    "pe_month": [("1871-01-01", 11.10, False), ("2020-01-01", 22.0, False), ("2026-11-20", 23.55, True)],
    "shiller_pe_month": [("1871-02-01", 10.92, False), ("2020-01-01", 30.5, False), ("2026-11-20", 36.44, False)],
    "dividend_yield_month": [("2020-01-01", 1.85, False), ("2026-11-20", 1.17, True), ("2026-11-30", 1.08, True)],
    "earnings_month": [("2020-01-01", 140.0, False), ("2026-06-30", 298.03, False)],
}

saved_fetch = multpl.fetch_series
try:
    multpl.fetch_series = lambda k: FAKE_DATA[k]

    # Single series
    one = multpl.chart(series_name="shiller_pe_month", range="MAX", today=dt.date(2026, 11, 21))
    check(len(one["data"]) == 1 and one["data"][0]["x"][0] == "1871-02-01" and one["layout"]["yaxis"]["ticksuffix"] == "x",
          "single series uses MAX back to 1871 and multiple axis")
    check(one["as_of"] == "2026-11-20" and one["sources"][0]["name"] == "multpl.com", "W5 as_of and multpl.com source")
    check("Shiller CAPE" in one["convention"] and "(x)" in one["convention"], "W5 convention declares series and unit")

    # Default dual multiple series -> single y-axis
    dual = multpl.chart(today=dt.date(2026, 11, 21))
    check(len(dual["data"]) == 2 and "yaxis2" not in dual["layout"] and dual["controls"]["range"] == "50Y",
          "default pe_month,shiller_pe_month shares primary y-axis")
    check("(est.)" in dual["data"][0]["name"] and "† current estimate" in dual["layout"]["annotations"][0]["text"],
          "dagger estimate flagged in legend and note")

    # Mixed 2-unit series (x + %) -> secondary y2 axis, and future month-end row filtered out
    mixed = multpl.chart(series_name="pe_month,dividend_yield_month", range="10Y", today=dt.date(2026, 11, 21))
    check(len(mixed["data"]) == 2 and mixed["data"][1].get("yaxis") == "y2"
          and mixed["layout"]["yaxis"]["ticksuffix"] == "x"
          and mixed["layout"]["yaxis2"]["ticksuffix"] == "%"
          and mixed["data"][1]["x"] == ["2020-01-01", "2026-11-20"]
          and mixed["data"][1]["y"] == [1.85, 1.17]
          and mixed["as_of"] == "2026-11-20",
          "2-unit chart assigns second unit (%) to yaxis2 and drops future month-end rows")
    check(mixed["data"][0]["x"] == ["2020-01-01", "2026-11-20"], "10Y range filters out 1871")

    # 3-unit rejection
    three_err = False
    try:
        multpl.chart(series_name="pe_month,dividend_yield_month,earnings_month")
    except c.CompositeError:
        three_err = True
    check(three_err, "rejects >2 distinct units with CompositeError")

    # Unknown series rejection
    unk_err = False
    try:
        multpl.chart(series_name="nope_series")
    except c.CompositeError:
        unk_err = True
    check(unk_err, "rejects unknown series with CompositeError")

    # composite dispatch + static_sources integration
    dispatched = c.dispatch("sp500_multiples", {"series_name": "pe_month,shiller_pe_month", "range": "5Y"})
    check(dispatched["sources"] and dispatched["sources"][0]["name"] == "multpl.com" and dispatched["as_of"] == "2026-11-20",
          "composite.dispatch('sp500_multiples') works end-to-end")
    ss = c.static_sources("sp500_multiples", {"series_name": "dividend_yield_month"})
    check(len(ss) == 1 and ss[0]["name"] == "multpl.com" and "s-p-500-dividend-yield" in ss[0]["url"],
          "composite.static_sources('sp500_multiples') resolves chosen series URL")
finally:
    multpl.fetch_series = saved_fetch

# ---------------------------------------------------------------- Robert Shiller ie_data.xls fallback (hand-computed)
from _fixtures import no_retry_delays, serve  # noqa: E402

# discover_shiller_url: protocol-relative, absolute, relative links, &amp; unescaped, None when absent
PAGE = ('<html><a href="/about">About</a> <a href="//img1.wsimg.com/blobby/go/abc-1/downloads/ie_data.xls?ver=1764&amp;v=2">'
        'U.S. Stock Markets 1871-Present and CAPE Ratio</a></html>')
check(multpl.discover_shiller_url(PAGE) == "https://img1.wsimg.com/blobby/go/abc-1/downloads/ie_data.xls?ver=1764&v=2",
      f"protocol-relative ie_data.xls link gets https: and &amp; unescaped ({multpl.discover_shiller_url(PAGE)})")
check(multpl.discover_shiller_url("<a href='https://example.org/files/IE_DATA.XLS'>x</a>") == "https://example.org/files/IE_DATA.XLS",
      "absolute ie_data.xls link kept as is (case-insensitive match)")
check(multpl.discover_shiller_url('<a href="downloads/ie_data.xls">x</a>') == "https://shillerdata.com/downloads/ie_data.xls",
      "relative ie_data.xls link resolved against https://shillerdata.com/")
check(multpl.discover_shiller_url('<a href="/files/ie_data.xls">x</a>') == "https://shillerdata.com/files/ie_data.xls",
      "root-relative ie_data.xls link resolved against https://shillerdata.com/")
check(multpl.discover_shiller_url("<html><a href='/data.xlsx'>x</a></html>") is None and multpl.discover_shiller_url("") is None,
      "no ie_data.xls link -> None")

# Shiller YYYY.MM dates: the float 2026.1 is October, 2026.01 is January
for raw, want in ((2026.1, "2026-10-01"), (2026.01, "2026-01-01"), (1871.01, "1871-01-01"), (2026.12, "2026-12-01"),
                  (2026.11, "2026-11-01"), ("2026.10", "2026-10-01"), ("2026.1", "2026-10-01"), ("2026.09", "2026-09-01"),
                  (2026.13, None), (2026.0, None), ("Date", None), ("", None), (float("nan"), None), (True, None)):
    got = multpl.parse_shiller_date(raw)
    check(got == want, f"parse_shiller_date({raw!r}) -> {want} (got {got})")

NAN, INF = float("nan"), float("inf")


def srow(date, p, d, e, cpi, real_price, cape):
    """One Shiller "Data" sheet row: Date P D E CPI Fraction GS10 RealPrice RealDiv RealTR RealE RealTRE CAPE."""
    return [date, p, d, e, cpi, "", "", real_price, "", "", "", "", cape]


SHILLER_ROWS = [
    ["U.S. Stock Price Data, Annual, with consequent Dividends and Earnings"] + [""] * 12,
    [""] * 13,
    ["Date", "P", "D", "E", "CPI", "Fraction", "Rate GS10", "Real Price", "Real Dividend", "Real Total Return Price",
     "Real Earnings", "Real TR Scaled Earnings", "CAPE"],
    srow(1871.01, 4.44, 0.26, 0.40, 12.46, 120.38, "NA"),
    srow(1871.02, NAN, 0.26, 0.40, 12.84, INF, ""),                      # NaN price, Inf real price, blank CAPE
    srow(2025.12, 6800.00, 78.00, 230.00, 324.00, 7090.00, 39.00),       # Dec, but older than the last 12 months
    srow(2026.01, 6929.12, 78.66, 237.84, 325.25, 7199.41, 39.66),
    srow(2026.09, 7669.41, 81.99, 295.52, 336.94, 7692.16, 40.34),
    srow(2026.1, 7726.69, "", "", 337.51, 7736.50, 40.27),               # the float 2026.1: October
    srow(2026.11, 7390.20, "", "", 337.80, 7393.33, 38.37),
    srow(2026.12, 7405.98, "", "", 337.94, 7405.98, 38.33),
    [""] * 13,
    ["", "Dec price is Dec 3rd close", "", "", "Nov/Dec CPI estimated"] + [""] * 8,
]

S = multpl.parse_shiller_rows(SHILLER_ROWS)
ALL16 = {f"{b}_{f}" for b in ("pe", "shiller_pe", "dividend_yield", "earnings_yield", "earnings", "dividend", "real_price",
                               "inflation_adjusted_price") for f in ("month", "year")}
check(set(S) == ALL16, f"Shiller covers exactly the 16 honest series ({sorted(set(S) ^ ALL16)})")
check(set(multpl.SHILLER_SERIES) == ALL16 and ALL16 <= set(multpl.SERIES), "SHILLER_SERIES names the same 16 multpl keys")


def pt(key, iso):
    """The (value, is_est) of one point, or None when the series has no point that month."""
    hit = [p for p in S[key] if p[0] == iso]
    return (hit[0][1], hit[0][2]) if hit else None


def near(key, iso, want, est=None, tol=1e-4):
    got = pt(key, iso)
    ok = got is not None and abs(got[0] - want) < tol and (est is None or got[1] is est)
    check(ok, f"{key} {iso} = {want} est={est} (got {got})")


# 1871.01: P/E 4.44 / 0.40 = 11.10; D/P 0.26 / 4.44 = 5.8559 %; E/P 0.40 / 4.44 = 9.0090 %; CAPE "NA" omitted
near("pe_month", "1871-01-01", 11.10, False)
near("dividend_yield_month", "1871-01-01", 5.855856, False)
near("earnings_yield_month", "1871-01-01", 9.009009, False)
near("real_price_month", "1871-01-01", 4.44, False)
near("inflation_adjusted_price_month", "1871-01-01", 120.38, False)
near("earnings_month", "1871-01-01", 0.40, False)
near("dividend_month", "1871-01-01", 0.26, False)
check(pt("shiller_pe_month", "1871-01-01") is None and pt("shiller_pe_year", "1871-01-01") is None, "CAPE 'NA' is omitted")
near("pe_year", "1871-01-01", 11.10, False)
# 1871.02: NaN P, Inf real price, blank CAPE -> only D and E survive
for k in ("pe_month", "dividend_yield_month", "earnings_yield_month", "real_price_month", "inflation_adjusted_price_month", "shiller_pe_month"):
    check(pt(k, "1871-02-01") is None, f"{k}: NaN/Inf/blank cells of 1871.02 are skipped")
near("dividend_month", "1871-02-01", 0.26, False)
near("earnings_month", "1871-02-01", 0.40, False)
# 2025.12 is a December older than the last 12 months: the "Dec" footnotes do not touch it
near("real_price_month", "2025-12-01", 6800.00, False)
near("shiller_pe_month", "2025-12-01", 39.00, False)
check(pt("pe_year", "2025-12-01") is None, "annual series keep January only")
# 2026.01 appears in both monthly and annual series
near("pe_month", "2026-01-01", 6929.12 / 237.84, False)
near("pe_year", "2026-01-01", 29.133535, False)
near("shiller_pe_year", "2026-01-01", 39.66, False)
near("dividend_yield_year", "2026-01-01", 1.135209, False)
near("earnings_yield_year", "2026-01-01", 3.432471, False)
near("earnings_year", "2026-01-01", 237.84, False)
near("dividend_year", "2026-01-01", 78.66, False)
near("real_price_year", "2026-01-01", 6929.12, False)
near("inflation_adjusted_price_year", "2026-01-01", 7199.41, False)
check(all(p[0].endswith("-01-01") for k in ALL16 if k.endswith("_year") for p in S[k]), "every annual point is a January")
check([p[0] for p in S["pe_year"]] == ["1871-01-01", "2026-01-01"], f"pe_year dates ({[p[0] for p in S['pe_year']]})")
# 2026.09: P/E 25.9523, D/P 1.0691 %, E/P 3.8532 %, not estimated
near("pe_month", "2026-09-01", 25.9523, False)
near("dividend_yield_month", "2026-09-01", 1.0691, False)
near("earnings_yield_month", "2026-09-01", 3.8532, False)
near("shiller_pe_month", "2026-09-01", 40.34, False)
# 2026.1 (October): blank D/E never extrapolated; CAPE and prices present, not estimated
for k in ("pe_month", "dividend_yield_month", "earnings_yield_month", "earnings_month", "dividend_month"):
    check(pt(k, "2026-10-01") is None and S[k][-1][0] == "2026-09-01", f"{k} stops where E/D end (2026-09), got {S[k][-1][0]}")
near("shiller_pe_month", "2026-10-01", 40.27, False)
near("real_price_month", "2026-10-01", 7726.69, False)
near("inflation_adjusted_price_month", "2026-10-01", 7736.50, False)
# 2026.11: Nov CPI estimated -> real price and CAPE estimated; the nominal price is not
near("shiller_pe_month", "2026-11-01", 38.37, True)
near("inflation_adjusted_price_month", "2026-11-01", 7393.33, True)
near("real_price_month", "2026-11-01", 7390.20, False)
# 2026.12: Dec price is a single day's close and Dec CPI estimated -> all three estimated
near("real_price_month", "2026-12-01", 7405.98, True)
near("inflation_adjusted_price_month", "2026-12-01", 7405.98, True)
near("shiller_pe_month", "2026-12-01", 38.33, True)
check(S["shiller_pe_month"][-1][0] == "2026-12-01" and S["pe_month"][-1][0] == "2026-09-01",
      "shiller_pe_month runs to 2026-12 while pe_month stops at 2026-09")
check(all(S[k] == sorted(S[k]) for k in S), "every Shiller series is sorted by date")

# A December price footnote also marks P/E and yields when that month has D and E
S2 = multpl.parse_shiller_rows(SHILLER_ROWS[:3] + [srow(2026.11, 100.0, 2.0, 5.0, 300.0, 101.0, 30.0),
                                                   srow(2026.12, 110.0, 2.0, 5.0, 301.0, 110.0, 31.0),
                                                   ["", "Dec price is Dec 3rd close"] + [""] * 11])
check(S2["pe_month"][-1][2] is True and S2["dividend_yield_month"][-1][2] is True and S2["earnings_yield_month"][-1][2] is True
      and S2["pe_month"][0][2] is False and S2["earnings_month"][-1][2] is False and S2["shiller_pe_month"][-1][2] is True
      and S2["inflation_adjusted_price_month"][0][2] is False,
      f"P-estimated month marks P/E and yields, not E or D ({S2['pe_month']})")
check(abs(S2["pe_month"][-1][1] - 22.0) < 1e-9 and abs(S2["dividend_yield_month"][-1][1] - 2.0 / 110.0 * 100) < 1e-9,
      "P/E and dividend yield computed from the same row")

# Real-file layout: "Real" sits one row above "Price"; "P/E10 or" above "CAPE"; TR CAPE after it
REAL_LAYOUT = [
    ["", "S&P", "", "", "Consumer", "Date", "Long", "Real", "Real", "Real Total", "Real", "Real TR", "", "", ""],
    ["", "Comp.", "Dividend", "Earnings", "Price", "", "Interest", "", "", "Return", "", "Scaled", "P/E10 or", "", ""],
    ["Date", "P", "D", "E", "CPI", "Fraction", "Rate GS10", "Price", "Dividend", "Price", "Earnings", "Earnings", "CAPE", "", "TR CAPE"],
    [2026.01, 6929.12, 78.66, 237.84, 325.25, 2026.04, 4.2, 7199.41, 81.7, 9999.0, 247.1, 300.0, 39.66, "", 99.9],
]
S3 = multpl.parse_shiller_rows(REAL_LAYOUT)
check(S3["inflation_adjusted_price_month"] and abs(S3["inflation_adjusted_price_month"][0][1] - 7199.41) < 1e-9
      and abs(S3["shiller_pe_month"][0][1] - 39.66) < 1e-9 and abs(S3["real_price_month"][0][1] - 6929.12) < 1e-9,
      f"real-file header: Real Price under 'Real', CAPE not TR CAPE ({S3['inflation_adjusted_price_month']}, {S3['shiller_pe_month']})")

for bad, why in (([["x", "y"], [1.0, 2.0]], "no header row"),
                 ([["Date", "P", "D", "E", "CPI", "Real Price"], [2026.01, 1, 1, 1, 1, 1]], "header without CAPE")):
    try:
        multpl.parse_shiller_rows(bad)
        check(False, f"parse_shiller_rows rejects {why}")
    except c.CompositeError:
        check(True, f"parse_shiller_rows rejects {why}")
try:
    multpl.parse_shiller_workbook(b"not an xls file")
    check(False, "parse_shiller_workbook rejects bytes that are not an .xls workbook")
except c.CompositeError as e:
    check("ie_data.xls" in str(e), f"parse_shiller_workbook: plain CompositeError for a bad file ({e})")

# Full dispatch: multpl.com times out -> Shiller answers, status fallback, honest sources, per-trace end dates
SHILLER_PAGE = ('<html><body><a href="//img1.wsimg.com/blobby/go/abc/downloads/ie_data.xls?ver=1764">'
                'U.S. Stock Markets 1871-Present and CAPE Ratio</a></body></html>')
FAKE_XLS = b"FAKE-IE-DATA-XLS"
saved_parse = multpl.parse_shiller_workbook
try:
    multpl.parse_shiller_workbook = lambda raw: multpl.parse_shiller_rows(SHILLER_ROWS) if raw == FAKE_XLS else saved_parse(raw)
    c._cache.clear()
    with no_retry_delays(), serve({r"multpl\.com": "timeout", r"ie_data\.xls": FAKE_XLS, r"shillerdata\.com": SHILLER_PAGE}) as rec:
        out = c.dispatch("sp500_multiples", {"series_name": "pe_month,shiller_pe_month", "range": "MAX", "today": dt.date(2026, 12, 5)})
        check(out["status"] == "fallback", f"status fallback ({out.get('status')})")
        check(any("Robert Shiller" in n and "multpl.com" in n for n in out.get("notes") or []), f"fallback note names Shiller and multpl.com ({out.get('notes')})")
        names = [s["name"] for s in out["sources"]]
        check(names and all(n == "Robert Shiller" for n in names) and all(s["url"] == "https://shillerdata.com/" for s in out["sources"]),
              f"sources name Robert Shiller, never multpl.com ({out['sources']})")
        check(out["as_of"] == "2026-12-01", f"as_of is the newest plotted month ({out['as_of']})")
        pe_tr, cape_tr = out["data"]
        check("(to 2026-09)" in pe_tr["name"] and pe_tr["x"][-1] == "2026-09-01" and "(est.)" not in pe_tr["name"],
              f"pe_month legend says it ends in 2026-09 ({pe_tr['name']})")
        check("(est.)" in cape_tr["name"] and "(to " not in cape_tr["name"] and cape_tr["x"][-1] == "2026-12-01",
              f"shiller_pe_month legend flags the estimate ({cape_tr['name']})")
        note = out["layout"]["annotations"][0]["text"]
        check("2026-12-01" in note and "2026-09" in note and "estimate" in note, f"chart note lists the lagging end date ({note})")
        check("nominal" in out["convention"].lower() and "shiller" in out["convention"].lower(), f"convention states the basis ({out['convention']})")
        check(sum("ie_data.xls" in u for u in rec.urls) == 1 and sum("shillerdata.com" in u for u in rec.urls) == 1,
              f"two series, one ie_data.xls download ({rec.urls})")
        # memory cleared: Shiller's disk copy answers again and the fallback is still reported
        c._cache.clear()
        again = c.dispatch("sp500_multiples", {"series_name": "real_price_month,inflation_adjusted_price_month", "range": "5Y",
                                               "today": dt.date(2026, 12, 5)})
        check(again["status"] == "fallback" and any("Robert Shiller" in n for n in again.get("notes") or []),
              f"Shiller disk copy still reports the fallback ({again.get('status')}, {again.get('notes')})")
        check(sum("ie_data.xls" in u for u in rec.urls) == 1, f"ie_data.xls served from the disk copy ({rec.urls})")
        check(again["data"][1]["name"].endswith("(est.)") and again["as_of"] == "2026-12-01", f"real price est. ({again['data'][1]['name']})")
        # a series Shiller does not have: a plain error naming both sources
        try:
            c.dispatch("sp500_multiples", {"series_name": "price_to_sales_quarter", "range": "MAX"})
            check(False, "price_to_sales_quarter without multpl.com raises")
        except c.CompositeError as e:
            check("multpl.com" in str(e) and "Shiller" in str(e) and "does not cover" in str(e), f"unsupported series error ({e})")
    # Regression: an expired legacy list disk cache must not shadow fresh Shiller fallback, and disk hits keep fallback status/source
    import json
    import time
    c._cache.clear()
    (c.CACHE_DIR / "multpl_pe_month.json").write_text(json.dumps({"t": time.time() - 20 * 3600, "v": [["2020-01-01", 99.9, False]]}), encoding="utf-8")
    (c.CACHE_DIR / "shiller_ie_data.json").unlink(missing_ok=True)
    c.reset_outbound()
    with no_retry_delays(), serve({r"multpl\.com": "timeout", r"ie_data\.xls": FAKE_XLS, r"shillerdata\.com": SHILLER_PAGE}):
        fresh_fb = c.dispatch("sp500_multiples", {"series_name": "pe_month", "range": "MAX", "today": dt.date(2026, 12, 5)})
        check(fresh_fb["status"] == "fallback" and fresh_fb["sources"][0]["name"] == "Robert Shiller"
              and fresh_fb["as_of"] == "2026-09-01" and fresh_fb["data"][0]["y"][-1] != 99.9,
              f"expired multpl disk cache replaced by fresh Shiller fallback ({fresh_fb.get('status')}, {fresh_fb.get('as_of')})")
    c._cache.clear()
    with no_retry_delays(), serve({r"multpl\.com": "timeout", r"ie_data\.xls": "timeout", r"shillerdata\.com": "timeout"}):
        disk_fb = c.dispatch("sp500_multiples", {"series_name": "pe_month", "range": "MAX", "today": dt.date(2026, 12, 5)})
        check(disk_fb["status"] == "fallback" and disk_fb["sources"][0]["name"] == "Robert Shiller"
              and any("Robert Shiller" in n for n in disk_fb.get("notes") or []),
              f"disk cache hit for Shiller-backed multpl series preserves fallback status and Robert Shiller source ({disk_fb.get('status')}, {disk_fb.get('sources')})")
    saved_fb = json.loads((c.CACHE_DIR / "multpl_pe_month.json").read_text(encoding="utf-8"))
    saved_fb["t"] = time.time() - 660
    (c.CACHE_DIR / "multpl_pe_month.json").write_text(json.dumps(saved_fb), encoding="utf-8")
    c._cache.clear()
    with no_retry_delays(), serve({r"multpl\.com": SAMPLE_PE_HTML}):
        recov = c.dispatch("sp500_multiples", {"series_name": "pe_month", "range": "MAX", "today": dt.date(2026, 12, 5)})
        check(recov["status"] == "ok" and recov["sources"][0]["name"] == "multpl.com"
              and not any("Robert Shiller" in n for n in recov.get("notes") or []),
              f"Shiller fallback expires after 10 min so multpl.com recovers ({recov.get('status')}, {recov.get('sources')})")
finally:
    multpl.parse_shiller_workbook = saved_parse
    c._cache.clear()

# ---- several series: asked together, in the picker's order, each with its own source
import http.client
import socket
import threading
from unittest.mock import patch

from composite.core import http as H

KEYS = ["pe_month", "shiller_pe_month", "dividend_yield_month"]
together = threading.Barrier(3, timeout=5)          # breaks unless all three are in flight at once
with patch.object(multpl, "fetch_series", lambda k: (together.wait(), FAKE_DATA[k])[1]):
    out = multpl.chart(series_name=",".join(KEYS), range="MAX", today=dt.date(2026, 12, 5))
check([t["name"].split("  ")[0] for t in out["data"]] == [multpl.SERIES[k][0] for k in KEYS], "lines keep the order asked for")
with patch.object(multpl, "fetch_series", lambda k: (multpl._mark(k, "shiller" if k == "pe_month" else "multpl"), FAKE_DATA[k])[1]):
    out = multpl.chart(series_name="shiller_pe_month,pe_month", range="MAX", today=dt.date(2026, 12, 5))
check([s["name"] for s in out["sources"]] == ["multpl.com", "Robert Shiller"], "what each thread was served by reaches the answer")

# ---- a server that accepts no connection is given up after 3 s; an accepted one keeps the full 20 s to answer
asked = []


def no_connection(address, timeout, *a, **k):
    asked.append(timeout)
    raise socket.timeout("timed out")


c.reset_outbound()
with patch.object(socket, "create_connection", no_connection), patch.object(H.urllib.request, "getproxies", lambda: {}):
    try:
        c.fetch(multpl.BASE_URL + "x", provider="multpl", parse="text")
        check(False, "a dead server answers")
    except c.CompositeError as e:
        check(e.kind == "timeout" and asked == [3], f"one connection attempt of 3 s ({e.kind}, {asked})")
    try:
        c.fetch(multpl.BASE_URL + "y", provider="multpl", parse="text")
    except c.CompositeError:
        check(len(asked) == 1, "the outage gate spares the next series the wait")


class Sock:
    def settimeout(self, t):
        self.t = t


class Context:
    """Stands for the TLS context: the handshake must start with the full 20 s, on the context the handler was given."""

    def wrap_socket(self, sock, server_hostname=None):
        asked.append(("handshake", sock.t, server_hostname))
        return sock


def accepted(address, timeout, *a, **k):
    asked.append(timeout)
    return Sock()


with patch.object(socket, "create_connection", accepted), patch.object(http.client.HTTPConnection, "connect", lambda self: setattr(
        self, "sock", self._create_connection((self.host, self.port), self.timeout, self.source_address))):
    context = Context()
    handler = H._ShortConnect(3, context)
    conn = handler.connection("www.multpl.com", timeout=20, context=context)
    conn.connect()
check(asked[-2:] == [3, ("handshake", 20, "www.multpl.com")] and conn.timeout == 20, f"3 s to accept, 20 s for the handshake and the page ({asked[-2:]})")
with patch.object(H._ShortConnect, "do_open", lambda self, cls, req, **k: (cls, k)):
    check(handler.https_open(None) == (handler.connection, {"context": context}), "the certificate checks of the shared context are kept")
c.reset_outbound()
c._cache.clear()
done("test_multpl")
