"""Economic calendar from Investing.com, Nasdaq when Investing.com does not answer (/x/econ_calendar).

Owner 2026-12-04: Nasdaq's calendar lists each day's releases under the next day (its page for 2026-12-05 holds the
2026-12-04 payrolls report; the same on nasdaq.com). Investing.com's calendar service is asked in UTC and every time is
turned into New York time here: its own "Eastern" zone (id 8) is a fixed UTC-5 with no daylight saving (July payrolls
at 07:30; probed 2026-12-04). The Nasdaq fallback goes through the backend, where `run_backend.py`
(`install_nasdaq_calendar_date_fix`) corrects the one-day shift.

Values (actual, consensus, previous) are text as the source prints them, with their own units ("92K", "4.5%"):
never parsed into numbers here.
"""

from __future__ import annotations

import datetime as dt
import html
import re
import urllib.parse
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

import composite as C

URL = "https://www.investing.com/economic-calendar/Service/getCalendarFilteredData"
PAGE = "https://www.investing.com/economic-calendar/"
NASDAQ_PAGE = "https://www.nasdaq.com/market-activity/economic-calendar"
NY = ZoneInfo("America/New_York")
UTC_ZONE_ID = "55"              # Investing.com's UTC
PAGE_ROWS = 200                 # rows per page of the calendar service (limit_from = page number)
MAX_PAGES = 12                  # ~2 days a page: a 14-day window fits; more is marked partial, never cut silently
MAX_DAYS = 14                   # longer windows trip Investing.com's rate limit (HTTP 429)
DEFAULT_DAYS = 7                # today and the next 7 days
TTL = 600                       # actuals arrive during the day
IMPORTANCE = {"bull1": "Low", "bull2": "Medium", "bull3": "High"}
LEVELS = {"all": 0, "medium": 2, "high": 3}
IMPORTANCE_OPTIONS = [{"label": "All", "value": "all"}, {"label": "Medium and high", "value": "medium"}, {"label": "High only", "value": "high"}]
_TIME = re.compile(r"^\d{2}:\d{2}$")
_WS = re.compile(r"\s+")


def _txt(s: str) -> str:
    return _WS.sub(" ", html.unescape(s or "").replace("\xa0", " ")).strip()


class _Rows(HTMLParser):
    """Rows of the calendar service's HTML: day headers (`td.theDay`) and events (`tr#eventRowId_*`)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows: list[dict] = []
        self.day: str | None = None         # the day header above (a UTC calendar day)
        self.row: dict | None = None
        self.cell: dict | None = None
        self.in_day = False

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "tr":
            rid = a.get("id", "")
            self.row = {"id": rid[len("eventRowId_"):], "datetime": a.get("data-event-datetime", ""), "day": self.day, "cells": []} \
                if rid.startswith("eventRowId_") else None
        elif tag == "td":
            cls = a.get("class", "")
            if "theDay" in cls.split():
                self.in_day = True
                m = re.match(r"theDay(\d+)$", a.get("id", ""))
                self.day = dt.datetime.fromtimestamp(int(m.group(1)), dt.timezone.utc).date().isoformat() if m else None
            elif self.row is not None:
                self.cell = {"cls": cls, "title": a.get("title", ""), "img": a.get("data-img_key", ""), "id": a.get("id", ""), "text": [], "spans": []}
        elif tag == "span" and self.cell is not None:
            self.cell["spans"].append(a.get("title", ""))

    def handle_endtag(self, tag):
        if tag == "td":
            self.in_day = False
            if self.cell is not None and self.row is not None:
                self.cell["text"] = _txt("".join(self.cell["text"]))
                self.row["cells"].append(self.cell)
            self.cell = None
        elif tag == "tr":
            if self.row is not None:
                self.rows.append(self.row)
            self.row = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell["text"].append(data)


def _cell(cells, pred):
    return next((c for c in cells if pred(c)), None)


def parse_rows(fragment: str) -> list[dict]:
    """The service's HTML fragment -> one dict per event or holiday. `date` is New York time ("YYYY-MM-DD HH:MM"), or a
    plain date for all-day, tentative and holiday rows (the calendar day the source lists them under)."""
    p = _Rows()
    p.feed(fragment or "")
    p.close()
    out = []
    for r in p.rows:
        cells = r["cells"]
        if len(cells) < 4:
            continue
        time_txt = cells[0]["text"]
        flag = _cell(cells, lambda c: "flagCur" in c["cls"])
        country = next((t for t in (flag or {}).get("spans", []) if t), "")
        currency = (flag or {}).get("text", "")
        sent = _cell(cells, lambda c: "sentiment" in c["cls"])
        ev = _cell(cells, lambda c: "event" in c["cls"].split())
        holiday = bool(sent and sent["text"].lower() == "holiday")
        if ev is None or not ev["text"]:
            continue
        stamp = None
        if r["datetime"]:
            try:
                stamp = dt.datetime.strptime(r["datetime"], "%Y/%m/%d %H:%M:%S").replace(tzinfo=dt.timezone.utc)
            except ValueError:
                stamp = None
        if not holiday and stamp is not None and _TIME.match(time_txt):
            date = stamp.astimezone(NY).strftime("%Y-%m-%d %H:%M")
        else:                                   # all day, tentative, holiday: the day it is listed under
            date = stamp.date().isoformat() if stamp is not None else r["day"]
        if not date:
            continue
        act = _cell(cells, lambda c: c["id"].startswith("eventActual_"))
        fore = _cell(cells, lambda c: c["id"].startswith("eventForecast_"))
        prev = _cell(cells, lambda c: c["id"].startswith("eventPrevious_"))
        revised = next((t[len("Revised From "):] for t in (prev or {}).get("spans", []) if t.startswith("Revised From ")), "")
        surprise = {"Better Than Expected": "Better", "Worse Than Expected": "Worse"}.get((act or {}).get("title", ""), "")
        out.append({
            "id": r["id"], "date": date, "country": country, "currency": currency, "event": ev["text"],
            "importance": "Holiday" if holiday else IMPORTANCE.get((sent or {}).get("img", ""), ""),
            "actual": (act or {}).get("text", ""), "consensus": (fore or {}).get("text", ""), "previous": (prev or {}).get("text", ""),
            "revised_from": revised, "vs_consensus": surprise,
            "time_note": "" if _TIME.match(time_txt) or holiday else time_txt,
        })
    return out


# the card's date chips (New York days; weeks run Monday to Sunday)
WINDOWS = [("yesterday", "Yesterday"), ("today", "Today"), ("tomorrow", "Tomorrow"), ("upcoming", "Next 7 days"),
           ("last_week", "Last week"), ("this_week", "This week"), ("next_week", "Next week")]
WINDOW_OPTIONS = [{"label": lab, "value": v} for v, lab in WINDOWS]


NONE_TODAY = "Nothing listed for today with these settings"


def window_dates(window, today: dt.date) -> tuple[dt.date, dt.date]:
    """A named window -> (first day, last day). Unknown or empty: the next 7 days from today."""
    d1 = dt.timedelta(days=1)
    monday = today - dt.timedelta(days=today.weekday())
    return {
        "yesterday": (today - d1, today - d1), "today": (today, today), "tomorrow": (today + d1, today + d1),
        "last_week": (monday - 7 * d1, monday - d1), "this_week": (monday, monday + 6 * d1), "next_week": (monday + 7 * d1, monday + 13 * d1),
    }.get(str(window or "").lower(), (today, today + DEFAULT_DAYS * d1))


def _window(start_date, end_date, today: dt.date) -> tuple[dt.date, dt.date]:
    def day(v, default):
        if v in (None, ""):
            return default
        try:
            return dt.date.fromisoformat(str(v)[:10])
        except ValueError:
            raise C.CompositeError(f"Give dates as YYYY-MM-DD (got {v!r}).", kind="input") from None
    start = day(start_date, today)
    end = day(end_date, start + dt.timedelta(days=DEFAULT_DAYS))
    if end < start:
        raise C.CompositeError("Give an end date on or after the start date.", kind="input")
    if (end - start).days > MAX_DAYS:
        raise C.CompositeError(f"Give a window of at most {MAX_DAYS} days.", kind="input")
    return start, end


def fetch_investing(start: dt.date, end: dt.date) -> list[dict]:
    """Every row from start to end (New York days): UTC days start..end+1 asked page by page, then cut to New York days."""
    rows, seen = [], set()
    lo, hi = start.isoformat(), end.isoformat()

    def short(why):
        # pages run in UTC order: a missing row is no earlier than the newest timed row read (its New York day may be part-read)
        timed = [r["date"][:10] for r in rows if len(r["date"]) > 10]
        day = max(timed) if timed else lo
        return C.Partial([r for r in rows if lo <= r["date"][:10] <= hi], missing=[f"Investing.com releases from {day} on ({why})"])

    for page in range(MAX_PAGES):
        body = urllib.parse.urlencode({"dateFrom": start.isoformat(), "dateTo": (end + dt.timedelta(days=1)).isoformat(),
                                       "timeZone": UTC_ZONE_ID, "timeFilter": "timeOnly", "currentTab": "custom",
                                       "limit_from": page}).encode()
        try:
            j = C.fetch(URL, provider="investing", parse="json", data=body,
                        headers={"X-Requested-With": "XMLHttpRequest", "Content-Type": "application/x-www-form-urlencoded",
                                 "Referer": PAGE, "Origin": "https://www.investing.com"})
        except C.CompositeError as e:
            if rows:                               # a later page failed: the days before it are still right
                return short("a later page did not load")
            status = getattr(e, "http_status", None)
            msg = f"Investing.com refused the calendar request (HTTP {status})." if status else (
                "Investing.com did not answer in time." if e.kind == "timeout" else str(e))
            raise C.CompositeError(msg, kind=e.kind, retry_after=e.retry_after) from None
        if not isinstance(j, dict) or "data" not in j:
            raise C.CompositeError("Investing.com answered without a calendar.", kind="upstream")
        got = parse_rows(j.get("data") or "")
        for r in got:
            key = (r["id"], r["date"][:10])        # a holiday row repeats its id on every day it covers
            if key not in seen:
                seen.add(key)
                rows.append(r)
        if not j.get("bind_scroll_handler") or not got:
            break
    else:
        return short(f"more than {MAX_PAGES} pages")
    return [r for r in rows if lo <= r["date"][:10] <= hi]


def _keep(rows: list[dict], country, importance) -> list[dict]:
    want = {s.strip().lower() for s in str(country or "").split(",") if s.strip()}
    if want:
        rows = [r for r in rows if r["country"].lower() in want or r.get("currency", "").lower() in want]
    level = LEVELS.get(str(importance or "all").lower(), 0)
    if level:
        rank = {"Low": 1, "Medium": 2, "High": 3}
        rows = [r for r in rows if rank.get(r["importance"], 0) >= level]
    return rows


# Nasdaq names countries but no currency: the main ones, so a currency filter (USD, EUR...) still works on the fallback
NASDAQ_CCY = {"United States": "USD", "Euro Zone": "EUR", "United Kingdom": "GBP", "Japan": "JPY", "Canada": "CAD", "Australia": "AUD",
              "New Zealand": "NZD", "Switzerland": "CHF", "China": "CNY"}


def _nasdaq(start: dt.date, end: dt.date) -> list[dict]:
    raw = C.api(C.V5, "economy/calendar", provider="nasdaq", start_date=start.isoformat(), end_date=end.isoformat()) or []
    out = []
    for r in raw if isinstance(raw, list) else []:
        d = str(r.get("date") or "")[:16].replace("T", " ")
        if d.endswith(" 00:00"):
            d = d[:10]
        clean = lambda v: "" if v in (None, "-", " ") else str(v).strip()  # noqa: E731
        out.append({"id": "", "date": d, "country": r.get("country") or "",
                    "currency": NASDAQ_CCY.get(r.get("country") or "", ""), "event": r.get("event") or "",
                    "importance": "", "actual": clean(r.get("actual")), "consensus": clean(r.get("consensus")),
                    "previous": clean(r.get("previous")), "revised_from": "", "vs_consensus": "", "time_note": ""})
    lo, hi = start.isoformat(), end.isoformat()
    return [r for r in out if lo <= r["date"][:10] <= hi]


# The Fed sets a target range: a "Fed Interest Rate Decision" row quotes its upper bound (actual, consensus, previous), while
# /x/policy_path prices the expected effective rate (EFFR, near the range midpoint) and the BIS policy rate is the midpoint.
FED_DECISION = re.compile(r"\bFed(?:eral Reserve)?\b.*\b(?:Interest Rate Decision|Funds (?:Target )?Rate)\b", re.I)
FED_UPPER = ("Upper bound of the Fed's target range. The policy rate elsewhere in the Terminal is the midpoint of that range; "
             "the policy path shows the expected effective rate, near the midpoint.")


# The ECB has three key rates. The calendar names two of them on rows of their own (deposit facility, marginal lending) and gives the
# third as "ECB Interest Rate Decision": the main refinancing rate, between the two. The policy rate of the other views is the deposit rate.
ECB_DECISION, ECB_DEPOSIT, ECB_LENDING = (re.compile(p, re.I) for p in (r"^ECB Interest Rate Decision\b", r"^(?:ECB )?Deposit Facility Rate\b", r"^(?:ECB )?Marginal Lending (?:Facility|Rate)\b"))
ECB_MAIN = ("The ECB's main refinancing rate, between its deposit facility and marginal lending rates of the same day. "
            "The policy rate elsewhere in the Terminal is the deposit facility rate.")
WORDS = {FED_UPPER: "upper bound", ECB_MAIN: "main refinancing"}      # beside the figure; the sentence is on hover and in exports


def _is_main_rate(r: dict, rows) -> bool:
    """Whether the answer itself shows that an ECB decision row is the main refinancing rate: the deposit and the lending rate
    listed at the same time lie on either side of it, in every field that has all three. Else its name stays unsaid."""
    def pct(row, field):
        m = re.fullmatch(r"([-−]?\d+(?:\.\d+)?)\s?%", str(row.get(field) or "").strip())
        return float(m[1].replace("−", "-")) if m else None
    beside = [x for x in rows if x["date"] == r["date"] and x.get("country") == r.get("country")]
    low, high = (next((x for x in beside if p.search(x.get("event") or "")), None) for p in (ECB_DEPOSIT, ECB_LENDING))
    if not low or not high:
        return False
    told = [t for t in ([pct(x, f) for x in (low, r, high)] for f in ("actual", "previous")) if None not in t]
    return bool(told) and all(a < b < c for a, b, c in told)


def convention(r: dict, rows=()) -> str:
    """The quote convention of a row whose figures are not self-explanatory ("" for every other row). rows: the whole calendar."""
    name = r.get("event") or ""
    if (r.get("currency") == "USD" or r.get("country") == "United States") and FED_DECISION.search(name):
        return FED_UPPER
    return ECB_MAIN if r.get("currency") == "EUR" and ECB_DECISION.search(name) and _is_main_rate(r, rows) else ""


INVESTING_SRC = C.src("Investing.com", "economic calendar (times in New York time; actual, consensus and previous as published)", PAGE)
NASDAQ_SRC = C.src("Nasdaq", "economic calendar, each day's releases moved back to their own day (Nasdaq lists them under the next day)", NASDAQ_PAGE)


def static_sources(name=None, p=None) -> list[dict]:
    return [INVESTING_SRC]


def calendar(start_date=None, end_date=None, country=None, importance="all", window=None, day=None, today=None, **_):
    """Economic releases, soonest first. Which days: `day` (one date), else start_date/end_date, else a named `window`
    (yesterday, today, tomorrow, upcoming = the next 7 days, last_week, this_week, next_week).
    country: names or currency codes, comma-separated."""
    now = dt.datetime.now(NY)
    base = today or now.date()
    if day not in (None, ""):
        start, end = _window(day, day, base)
        shown = "day"
    elif start_date not in (None, "") or end_date not in (None, ""):
        start, end = _window(start_date, end_date, base)
        shown = "range"
    else:
        shown = str(window or "upcoming").lower()
        shown = shown if shown in dict(WINDOWS) else "upcoming"
        start, end = window_dates(shown, base)
    sources = [INVESTING_SRC]
    try:
        rows = C.cached(("econ_calendar", start, end), TTL, lambda: fetch_investing(start, end))
    except C.CompositeError as e:
        try:
            rows = C.cached(("econ_calendar_nasdaq", start, end), TTL, lambda: _nasdaq(start, end))
        except C.CompositeError:
            raise e from None
        sources = [NASDAQ_SRC]
        rated = LEVELS.get(str(importance or "all").lower(), 0)
        C.note_fallback("Nasdaq", f"{e}" + (" Nasdaq rates no importance: every release shown." if rated else ""))
        importance = "all"                      # filtering on ratings Nasdaq does not give would blank the card
    listed = rows                                # before the filters: what a row is may be told by one they leave out
    rows = sorted(_keep(rows, country, importance), key=lambda r: (r["date"][:10], r["date"][11:] or "00:00", r["country"]))
    # dated by the newest release with its actual out (never after now); a window still to come, by when it was asked
    out_ = [r["date"] for r in rows if r["actual"] and r["date"] <= now.strftime("%Y-%m-%d %H:%M")]
    as_of = max(out_).replace(" ", "T") if out_ else now.strftime("%Y-%m-%dT%H:%M")
    said = {"convention": NONE_TODAY} if shown == "upcoming" and rows and rows[0]["date"][:10] > base.isoformat() else {}
    return {"results": [dict({k: v for k, v in r.items() if k != "id"}, convention=convention(r, listed)) for r in rows], "sources": sources, "as_of": as_of, **said,
            # the window chip lit is the one this answer used ("day" / "range": none of the chips)
            "controls": {"window": shown, "day": start.isoformat() if shown == "day" else ""}}
