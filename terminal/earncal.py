"""Earnings calendar from Investing.com, Nasdaq when Investing.com does not answer (/x/earnings_calendar).

Investing.com's calendar service (probed 2026-12-12): one POST per page with dateFrom / dateTo (calendar days),
currentTab=custom, limit_from (the page number) and one country[] per country (Investing.com's own ids). A page holds
whole days (a peak-season day alone runs to ~3,500 rows, ~3 MB). The next page is asked with the answer's
last_time_scope (midnight UTC of the last day sent) and lists the days after it, but only those before dateTo: the
first page includes dateTo, later pages do not. So the service is asked up to the day after the window, paging stops
once the window's last day has been sent, and the rows are cut to the window.

Report dates are calendar days as the source lists them (the company's reporting day, no time conversion); the Days
chips count New York days, as on the economic calendar (econcal.window_dates). Reporting time is only "before the
open" or "after the close" (data-value 1 or 3); anything else is blank.

Figures are as published: EPS and revenue (actual and consensus) and market capitalisation. Currencies were checked
against Yahoo Finance on 2026-12-12 and are declared only where they held (never inferred):
  - Japanese listings: EPS, revenue and market cap in yen (Sekisui House 1928: EPS 57.75, market cap 2.1T; AIN
    Holdings 9627: EPS 84.5, market cap 198.07B; Mitsui High-tec 6966: EPS 23.53).
  - U.S. listings: market cap in U.S. dollars, ADRs included (EHang 207.82M, Sekisui House ADR 13.02B, Tuniu
    41.06M). EPS and revenue are not always in dollars: EHang's are in yuan (revenue consensus 147.86M against
    Yahoo's CNY 138.29M), the Sekisui House ADR's in dollars. They carry no currency, said in a note.
  - Elsewhere: not uniform (a London line of a Danish company is quoted in kroner, Costco's London line in dollars):
    no currency.
Surprises are unit-free: (actual - consensus) / |consensus|. Beat and miss are Investing.com's own rating (its colour).
U.S. results are set against the SEC: one EDGAR full-text search (two or three pages at most) for the Form 8-Ks of the largest companies that
reported in the last days (CONFIRM_MAX, CONFIRM_DAYS), never one request per company. sec_filed is the day an 8-K with item 2.02 (results) was
filed within a day before to four days after the report date, release_url its exhibit 99.1 (or 99.01, 99). A filing day is not the hour of the
release, and the EPS above stays the source's own, often adjusted: no figure is read from the filing.
Known gaps: Investing.com leaves out some small caps on light days (Nasdaq lists more), and dates far ahead are
projections that often differ from Nasdaq's.
"""

from __future__ import annotations

import concurrent.futures as _cf
import contextvars
import datetime as dt
import re
import urllib.parse
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser

import composite as C
import econcal
import keydev
from composite.equity import offerings, sec_events

URL = "https://www.investing.com/earnings-calendar/Service/getCalendarFilteredData"
PAGE = "https://www.investing.com/earnings-calendar/"
NASDAQ_PAGE = "https://www.nasdaq.com/market-activity/earnings"
NY = econcal.NY
MAX_PAGES = 10                  # a page holds whole days: a 14-day window fits; more is marked partial, never cut silently
MIN_LEFT_S = 6.0                # a page of a busy day takes a few seconds: none is started with less time left
TTL = 600                       # actuals arrive during the day
DEFAULT_COUNTRY = "United States"
ALL = ("", "all", "*")

# Investing.com's country ids (the earnings calendar's own filter list, 2026-12-12)
COUNTRY_IDS = {
    "Argentina": 29, "Brazil": 32, "Canada": 6, "Chile": 27, "Colombia": 122, "Costa Rica": 15, "Jamaica": 119, "Mexico": 7,
    "Peru": 125, "United States": 5, "Venezuela": 138, "Australia": 25, "Bangladesh": 47, "China": 37, "Hong Kong": 39,
    "India": 14, "Indonesia": 48, "Japan": 35, "Kazakhstan": 102, "Malaysia": 42, "Mongolia": 139, "New Zealand": 43,
    "Pakistan": 44, "Philippines": 45, "Singapore": 36, "South Korea": 11, "Sri Lanka": 162, "Taiwan": 46, "Thailand": 41,
    "Vietnam": 178, "Austria": 54, "Belgium": 34, "Bosnia-Herzegovina": 174, "Bulgaria": 70, "Croatia": 113, "Cyprus": 107,
    "Czech Republic": 55, "Denmark": 24, "Estonia": 89, "Euro Zone": 72, "Finland": 71, "France": 22, "Germany": 17,
    "Greece": 51, "Hungary": 93, "Iceland": 106, "Ireland": 33, "Italy": 10, "Latvia": 97, "Lithuania": 96, "Luxembourg": 103,
    "Malta": 109, "Montenegro": 247, "Netherlands": 21, "Norway": 60, "Poland": 53, "Portugal": 38, "Romania": 100,
    "Russia": 56, "Serbia": 238, "Slovakia": 90, "Slovenia": 112, "Spain": 26, "Sweden": 9, "Switzerland": 12,
    "Türkiye": 63, "Ukraine": 61, "United Kingdom": 4, "Bahrain": 145, "Egypt": 59, "Iraq": 66, "Israel": 23,
    "Jordan": 92, "Kuwait": 94, "Lebanon": 68, "Oman": 87, "Palestinian Territory": 193, "Qatar": 170, "Saudi Arabia": 52,
    "United Arab Emirates": 143, "Botswana": 163, "Cote D'Ivoire": 78, "Kenya": 57, "Malawi": 111, "Mauritius": 188,
    "Morocco": 105, "Namibia": 172, "Nigeria": 20, "Rwanda": 80, "South Africa": 110, "Tanzania": 85, "Tunisia": 202,
    "Uganda": 123, "Zambia": 84, "Zimbabwe": 75,
}
ALIASES = {"us": "United States", "u.s.": "United States", "usa": "United States", "united states of america": "United States",
           "uk": "United Kingdom", "u.k.": "United Kingdom", "great britain": "United Kingdom", "euro area": "Euro Zone",
           "eurozone": "Euro Zone", "korea": "South Korea", "turkey": "Türkiye", "uae": "United Arab Emirates"}
_BY_LOWER = {k.lower(): k for k in COUNTRY_IDS}

TIMES = {"1": "Before market open", "3": "After market close"}
FIGURE_CCY = {"Japan": "JPY"}                               # EPS and revenue (checked, see the module docstring)
CAP_CCY = {"United States": "USD", "Japan": "JPY"}          # market cap
NOTE_FIGURES = ("EPS and revenue are as Investing.com publishes them and carry no currency where Ccy is blank: most U.S. "
                "listings are quoted in U.S. dollars, but some foreign companies listed in the U.S. in their reporting "
                "currency (EHang: yuan), and a listing outside the home market often in the company's own currency.")
NOTE_CAP = ("Market caps carry no currency outside U.S. and Japanese listings: Investing.com quotes some in the listing's "
            "currency, others in the company's.")
NOTE_EARLY = ("Results already out for {n} dated after today ({names}): Investing.com's date is likely later than the "
              "actual report; the figures are as published.")

_EPS = re.compile(r"\bpid-(\d+)-(\d{4}-\d{2}-\d{2})-(\d{2})(\d{4})-eps_actual\b")
_AMOUNT = re.compile(r"^(-?(?:\d[\d,]*)?\.?\d+)([KMBT]?)$")
_SCALE = {"": 1, "K": 10 ** 3, "M": 10 ** 6, "B": 10 ** 9, "T": 10 ** 12}
_DAY = re.compile(r"([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})\s*$")
_MONTHS = {m: i for i, m in enumerate(("january", "february", "march", "april", "may", "june", "july", "august", "september",
                                       "october", "november", "december"), 1)}
_US_PLAIN = re.compile(r"^[A-Z][A-Z0-9]{0,5}$")
_US_CLASS = re.compile(r"^([A-Z]{1,5})([a-z])$")             # HEIa, LENb: share classes
_US_DOTTED = re.compile(r"^([A-Z]{1,5})[./]([A-Z])$")        # BRK.B, BF/B
_JP_CODE = re.compile(r"^\d[0-9A-Z]\d[0-9A-Z]$")              # 4194, 278A: Tokyo securities codes
_WS = re.compile(r"\s+")


def _txt(s) -> str:
    return _WS.sub(" ", str(s or "").replace("\xa0", " ")).strip()


def amount(text):
    """A figure as Investing.com prints it ("1.64", "-0.6392", "1,022.45B", "769.89K") -> float; "--" or blank -> None."""
    t = _WS.sub("", str(text or "").replace("\xa0", " ")).lstrip("/")
    m = _AMOUNT.match(t)
    if not m:
        return None
    try:
        return float(Decimal(m.group(1).replace(",", "")) * _SCALE[m.group(2)])
    except InvalidOperation:
        return None


def surprise(actual, est):
    """(actual - consensus) / |consensus|, a fraction; None without both figures or with a zero consensus."""
    if actual is None or est is None or est == 0:
        return None
    return round((actual - est) / abs(est), 6)


def _day_of(text):
    m = _DAY.search(_txt(text))
    if not m or m.group(1).lower() not in _MONTHS:
        return None
    try:
        return dt.date(int(m.group(3)), _MONTHS[m.group(1).lower()], int(m.group(2))).isoformat()
    except ValueError:
        return None


def terminal_symbol(ticker, country):
    """Investing.com's ticker -> the terminal's (Yahoo Finance spelling), only where it is unambiguous: U.S. listings
    (share classes HEIa -> HEI-A) and Tokyo codes (4194 -> 4194.T). None elsewhere."""
    t = str(ticker or "").strip()
    if country == "United States":
        if _US_PLAIN.match(t):
            return t
        m = _US_CLASS.match(t) or _US_DOTTED.match(t)
        return f"{m.group(1)}-{m.group(2).upper()}" if m else None
    if country == "Japan" and _JP_CODE.match(t):
        return t + ".T"
    return None


class _Rows(HTMLParser):
    """Rows of the service's HTML: day headers (td.theDay) and one tr per report, kept as their cells."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows: list[dict] = []
        self.day: str | None = None
        self.row: dict | None = None
        self.cell: dict | None = None
        self.day_text: list | None = None
        self.in_link = False

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "tr":
            self.row = {"day": self.day, "cells": []}
        elif tag == "td":
            if "theDay" in a.get("class", "").split():
                self.day_text, self.cell = [], None
            elif self.row is not None:
                self.cell = {"cls": a.get("class", ""), "attrs": a, "text": [], "link": [], "spans": []}
        elif self.cell is not None:
            if tag == "span":
                self.cell["spans"].append(a)
            elif tag == "a":
                self.in_link = True

    def handle_endtag(self, tag):
        if tag == "a":
            self.in_link = False
        elif tag == "td":
            if self.day_text is not None:
                self.day = _day_of("".join(self.day_text)) or self.day
                self.day_text = None
                if self.row is not None:
                    self.row["day"] = self.day
            elif self.cell is not None and self.row is not None:
                self.cell["text"] = _txt("".join(self.cell["text"]))
                self.cell["link"] = _txt("".join(self.cell["link"]))
                self.row["cells"].append(self.cell)
            self.cell = None
        elif tag == "tr":
            if self.row is not None and self.row["cells"]:
                self.rows.append(self.row)
            self.row = None

    def handle_data(self, data):
        if self.day_text is not None:
            self.day_text.append(data)
        elif self.cell is not None:
            self.cell["text"].append(data)
            if self.in_link:
                self.cell["link"].append(data)


def _rated(cell, actual, est):
    cls = cell["cls"].split()
    if "greenFont" in cls:
        return "Beat"
    if "redFont" in cls:
        return "Miss"
    return "In line" if actual is not None and actual == est else ""


def parse_rows(fragment: str) -> list[dict]:
    """The service's HTML fragment -> one dict per report (with `id`, Investing.com's pair id, for de-duplication)."""
    p = _Rows()
    p.feed(fragment or "")
    p.close()
    out = []
    for r in p.rows:
        cells = r["cells"]
        at = next((i for i, c in enumerate(cells) if _EPS.search(c["cls"])), None)
        comp = next((c for c in cells if "earnCalCompany" in c["cls"].split()), None)
        if at is None or comp is None:
            continue
        pid, day, mm, yyyy = _EPS.search(cells[at]["cls"]).groups()
        flag = next((c for c in cells if "flag" in c["cls"].split()), None)
        country = next((_txt(s.get("title")) for s in (flag or {}).get("spans", []) if s.get("title")), "")
        nxt = lambda i: cells[i + 1] if i + 1 < len(cells) and "leftStrong" in cells[i + 1]["cls"].split() else None  # noqa: E731
        rev_at = next((i for i, c in enumerate(cells) if c["cls"].split() and c["cls"].split()[-1].endswith("-rev_actual")), None)
        cap = next((c for c in cells[at:] if c["cls"].split() == ["right"]), None)
        tcell = next((c for c in cells if "time" in c["cls"].split()), None)
        eps_act, eps_est = amount(cells[at]["text"]), amount((nxt(at) or {}).get("text"))
        rev_act = amount(cells[rev_at]["text"]) if rev_at is not None else None
        rev_est = amount((nxt(rev_at) or {}).get("text")) if rev_at is not None else None
        mcap = amount((cap or {}).get("text"))
        ticker = comp["link"]
        out.append({
            "id": pid, "report_date": day or r["day"], "symbol": terminal_symbol(ticker, country), "ticker": ticker,
            "name": _txt(comp["attrs"].get("title")) or comp["text"], "country": country,
            "reporting_time": TIMES.get((tcell or {}).get("attrs", {}).get("data-value", ""), ""),
            "eps_consensus": eps_est, "eps_actual": eps_act, "eps_surprise": surprise(eps_act, eps_est),
            "eps_result": _rated(cells[at], eps_act, eps_est),
            "revenue_consensus": rev_est, "revenue_actual": rev_act, "revenue_surprise": surprise(rev_act, rev_est),
            "revenue_result": _rated(cells[rev_at], rev_act, rev_est) if rev_at is not None else "",
            "currency": FIGURE_CCY.get(country, ""), "market_cap": mcap, "mcap_currency": CAP_CCY.get(country, ""),
            "period_ending": f"{yyyy}-{mm}" if 1 <= int(mm) <= 12 else "",
        })
    return out


def _scope_day(v):
    """last_time_scope (seconds, midnight UTC of the last day a page sent) -> that day; None when absent."""
    if isinstance(v, bool) or v in (None, ""):
        return None
    try:
        return dt.datetime.fromtimestamp(int(v), dt.timezone.utc).date()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def fetch_investing(start: dt.date, end: dt.date, ids=()) -> list[dict]:
    """Every report from start to end (calendar days) for these country ids (none: every country), page by page."""
    rows, seen = [], set()
    lo, hi = start.isoformat(), end.isoformat()
    scope, through = None, None                     # the last page's last_time_scope, and the last day read in full

    def cut():
        return [r for r in rows if lo <= r["report_date"] <= hi]

    def short(why):
        first = max(start, through + dt.timedelta(days=1)) if through else start
        return C.Partial(cut(), missing=[f"Investing.com reports from {first.isoformat()} to {hi} ({why})"])

    for page in range(MAX_PAGES):
        left = C.time_left()
        if page and left is not None and left < MIN_LEFT_S:
            return short("no time left to ask for more")
        form = [("dateFrom", lo), ("dateTo", (end + dt.timedelta(days=1)).isoformat()), ("currentTab", "custom"), ("limit_from", str(page))]
        if scope is not None:
            form.append(("last_time_scope", str(scope)))
        form += [("country[]", str(i)) for i in ids]
        try:
            j = C.fetch(URL, provider="investing", parse="json", data=urllib.parse.urlencode(form).encode(),
                        headers={"X-Requested-With": "XMLHttpRequest", "Content-Type": "application/x-www-form-urlencoded",
                                 "Referer": PAGE, "Origin": "https://www.investing.com"})
        except C.CompositeError as e:
            if page:                                # a later page failed: the days before it are still right
                return short("a later page did not load")
            status = getattr(e, "http_status", None)
            msg = f"Investing.com refused the earnings calendar request (HTTP {status})." if status else (
                "Investing.com did not answer in time." if e.kind == "timeout" else str(e))
            raise C.CompositeError(msg, kind=e.kind, retry_after=e.retry_after) from None
        if not isinstance(j, dict) or "data" not in j:
            if page:
                return short("a later page did not load")
            raise C.CompositeError("Investing.com answered without an earnings calendar.", kind="upstream")
        got = parse_rows(j.get("data") or "")
        for r in got:
            key = (r.pop("id"), r["report_date"])
            if key not in seen:
                seen.add(key)
                rows.append(r)
        # bind_scroll_handler is no guide: it is false on a page followed by more days (every country, 2026-12-10..16:
        # page 0 sends the 10th and 11th only, page 1 the 14th to the 16th). Paging stops on an empty page (no
        # reports after the last day sent) or once the window's last day has been sent. A true empty page says
        # last_time_scope false (probed 2026-12-12); an empty page without it, or one counting rows none of which
        # could be read, is a throttle or a changed page: never taken as the end.
        if not got:
            if j.get("last_time_scope") is False and not j.get("rows_num"):
                break
            if page:
                return short("a later page came back unreadable")
            raise C.CompositeError("Investing.com answered with an earnings calendar it could not read.", kind="upstream")
        last = _scope_day(j.get("last_time_scope"))
        if last is None:                            # rows without the day they reach: the rest cannot be asked for
            return short("the source did not say which days it sent")
        if through is not None and last <= through:  # no progress: asking again would repeat the same page
            return short("the source repeated a page")
        through = last
        if last >= end:
            break
        scope = j.get("last_time_scope")
    else:
        return short(f"more than {MAX_PAGES} pages")
    return cut()


def countries(country):
    """The country parameter -> (names, Investing.com ids); ([], []) = every country. None = the U.S. (the card's default)."""
    if country is None:
        return [DEFAULT_COUNTRY], [COUNTRY_IDS[DEFAULT_COUNTRY]]
    raw = [s.strip() for s in str(country).split(",") if s.strip()]
    if not raw or any(s.lower() in ALL for s in raw):
        return [], []
    names, bad = [], []
    for s in raw:
        name = _BY_LOWER.get(s.lower()) or ALIASES.get(s.lower())
        if name is None:
            bad.append(s)
        elif name not in names:
            names.append(name)
    if bad:
        raise C.CompositeError(f"Give countries by name, e.g. United States, Japan, United Kingdom, Euro Zone, or all "
                               f"(unknown: {', '.join(bad)}).", kind="input")
    return names, [COUNTRY_IDS[n] for n in names]


def _keep(rows, names):
    if not names:
        return list(rows)
    want = {n.lower() for n in names} | {a for a, n in ALIASES.items() if n in names}
    return [r for r in rows if r["country"].lower() in want]


NASDAQ_TIMES = {"pre-market": "Before market open", "after-hours": "After market close"}


def _float(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and f not in (float("inf"), float("-inf")) else None


def _nasdaq(start: dt.date, end: dt.date) -> list[dict]:
    """Nasdaq's calendar through the backend (U.S. listings; it prints EPS and market cap in dollars)."""
    raw = C.api(C.V5, "equity/calendar/earnings", provider="nasdaq", start_date=start.isoformat(), end_date=end.isoformat()) or []
    lo, hi = start.isoformat(), end.isoformat()
    out = []
    for r in raw if isinstance(raw, list) else []:
        day = str(r.get("report_date") or "")[:10]
        sym = str(r.get("symbol") or "").strip().upper()
        if not (lo <= day <= hi) or not sym:
            continue
        m = _US_DOTTED.match(sym)
        est, act, cap = _float(r.get("eps_consensus")), _float(r.get("eps_actual")), _float(r.get("market_cap"))
        out.append({
            "report_date": day, "symbol": f"{m.group(1)}-{m.group(2)}" if m else sym, "ticker": sym,
            "name": _txt(r.get("name")), "country": DEFAULT_COUNTRY,
            "reporting_time": NASDAQ_TIMES.get(str(r.get("reporting_time") or "").lower(), ""),
            "eps_consensus": est, "eps_actual": act, "eps_surprise": surprise(act, est), "eps_result": "",
            "revenue_consensus": None, "revenue_actual": None, "revenue_surprise": None, "revenue_result": "",
            "currency": "USD", "market_cap": cap, "mcap_currency": "USD", "period_ending": str(r.get("period_ending") or "")[:7],
        })
    return out


INVESTING_SRC = C.src("Investing.com", "earnings calendar (report dates; EPS and revenue, actual and consensus, as published; market cap)", PAGE)
NASDAQ_SRC = C.src("Nasdaq", "earnings calendar (U.S. listings: report dates, consensus and reported EPS, market cap)", NASDAQ_PAGE)


SEC_SRC = C.src("SEC EDGAR", "Form 8-K, item 2.02, and its exhibit 99 (full-text search index): that results were filed, no figure", "https://www.sec.gov/edgar/search/#/forms=8-K")


def static_sources(name=None, p=None) -> list[dict]:
    return [INVESTING_SRC]


# ---------------------------------------------------------------- the results filing at the SEC
CONFIRM_DAYS = 7
CONFIRM_MAX = 40
CONFIRM_PAGES = 3
CONFIRM_WAIT_S = 6.0                # the calendar never waits longer for it; the answer is kept for the next request
_confirm_pool = _cf.ThreadPoolExecutor(max_workers=2, thread_name_prefix="earnings-8k")


def results_filings(symbols, start, end):
    """{symbol: [(day filed, exhibit 99 URL or None), ...]} of the 8-Ks with item 2.02 these companies filed from start to end."""
    by_cik = {}
    for s in symbols:
        cik = sec_events.cik_for(s)
        if cik:
            by_cik.setdefault(cik, []).append(s)
    if not by_cik:
        return {}
    # "Results of Operations and Financial Condition" is the item's own title, and a release has the word too: the exhibits come in the same answer
    query = {"forms": "8-K", "dateRange": "custom", "startdt": start.isoformat(), "enddt": end.isoformat(), "ciks": ",".join(sorted(by_cik)), "q": "results"}
    hits, total = offerings._page(query, 0)
    last = min(total, CONFIRM_PAGES * offerings.PAGE)
    short = lambda: last - len({h.get("_id") for h in hits})                       # noqa: E731
    for at in (*range(offerings.PAGE, last, offerings.PAGE), *range(offerings.PAGE // 2, last, offerings.PAGE)) if last > offerings.PAGE else ():
        if at % offerings.PAGE == 0 or (total == last and short() > 0):                                 # a filing can fall between two pages: read again half a page apart
            hits = hits + offerings._page(query, at)[0]
    lost = False
    if total == last > offerings.PAGE and short() > 0:                             # the companies without one, asked for alone
        got = {cik for h in hits if h["_source"].get("form") == "8-K" for cik in h["_source"].get("ciks") or [] if "2.02" in keydev.parse_items(h["_source"].get("items"))}
        rest = sorted(set(by_cik) - got)
        if rest:
            again, n = offerings._page({**query, "ciks": ",".join(rest)}, 0)
            hits = hits + again
            lost = n > len(again)
    if total > last or lost or (last > offerings.PAGE and short() > 3):            # the servers' counts differ by a few
        C.note_partial(["some SEC 8-K filings"])
    found = {}
    for h in hits:
        x = h.get("_source") or {}
        day = sec_events._iso(x.get("file_date"))
        if x.get("form") == "8-K" and day and x.get("adsh") and "2.02" in keydev.parse_items(x.get("items")):
            f = found.setdefault(x["adsh"], {"day": day, "ciks": x.get("ciks") or [], "docs": []})
            f["docs"].append({"type": str(x.get("file_type") or "").upper(), "url": offerings.document_url(h)})
    out = {}
    for f in found.values():
        exhibit = C.release_exhibit(f["docs"], f["docs"][0]["url"])
        url = exhibit["url"] if exhibit and keydev._DOC.fullmatch(exhibit["url"] or "") else None
        for s in {s for cik in f["ciks"] for s in by_cik.get(cik, ())}:
            out.setdefault(s, []).append((f["day"], url))
    return out


def confirm(rows, base):
    """Set sec_filed and release_url on the rows, for the largest U.S. companies that reported in the last days. True when the SEC was asked and answered."""
    for r in rows:
        r["sec_filed"] = r["release_url"] = None
    first = (base - dt.timedelta(days=CONFIRM_DAYS)).isoformat()
    recent = sorted((r for r in rows if r["country"] == DEFAULT_COUNTRY and r["symbol"] and first <= r["report_date"] <= base.isoformat()
                     and (r["eps_actual"] is not None or r["revenue_actual"] is not None)), key=lambda r: -(r["market_cap"] or 0))[:CONFIRM_MAX]
    if not recent:
        return False
    names = tuple(sorted({r["symbol"] for r in recent}))
    start, end = dt.date.fromisoformat(min(r["report_date"] for r in recent)) - dt.timedelta(days=1), base + dt.timedelta(days=1)
    task = _confirm_pool.submit(contextvars.copy_context().run, C.cached, ("earnings_calendar_8k", names, start, end), TTL, lambda: results_filings(names, start, end))
    try:
        found = task.result(timeout=max(0.05, C.time_left(CONFIRM_WAIT_S)))
    except (C.CompositeError, _cf.TimeoutError):
        C.note_partial(["SEC 8-K filings of results"])
        return False
    for r in recent:
        day = dt.date.fromisoformat(r["report_date"])
        away = lambda f, day=day: (dt.date.fromisoformat(f[0]) - day).days          # noqa: E731
        near = [f for f in found.get(r["symbol"], ()) if -1 <= away(f) <= 4]
        if near:
            # the filing nearest the report date, the later of two as near: preliminary figures come before it
            r["sec_filed"], r["release_url"] = min(near, key=lambda f: (abs(away(f)), -away(f), f[1] is None))
    return True


def calendar(country=None, window=None, day=None, start_date=None, end_date=None, today=None, **_):
    """Earnings reports, soonest first, biggest companies first within a day (market caps compared within one currency:
    U.S. dollars first, unconverted). Which days: `day` (one date), else
    start_date/end_date, else a named `window` (yesterday, today, tomorrow, upcoming = the next 7 days, last_week,
    this_week, next_week). country: names, comma-separated; all = every country (default: United States)."""
    now = dt.datetime.now(NY)
    base = today if isinstance(today, dt.date) else now.date()          # `today`: a test hook (a date)
    if day not in (None, ""):
        start, end = econcal._window(day, day, base)
        shown = "day"
    elif start_date not in (None, "") or end_date not in (None, ""):
        start, end = econcal._window(start_date, end_date, base)
        shown = "range"
    else:
        shown = str(window or "upcoming").lower()
        shown = shown if shown in dict(econcal.WINDOWS) else "upcoming"
        start, end = econcal.window_dates(shown, base)
    names, ids = countries(country)
    sources = [INVESTING_SRC]
    try:
        rows = C.cached(("earnings_calendar", start, end, tuple(ids)), TTL, lambda: fetch_investing(start, end, ids))
    except C.CompositeError as e:
        if names and DEFAULT_COUNTRY not in names:          # Nasdaq lists U.S. listings only: nothing to fall back on
            raise
        try:
            rows = C.cached(("earnings_calendar_nasdaq", start, end), TTL, lambda: _nasdaq(start, end))
        except C.CompositeError:
            raise e from None
        sources = [NASDAQ_SRC]
        C.note_fallback("Nasdaq", str(e))
        if names != [DEFAULT_COUNTRY]:
            C.note_partial(["Investing.com (reports outside the U.S.: Nasdaq lists U.S. listings only)"])
    # each day: market caps compared only within one currency (no conversion): dollars, then the other declared
    # currencies, then caps of no declared currency (by name: their currencies differ, so never ranked); no cap last
    rows = sorted((dict(r) for r in _keep(rows, names)), key=lambda r: (r["report_date"], r["market_cap"] is None, r["mcap_currency"] != "USD",
                                                     not r["mcap_currency"], r["mcap_currency"],
                                                     -(r["market_cap"] or 0) if r["mcap_currency"] else 0, r["name"]))
    if confirm(rows, min(base, now.date()) if today is None else base):
        sources = [*sources, SEC_SRC]
    notes = []
    if any(not r["currency"] and any(r[k] is not None for k in ("eps_consensus", "eps_actual", "revenue_consensus", "revenue_actual")) for r in rows):
        notes.append(NOTE_FIGURES)
    if any(not r["mcap_currency"] and r["market_cap"] is not None for r in rows):
        notes.append(NOTE_CAP)
    # dated by the newest report out (never after today: the source shows some actuals under a later date, said in a
    # note); a window still to come, by when it was asked. Report dates outside the U.S. are the market's own day,
    # which can already have begun (Tokyo's Monday morning is Sunday evening in New York): up to the latest day
    # anywhere (UTC+14) for those rows
    cut_us = min(base, now.date()).isoformat()
    cut_world = min(base + dt.timedelta(days=1), dt.datetime.now(dt.timezone(dt.timedelta(hours=14))).date()).isoformat()
    reported = [r for r in rows if r["eps_actual"] is not None or r["revenue_actual"] is not None]
    early = [r["symbol"] or r["ticker"] or r["name"] for r in reported
             if r["report_date"] > (cut_us if r["country"] == DEFAULT_COUNTRY else cut_world)]
    if early:
        notes.append(NOTE_EARLY.format(n=f"{len(early)} report" + ("s" if len(early) > 1 else ""),
                                       names=", ".join(early[:3]) + (", ..." if len(early) > 3 else "")))
    out_ = [r["report_date"] for r in reported if r["report_date"] <= (cut_us if r["country"] == DEFAULT_COUNTRY else cut_world)]
    answer = {"results": rows, "sources": sources,
              "as_of": max(out_) if out_ else now.strftime("%Y-%m-%dT%H:%M"),
              # the Days chip lit is the one this answer used ("day" / "range": none of the chips)
              "controls": {"window": shown, "day": start.isoformat() if shown == "day" else ""}}
    if notes:
        answer["notes"] = notes
    return answer
