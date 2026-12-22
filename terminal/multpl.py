"""S&P 500 valuation multiples and fundamentals back to 1871 from multpl.com (W3).

Replaces the legacy V4 `openbb_multpl` dependency with an stdlib-only HTML table
fetcher cached on disk (`C.cached_disk`, 12 h TTL). Units are declared explicitly
per series (`x`, `%` as percentage points, or `USD`) and never inferred from values.

When multpl.com does not answer, the 16 series Robert Shiller's monthly ie_data.xls can give honestly (P/E, CAPE,
dividend and earnings yields, E, D, nominal and real price; monthly, and January rows as annual) come from that file
instead (shillerdata.com, downloaded at most once per 12 h): the answer says so (status "fallback", sources
"Robert Shiller"). Shiller's footnotes (a month's price that is one day's close, an estimated CPI) mark those
months as estimates; blank trailing D/E are never carried forward.
"""

from __future__ import annotations

import contextvars
import datetime as dt
import html
import re
import urllib.parse
from html.parser import HTMLParser

import composite as C

BASE_URL = "https://www.multpl.com/"
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"

# key -> (label, url_slug, unit, kind, convention)
# Most-used monthly/quarterly valuation ratios come first for the UI picker.
SERIES: dict[str, tuple[str, str, str, str, str]] = {
    "pe_month": ("P/E Ratio (monthly)", "s-p-500-pe-ratio/table/by-month", "x", "multiple", "S&P 500 price divided by trailing 12-month earnings"),
    "shiller_pe_month": ("Shiller CAPE (monthly)", "shiller-pe/table/by-month", "x", "multiple", "Cyclically adjusted P/E using 10-year inflation-adjusted earnings"),
    "dividend_yield_month": ("Dividend Yield (monthly)", "s-p-500-dividend-yield/table/by-month", "%", "percent", "Trailing 12-month S&P 500 dividend yield in %"),
    "earnings_yield_month": ("Earnings Yield (monthly)", "s-p-500-earnings-yield/table/by-month", "%", "percent", "Trailing 12-month S&P 500 earnings yield in %"),
    "price_to_sales_quarter": ("Price / Sales (quarterly)", "s-p-500-price-to-sales/table/by-quarter", "x", "multiple", "S&P 500 price divided by trailing 12-month sales per share"),
    "price_to_book_value_quarter": ("Price / Book (quarterly)", "s-p-500-price-to-book/table/by-quarter", "x", "multiple", "S&P 500 price divided by book value per share"),
    "earnings_month": ("Earnings per Share (monthly)", "s-p-500-earnings/table/by-month", "USD", "usd", "Trailing 12-month S&P 500 earnings per share (USD)"),
    "dividend_month": ("Dividend per Share (monthly)", "s-p-500-dividend/table/by-month", "USD", "usd", "Trailing 12-month S&P 500 dividend per share (USD)"),
    "sales_quarter": ("Sales per Share (quarterly)", "s-p-500-sales/table/by-quarter", "USD", "usd", "Trailing 12-month S&P 500 sales per share (USD)"),
    "real_sales_quarter": ("Real Sales per Share (quarterly)", "s-p-500-real-sales/table/by-quarter", "USD", "usd", "Inflation-adjusted S&P 500 sales per share (USD)"),
    "book_value_quarter": ("Book Value per Share (quarterly)", "s-p-500-book-value/table/by-quarter", "USD", "usd", "S&P 500 book value per share (USD)"),
    "real_price_month": ("S&P 500 Price (monthly)", "s-p-500-historical-prices/table/by-month", "USD", "usd", "Nominal S&P 500 index price level"),
    "inflation_adjusted_price_month": ("Real S&P 500 Price (monthly)", "inflation-adjusted-s-p-500/table/by-month", "USD", "usd", "CPI-adjusted S&P 500 index price level"),
    "earnings_growth_quarter": ("Earnings Growth (quarterly)", "s-p-500-earnings-growth/table/by-quarter", "%", "percent", "Year-over-year S&P 500 earnings growth in %"),
    "real_earnings_growth_quarter": ("Real Earnings Growth (quarterly)", "s-p-500-real-earnings-growth/table/by-quarter", "%", "percent", "Inflation-adjusted YoY S&P 500 earnings growth in %"),
    "dividend_growth_quarter": ("Dividend Growth (quarterly)", "s-p-500-dividend-growth/table/by-quarter", "%", "percent", "Year-over-year S&P 500 dividend growth in %"),
    "sales_growth_quarter": ("Sales Growth (quarterly)", "s-p-500-sales-growth/table/by-quarter", "%", "percent", "Year-over-year S&P 500 sales growth in %"),
    "real_sales_growth_quarter": ("Real Sales Growth (quarterly)", "s-p-500-real-sales-growth/table/by-quarter", "%", "percent", "Inflation-adjusted YoY S&P 500 sales growth in %"),
    "pe_year": ("P/E Ratio (annual)", "s-p-500-pe-ratio/table/by-year", "x", "multiple", "S&P 500 price divided by trailing 12-month earnings"),
    "shiller_pe_year": ("Shiller CAPE (annual)", "shiller-pe/table/by-year", "x", "multiple", "Cyclically adjusted P/E using 10-year inflation-adjusted earnings"),
    "dividend_yield_year": ("Dividend Yield (annual)", "s-p-500-dividend-yield/table/by-year", "%", "percent", "Trailing 12-month S&P 500 dividend yield in %"),
    "earnings_yield_year": ("Earnings Yield (annual)", "s-p-500-earnings-yield/table/by-year", "%", "percent", "Trailing 12-month S&P 500 earnings yield in %"),
    "price_to_sales_year": ("Price / Sales (annual)", "s-p-500-price-to-sales/table/by-year", "x", "multiple", "S&P 500 price divided by trailing 12-month sales per share"),
    "price_to_book_value_year": ("Price / Book (annual)", "s-p-500-price-to-book/table/by-year", "x", "multiple", "S&P 500 price divided by book value per share"),
    "earnings_year": ("Earnings per Share (annual)", "s-p-500-earnings/table/by-year", "USD", "usd", "Trailing 12-month S&P 500 earnings per share (USD)"),
    "dividend_year": ("Dividend per Share (annual)", "s-p-500-dividend/table/by-year", "USD", "usd", "Trailing 12-month S&P 500 dividend per share (USD)"),
    "sales_year": ("Sales per Share (annual)", "s-p-500-sales/table/by-year", "USD", "usd", "Trailing 12-month S&P 500 sales per share (USD)"),
    "real_sales_year": ("Real Sales per Share (annual)", "s-p-500-real-sales/table/by-year", "USD", "usd", "Inflation-adjusted S&P 500 sales per share (USD)"),
    "book_value_year": ("Book Value per Share (annual)", "s-p-500-book-value/table/by-year", "USD", "usd", "S&P 500 book value per share (USD)"),
    "real_price_year": ("S&P 500 Price (annual)", "s-p-500-historical-prices/table/by-year", "USD", "usd", "Nominal S&P 500 index price level"),
    "inflation_adjusted_price_year": ("Real S&P 500 Price (annual)", "inflation-adjusted-s-p-500/table/by-year", "USD", "usd", "CPI-adjusted S&P 500 index price level"),
    "earnings_growth_year": ("Earnings Growth (annual)", "s-p-500-earnings-growth/table/by-year", "%", "percent", "Year-over-year S&P 500 earnings growth in %"),
    "real_earnings_growth_year": ("Real Earnings Growth (annual)", "s-p-500-real-earnings-growth/table/by-year", "%", "percent", "Inflation-adjusted YoY S&P 500 earnings growth in %"),
    "dividend_growth_year": ("Dividend Growth (annual)", "s-p-500-dividend-growth/table/by-year", "%", "percent", "Year-over-year S&P 500 dividend growth in %"),
    "sales_growth_year": ("Sales Growth (annual)", "s-p-500-sales-growth/table/by-year", "%", "percent", "Year-over-year S&P 500 sales growth in %"),
    "real_sales_growth_year": ("Real Sales Growth (annual)", "s-p-500-real-sales-growth/table/by-year", "%", "percent", "Inflation-adjusted YoY S&P 500 sales growth in %"),
}

# Robert Shiller's ie_data.xls (the fallback): what each series is in his monthly rows (P is the monthly average of
# daily closes, D and E nominal trailing 12-month figures, Real Price and CAPE in CPI-adjusted dollars)
SHILLER_PAGE = "https://shillerdata.com/"
SHILLER_NAME = "Robert Shiller"
SHILLER_FALLBACK = "Robert Shiller (ie_data.xls)"
SHILLER_BASIS = {
    "pe": "nominal monthly average price P over nominal trailing 12-month earnings E",
    "shiller_pe": "CAPE: real (CPI-adjusted) price over the 10-year average of real earnings",
    "dividend_yield": "nominal trailing 12-month dividends D over nominal monthly average price P, in %",
    "earnings_yield": "nominal trailing 12-month earnings E over nominal monthly average price P, in %",
    "earnings": "nominal trailing 12-month earnings per share E (USD)",
    "dividend": "nominal trailing 12-month dividends per share D (USD)",
    "real_price": "nominal S&P Composite level P, monthly average of daily closes (USD)",
    "inflation_adjusted_price": "real (CPI-adjusted) price in dollars of the latest CPI month (USD)",
}
SHILLER_SERIES = tuple(f"{b}_{f}" for b in SHILLER_BASIS for f in ("month", "year"))
_SERVED: contextvars.ContextVar = contextvars.ContextVar("multpl_served", default=None)   # key -> "multpl" | "shiller"

OPTIONS = [{"label": v[0], "value": k} for k, v in SERIES.items()]
DEFAULT_SERIES = ("pe_month", "shiller_pe_month")
RANGES = {"5Y": 60, "10Y": 120, "20Y": 240, "50Y": 600, "MAX": None}


class _TableParser(HTMLParser):
    """Extract rows from `<table id="datatable">` using stdlib html.parser."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.depth = 0
        self.in_row = False
        self.in_cell = False
        self.cell: list[str] = []
        self.row: list[str] = []
        self.rows: list[list[str]] = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attr = dict(attrs)
        if tag == "table":
            if self.depth > 0 or attr.get("id") == "datatable":
                self.depth += 1
        elif self.depth > 0:
            if tag == "tr":
                self.in_row = True
                self.row = []
            elif tag in ("td", "th") and self.in_row:
                self.in_cell = True
                self.cell = []

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "table" and self.depth > 0:
            self.depth -= 1
        elif self.depth > 0:
            if tag in ("td", "th") and self.in_cell:
                self.in_cell = False
                self.row.append(html.unescape("".join(self.cell)))
            elif tag == "tr" and self.in_row:
                self.in_row = False
                if self.row:
                    self.rows.append(self.row)

    def handle_data(self, data):
        if self.in_cell:
            self.cell.append(data)

    def handle_entityref(self, name):
        if self.in_cell:
            self.cell.append(f"&{name};")

    def handle_charref(self, name):
        if self.in_cell:
            self.cell.append(f"&#{name};")


def _parse_date(raw: str) -> str | None:
    txt = " ".join(raw.replace("\u2002", " ").replace("\xa0", " ").split())
    for fmt in ("%b %d, %Y", "%B %d, %Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(txt, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _parse_value(raw: str) -> tuple[float | None, bool]:
    is_est = "†" in raw
    txt = raw.replace("†", "").replace("\u2002", "").replace("\xa0", "").replace("$", "").replace("%", "").replace(",", "").strip()
    if not txt:
        return None, is_est
    return C.num(txt), is_est


def parse_table(html_text: str) -> list[tuple[str, float, bool]]:
    """Parse multpl.com `<table id="datatable">` HTML into sorted `[(iso_date, value, is_est)]`."""
    p = _TableParser()
    p.feed(html_text or "")
    p.close()
    by_date: dict[str, tuple[float, bool]] = {}
    for row in p.rows:
        if len(row) < 2:
            continue
        iso = _parse_date(row[0])
        val, is_est = _parse_value(row[1])
        if iso is None or val is None:
            continue
        if iso not in by_date:
            by_date[iso] = (val, is_est)
    return [(d, by_date[d][0], by_date[d][1]) for d in sorted(by_date)]


def fetch_series(key: str) -> list[tuple[str, float, bool]]:
    """Fetch and disk-cache one multpl.com S&P 500 series (12 h TTL; 10 min for Shiller fallback)."""
    if key not in SERIES:
        raise C.CompositeError(f"Unknown S&P 500 valuation series '{key}'.")
    slug = SERIES[key][1]
    url = BASE_URL + slug

    def load():
        try:
            body = C.fetch(url, provider="multpl", parse="text", headers={"Accept": "text/html,application/xhtml+xml"})
        except C.CompositeError as e:
            status = getattr(e, "http_status", None)
            msg = f"multpl.com returned HTTP {status} for {key}." if status else (
                "multpl.com did not answer in time." if e.kind == "timeout" else str(e))
            err = C.CompositeError(msg, kind=e.kind, retry_after=e.retry_after)
            fb_rows = _shiller_fallback(key, err)
            return {"source": "shiller", "rows": [[d, v, est] for d, v, est in fb_rows]}
        rows = parse_table(body)
        if not rows:
            fb_rows = _shiller_fallback(key, C.CompositeError(f"multpl.com returned no table rows for {key}.", kind="upstream"))
            return {"source": "shiller", "rows": [[d, v, est] for d, v, est in fb_rows]}
        return {"source": "multpl", "rows": [[d, v, e] for d, v, e in rows]}

    raw = C.cached_disk(
        f"multpl_{key}",
        lambda v: 600 if isinstance(v, dict) and v.get("source") == "shiller" else 12 * 3600,
        load,
    )
    if isinstance(raw, dict):
        src = raw.get("source") or "multpl"
        rows = raw.get("rows") or []
    else:
        src = "multpl"
        rows = raw
    _mark(key, src)
    return [(str(r[0]), float(r[1]), bool(r[2])) for r in rows]


def _mark(key: str, source: str):
    served = _SERVED.get()
    if served is not None:
        served[key] = source


# ---------------------------------------------------------------- Robert Shiller ie_data.xls (fallback)
_XLS_HREF = re.compile(r"""href\s*=\s*["']([^"'<>]*?ie_data\.xls(?:[?#][^"'<>]*)?)["']""", re.I)
_XLS_ANY = re.compile(r"""((?:https?:)?//[^\s"'<>]+?ie_data\.xls(?:\?[^\s"'<>]*)?)(?![\w.])""", re.I)
_MONTH_RE = re.compile(r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
                       r"Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\b")
_MONTHS = {m: i for i, m in enumerate(("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"), 1)}


def discover_shiller_url(html_text) -> str | None:
    """The ie_data.xls link on shillerdata.com (protocol-relative, relative or absolute), or None."""
    txt = str(html_text or "")
    m = _XLS_HREF.search(txt) or _XLS_ANY.search(txt.replace("\\/", "/"))
    if not m:
        return None
    link = html.unescape(m.group(1)).strip()
    if link.startswith("//"):
        return "https:" + link
    return urllib.parse.urljoin(SHILLER_PAGE, link)


def parse_shiller_date(raw) -> str | None:
    """Shiller's YYYY.MM date (a float: 2026.1 is October, 2026.01 January) as 'YYYY-MM-01', or None."""
    d = C.num(raw)
    if d is None:
        return None
    year = int(d)
    month = int(round((d - year) * 100))
    if not (1700 <= year <= 2300 and 1 <= month <= 12):
        return None
    return f"{year:04d}-{month:02d}-01"


def _norm(x) -> str:
    return " ".join(x.split()).lower() if isinstance(x, str) else ""


def _cell(row, j):
    return row[j] if j is not None and 0 <= j < len(row) else ""


def _shiller_columns(rows) -> tuple[int, dict]:
    """(header row index, column of each field) from the first row naming Date, P, D, E and CPI."""
    for i, row in enumerate(rows):
        cells = [_norm(x) for x in row]
        if not all(n in cells for n in ("date", "p", "d", "e", "cpi")):
            continue
        above = rows[max(0, i - 3):i]

        def label(j, cells=cells, above=above):
            return " ".join([_norm(_cell(r, j)) for r in above] + [cells[j]]).split()

        cols = {n: cells.index(n) for n in ("date", "p", "d", "e", "cpi")}
        cols["real"] = next((j for j, c in enumerate(cells)
                             if c == "real price" or (c == "price" and "real" in label(j) and "total" not in label(j))), None)
        cols["cape"] = next((j for j, c in enumerate(cells) if c in ("cape", "p/e10")), None)
        missing = [n for n in ("real", "cape") if cols[n] is None]
        if missing:
            raise C.CompositeError("Robert Shiller's ie_data.xls header has no " + " or ".join(
                {"real": "Real Price", "cape": "CAPE"}[n] for n in missing) + " column.", kind="upstream")
        return i, cols
    raise C.CompositeError("Robert Shiller's ie_data.xls has no Date / P / D / E / CPI header row.", kind="upstream")


def _footnote_months(cells) -> set[int]:
    out = set()
    for c in cells:
        if isinstance(c, str):
            out.update(_MONTHS[m[:3]] for m in _MONTH_RE.findall(c))
    return out


def parse_shiller_rows(rows) -> dict[str, list[tuple[str, float, bool]]]:
    """The 16 Shiller-backed series {key: [(iso, value, is_est)]} from the rows of ie_data.xls's "Data" sheet."""
    rows = [list(r) for r in (rows or [])]
    hdr, cols = _shiller_columns(rows)
    body = rows[hdr + 1:]
    dated, last = [], -1
    for n, row in enumerate(body):
        iso = parse_shiller_date(_cell(row, cols["date"]))
        if iso is not None:
            dated.append((iso, row))
            last = n
    if not dated:
        raise C.CompositeError("Robert Shiller's ie_data.xls has no monthly rows.", kind="upstream")
    # footnotes under the last month ("Dec price is Dec 3rd close", "Nov/Dec CPI estimated") mark recent months
    foot = body[last + 1:]
    p_months = _footnote_months(_cell(r, cols["p"]) for r in foot)
    cpi_months = _footnote_months(_cell(r, cols["cpi"]) for r in foot)
    newest = max(int(d[:4]) * 12 + int(d[5:7]) for d, _ in dated)

    monthly: dict[str, dict[str, tuple[float, bool]]] = {b: {} for b in SHILLER_BASIS}

    def put(base, iso, val, est):
        if val is not None and iso not in monthly[base]:
            monthly[base][iso] = (val, bool(est))

    for iso, row in dated:
        recent = newest - (int(iso[:4]) * 12 + int(iso[5:7])) < 12
        p_est = recent and int(iso[5:7]) in p_months
        real_est = p_est or (recent and int(iso[5:7]) in cpi_months)
        p, d, e = (C.num(_cell(row, cols[k])) for k in ("p", "d", "e"))
        real, cape = C.num(_cell(row, cols["real"])), C.num(_cell(row, cols["cape"]))
        put("pe", iso, p / e if p is not None and e is not None and e > 0 else None, p_est)
        put("shiller_pe", iso, cape, real_est)
        put("dividend_yield", iso, d / p * 100 if p is not None and p > 0 and d is not None and d >= 0 else None, p_est)
        put("earnings_yield", iso, e / p * 100 if p is not None and p > 0 and e is not None else None, p_est)
        put("earnings", iso, e, False)
        put("dividend", iso, d, False)
        put("real_price", iso, p, p_est)
        put("inflation_adjusted_price", iso, real, real_est)

    out = {}
    for base, pts in monthly.items():
        series = [(iso, pts[iso][0], pts[iso][1]) for iso in sorted(pts)]
        out[f"{base}_month"] = series
        out[f"{base}_year"] = [pt for pt in series if pt[0][5:7] == "01"]
    return out


def parse_shiller_workbook(raw_bytes) -> dict[str, list[tuple[str, float, bool]]]:
    """parse_shiller_rows over the "Data" sheet of ie_data.xls (read with xlrd; error and boolean cells read as blank)."""
    try:
        import xlrd
    except ImportError:
        raise C.CompositeError("Reading Robert Shiller's ie_data.xls needs the xlrd package, which is not installed.",
                               kind="unavailable") from None
    keep = (xlrd.XL_CELL_NUMBER, xlrd.XL_CELL_TEXT)
    try:
        book = xlrd.open_workbook(file_contents=bytes(raw_bytes or b""))
        if "Data" not in book.sheet_names():
            raise C.CompositeError("Robert Shiller's ie_data.xls has no 'Data' sheet.", kind="upstream")
        sheet = book.sheet_by_name("Data")
        rows = [[cell.value if cell.ctype in keep else "" for cell in sheet.row(i)] for i in range(sheet.nrows)]
    except C.CompositeError:
        raise
    except Exception as e:  # noqa: BLE001 - xlrd raises many types on a damaged or non-xls file
        raise C.CompositeError(f"Robert Shiller's ie_data.xls could not be read ({type(e).__name__}).", kind="upstream") from None
    return parse_shiller_rows(rows)


def _shiller_fetch(url: str, parse: str, accept: str):
    try:
        return C.fetch(url, provider="shiller", parse=parse, headers={"Accept": accept})
    except C.CompositeError as e:
        status = getattr(e, "http_status", None)
        msg = f"shillerdata.com returned HTTP {status}." if status else (
            "shillerdata.com did not answer in time." if e.kind == "timeout" else str(e))
        raise C.CompositeError(msg, kind=e.kind, retry_after=e.retry_after) from None


def load_shiller() -> dict[str, list[list]]:
    """Find ie_data.xls on shillerdata.com, download it and parse every Shiller-backed series."""
    page = _shiller_fetch(SHILLER_PAGE, "text", "text/html,application/xhtml+xml")
    url = discover_shiller_url(page)
    if not url:
        raise C.CompositeError("shillerdata.com no longer links ie_data.xls.", kind="upstream")
    series = parse_shiller_workbook(_shiller_fetch(url, "bytes", "application/vnd.ms-excel,*/*"))
    return {k: [[d, v, est] for d, v, est in pts] for k, pts in series.items()}


def shiller_series() -> dict:
    """Every Shiller-backed series, from one ie_data.xls download cached on disk for 12 h."""
    return C.cached_disk("shiller_ie_data", 12 * 3600, load_shiller)


def _shiller_fallback(key: str, err: C.CompositeError) -> list[tuple[str, float, bool]]:
    """multpl.com failed for `key`: answer from Shiller's ie_data.xls (noted as a fallback), or raise saying why not."""
    why = str(err).rstrip(".") or "multpl.com did not answer"
    label = SERIES[key][0]
    if key not in SHILLER_SERIES:
        raise C.CompositeError(f"multpl.com is unavailable ({why}), and Robert Shiller's dataset (the fallback) does not "
                               f"cover {label}.", kind=err.kind, retry_after=err.retry_after) from None
    try:
        data = shiller_series()
    except C.CompositeError as e2:
        raise C.CompositeError(f"multpl.com is unavailable ({why}), and the Robert Shiller fallback failed too: {e2}",
                               kind=err.kind or e2.kind, retry_after=err.retry_after) from None
    rows = data.get(key) or []
    if not rows:
        raise C.CompositeError(f"multpl.com is unavailable ({why}), and Robert Shiller's ie_data.xls has no {label} rows.",
                               kind="upstream")
    C.note_fallback(SHILLER_FALLBACK, "multpl.com is unavailable just now")
    _mark(key, "shiller")
    return [(str(r[0]), float(r[1]), bool(r[2])) for r in rows]


def _parse_keys(series_name) -> list[str]:
    if series_name is None:
        return list(DEFAULT_SERIES)
    if isinstance(series_name, (list, tuple)):
        parts = [str(x).strip() for x in series_name if str(x).strip()]
    else:
        parts = [x.strip() for x in str(series_name).split(",") if x.strip()]
    if not parts:
        return list(DEFAULT_SERIES)
    valid = [k for k in dict.fromkeys(parts) if k in SERIES]
    if not valid:
        raise C.CompositeError(f"Unknown S&P 500 series: {', '.join(parts)}.")
    return valid[:4]


def static_sources(series_name=None) -> list[dict]:
    try:
        keys = _parse_keys(series_name)
    except C.CompositeError:
        keys = list(DEFAULT_SERIES)
    return [C.src("multpl.com", f"{SERIES[k][0]} — {SERIES[k][4]}", BASE_URL + SERIES[k][1]) for k in keys]


def _fmt_val(val: float, unit: str) -> str:
    if unit == "x":
        return f"{val:.1f}x"
    if unit == "%":
        return f"{val:.2f}%"
    return f"${val:,.2f}"


def _axis_style(axis: dict, unit: str, label: str):
    if unit == "x":
        axis["ticksuffix"] = "x"
    elif unit == "%":
        axis["ticksuffix"] = "%"
    elif unit == "USD":
        axis["tickprefix"] = "$"
    axis["title"] = {"text": label, "font": {"size": 10}}


def chart(series_name="pe_month,shiller_pe_month", range="50Y", today=None, **_):
    """Build a Plotly chart + W5 envelope for up to 4 S&P 500 valuation series (at most 2 units)."""
    keys = _parse_keys(series_name)
    rng = str(range or "50Y").upper()
    rng = rng if rng in RANGES else "50Y"
    units = list(dict.fromkeys(SERIES[k][2] for k in keys))
    if len(units) > 2:
        raise C.CompositeError("Pick series with at most two different units (e.g. multiples in x and yields in %).")

    today = today or dt.date.today()
    today_iso = today.isoformat()
    months = RANGES[rng]
    cutoff = C.minus_months(today, months).isoformat() if months is not None else ""

    traces = []
    latest_dates = []
    plotted = []                    # (key, last date) per trace
    any_est = False
    served: dict[str, str] = {}
    token = _SERVED.set(served)
    try:
        with C.cf.ThreadPoolExecutor(max_workers=len(keys)) as ex:         # one page per series: asked together, not in turn
            fetched = list(zip(keys, ex.map(fetch_series, keys)))
    finally:
        _SERVED.reset(token)
    for i, (key, rows) in enumerate(fetched):
        label, _, unit, _, _ = SERIES[key]
        pts = [(r[0], r[1], r[2]) for r in rows if r[0] <= today_iso and (not cutoff or r[0] >= cutoff)]
        if not pts:
            continue
        last_d, last_v, last_est = pts[-1]
        latest_dates.append(last_d)
        plotted.append((key, last_d))
        any_est = any_est or any(est for _, _, est in pts)
        suffix = " (est.)" if last_est else ""
        trace = {
            "type": "scatter",
            "mode": "lines",
            "name": f"{label}  {_fmt_val(last_v, unit)}{suffix}",
            "x": [d for d, _, _ in pts],
            "y": [round(v, 4) for _, v, _ in pts],
            "line": {"width": 2, "color": C.PALETTE[i]},
            "hovertemplate": (
                "%{y:.2f}" + ("x" if unit == "x" else "%" if unit == "%" else "")
                if unit != "USD" else "$%{y:,.2f}"
            ) + f"<extra>{label}</extra>",
        }
        if len(units) == 2 and unit == units[1]:
            trace["yaxis"] = "y2"
        traces.append(trace)

    if not traces:
        raise C.CompositeError("No S&P 500 valuation data fell inside the selected range.")

    as_of = max(latest_dates)
    lagging = []                    # a series that ends before the newest one says where it stops
    for trace, (key, last_d) in zip(traces, plotted):
        if last_d[:7] < as_of[:7]:
            trace["name"] += f" (to {last_d[:7]})"
            lagging.append(f"{SERIES[key][0]} to {last_d[:7]}")
    fallback = any(served.get(k) == "shiller" for k in keys)
    lay = C._layout(len(keys) > 1 or len(traces) > 1)
    unit_names = {"x": "multiple (x)", "%": "percent (%)", "USD": "USD"}
    _axis_style(lay["yaxis"], units[0], unit_names.get(units[0], units[0]))
    if len(units) == 2:
        y2 = {"overlaying": "y", "side": "right", "showgrid": False, "zeroline": True, "automargin": True}
        _axis_style(y2, units[1], unit_names.get(units[1], units[1]))
        lay["yaxis2"] = y2
    note = (f"S&P 500 · {as_of}" + "".join(f" · {x}" for x in lagging) + (" · † current estimate" if any_est else "")
            + (" · Robert Shiller data (multpl.com unavailable)" if fallback else ""))
    lay["annotations"] = [C._note(note)]

    def source(k):
        if served.get(k) == "shiller":
            return C.src(SHILLER_NAME, f"{SERIES[k][0]} — {SHILLER_BASIS[k.rsplit('_', 1)[0]]} (ie_data.xls)", SHILLER_PAGE)
        return C.src("multpl.com", f"{SERIES[k][0]} — {SERIES[k][4]}", BASE_URL + SERIES[k][1])

    def convention(k):
        if served.get(k) == "shiller":
            return f"{SERIES[k][0]} ({SERIES[k][2]}): Robert Shiller ie_data.xls, {SHILLER_BASIS[k.rsplit('_', 1)[0]]}"
        return f"{SERIES[k][0]} ({SERIES[k][2]}): {SERIES[k][4]}"

    return {
        "data": traces,
        "layout": lay,
        "sources": [source(k) for k in keys],
        "as_of": as_of,
        "convention": "; ".join(dict.fromkeys(convention(k) for k in keys)),
        "controls": {"freq": "monthly", "ranges": list(RANGES), "range": rng},
    }
