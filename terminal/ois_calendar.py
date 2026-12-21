"""Published policy periods for meeting-dated swaps. Never derive meeting dates from trade volume."""

import datetime as dt
import html
import re

import composite as C

URLS = {
    "USD": "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm",
    "GBP": "https://www.bankofengland.co.uk/monetary-policy/upcoming-mpc-dates",
    "CAD": "https://www.bankofcanada.ca/core-functions/monetary-policy/key-interest-rate/",
    "AUD": "https://www.rba.gov.au/schedules-events/board-meeting-schedules.html",
    "JPY": "https://www.boj.or.jp/en/mopo/mpmsche_minu/",
    "EUR": "https://www.ecb.europa.eu/press/pr/html/index.en.html",
}
HOLIDAYS = "https://www.boj.or.jp/en/about/outline/holi.htm"
RBA_HISTORY = "https://www.rba.gov.au/statistics/cash-rate/"
DAY = dt.timedelta(days=1)
MONTHS = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}
HEADINGS = {
    "USD": r"(\d{4}) FOMC Meetings",
    "GBP": r"(\d{4}) (?:confirmed|provisional) dates",
    "CAD": r"Schedule for (\d{4})",
    "AUD": r"Board meeting schedules? (\d{4})",
    "JPY": r"Table\s*:\s*(\d{4}) Date of MPM",
}


def _plain(raw):
    raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", raw)).split()).replace("–", "-")


def _text(url):
    return _plain(C.fetch(url, parse="text", timeout=6))


def _boe_periods(raw):
    # The upcoming table rolls over in December. The same page links recent
    # decisions, including the start of the running SONIA period. Ignore reports.
    recent = []
    for announcement in re.findall(r'(?is)<a\b[^>]*href="/monetary-policy-summary-and-minutes/[^"]+"[^>]*>(.*?)</a>', raw):
        stamp = re.search(r'<time\b[^>]*datetime="(\d{4}-\d\d-\d\d)"', announcement)
        if stamp:
            recent.append(dt.date.fromisoformat(stamp[1]))
    return _periods("GBP", _plain(raw), recent=recent)


def _sections(pattern, text):
    parts = re.split(pattern, text)
    return [(int(y), body) for y, body in zip(parts[1::2], parts[2::2])]


def _decisions(ccy, year, body):
    if ccy == "USD":
        # A strategy-only meeting is not an interest-rate decision.
        meetings = re.findall(r"\b([A-Z][a-z]+) \d{1,2}-(\d{1,2})\b( Monetary Policy Strategy Meeting)?",
                              body.partition("Note:")[0])
        if len(meetings) != 8:
            return []
        pairs = [(m, d) for m, d, strategy in meetings if not strategy]
    elif ccy == "CAD":
        pairs = re.findall(r"([A-Z][a-z]+) (\d{1,2}) Interest rate announcement", body)
    elif ccy == "JPY":
        pairs = re.findall(r"([A-Z][a-z]+)\.? \d{1,2} \(\w+\.?\), (\d{1,2}) \(", body)
    else:
        pattern = (r"\w+day (\d{1,2}) ([A-Z][a-z]+) [A-Z][a-z]+ MPC" if ccy == "GBP"
                   else r"\b\d{1,2}(?: [A-Z][a-z]+)?-(\d{1,2}) ([A-Z][a-z]+)\b")
        pairs = [(m, d) for d, m in re.findall(pattern, body)]
    # Reject incomplete years as a unit. A missing row must never create a new longer period.
    if ccy != "USD" and len(pairs) != 8:
        return []
    dates = [dt.date(year, MONTHS[m[:3]], int(d)) for m, d in pairs]
    return dates if dates == sorted(set(dates)) else []


def _holidays(text):
    result = {}
    for year, body in _sections(r"(\d{4}) Table: Holiday Schedule of the Bank", text):
        months = re.findall(r"\b([A-Z][a-z]+) (--|\d{1,2}(?:, \d{1,2})*)", body.partition("Month Date")[2])
        if [m[:3] for m, _ in months[:12]] == list(MONTHS):
            result[year] = {dt.date(year, MONTHS[m[:3]], int(d)) for m, days in months[:12] for d in re.findall(r"\d+", days)}
    return result


def _periods(ccy, text, holidays=None, recent=()):
    dates = list(recent)
    for year, body in _sections(HEADINGS[ccy], text):
        dates.extend(_decisions(ccy, year, body))
    dates = sorted(set(dates))
    if ccy == "USD" and dates:
        # The last published year can also give the first boundary of the next year.
        for d, y in re.findall(r"meeting is scheduled for January \d{1,2}-(\d{1,2}), (\d{4})", text):
            if int(y) == dates[-1].year + 1:
                dates.append(dt.date(int(y), 1, int(d)))
    out = []
    for start, end in zip(dates, dates[1:]):
        if (end - start).days > 90:
            continue
        if ccy in ("CAD", "AUD"):
            start, end = start + DAY, end + DAY
        elif ccy == "JPY":
            # TONA starts the next Japanese business day and expires on the next decision.
            start += DAY
            while start.year in holidays and (start.weekday() >= 5 or start in holidays[start.year]):
                start += DAY
            if start.year not in holidays:
                continue
        out.append((start.isoformat(), end.isoformat()))
    return out


def _ecb_periods(text):
    # Start and inclusive end of each reserve maintenance period, not Governing Council dates.
    def date(s):
        d, m, y = s.replace("-", " ").split()
        return dt.date(2000 + int(y[-2:]), MONTHS[m[:3]], int(d))

    stamp = r"(?:\w{3}, )?(\d{1,2}-[A-Z][a-z]{2}-\d\d|\d{1,2} [A-Z][a-z]+ 20\d\d)"
    rows = re.findall(f"{stamp} {stamp} {stamp}", text)
    periods = [(date(s), date(e) + DAY) for _, s, e in rows]
    if len(periods) not in (8, 9) or any(a[1] != b[0] for a, b in zip(periods, periods[1:])):
        raise ValueError("Incomplete ECB maintenance calendar")
    return [(s.isoformat(), e.isoformat()) for s, e in periods]


def _ecb_links(year):
    """Discover the annual releases in the ECB's newest-first public publications index."""
    base = "https://www.ecb.europa.eu/foedb/dbs/foedb/publications.en/"
    version = C.fetch(base + "versions.json", parse="json", timeout=5)[0]
    base += f"{version['version']}/{version['hash']}/"
    header = C.fetch(base + "metadata.json", parse="json", timeout=5)["header"]
    links = {}
    for chunk in range(10):
        data = C.fetch(base + f"data/0/chunk_{chunk}.json", parse="json", timeout=5)
        for i in range(0, len(data), len(header)):
            row = dict(zip(header, data[i:i + len(header)]))
            title = (row["publicationProperties"] or {}).get("Title", "")
            hit = re.fullmatch(r"ECB publishes indicative operational calendars for (\d{4})", title)
            if hit and year <= int(hit[1]) <= year + 2:
                path = row["documentTypes"][0]
                if re.fullmatch(r"/press/pr/date/\d{4}/html/ecb\.pr[\w~]+\.en\.html", path):
                    links.setdefault(int(hit[1]), "https://www.ecb.europa.eu" + path)
        if year in links:
            break
    if not links:
        raise C.CompositeError("ECB reserve maintenance calendar unavailable.", kind="upstream")
    return list(links.values())


def _year_end_start(ccy, text, year):
    """Recover the last December boundary when the annual schedule drops the old year."""
    if ccy == "CAD":
        # BoC history uses announcement dates, including unchanged decisions.
        days = re.findall(rf"\bDecember (\d{{1,2}}), {year} \d+\.\d+ (?:[+\u2212-]\d+\.\d+|---)", text)
        offset = DAY
    else:
        # RBA history already gives effective dates. Only fetch it during the rollover.
        try:
            history = _text(RBA_HISTORY)
        except C.CompositeError as exc:
            C.partial_from(exc, "AUD previous policy decision")
            return None
        days = re.findall(rf"\b(\d{{1,2}}) Dec {year} [+\u2212-]?\d+\.\d+ \d+\.\d+ Statement\b", history)
        offset = dt.timedelta()
    return max((dt.date(year, 12, int(d)) + offset for d in days if 1 <= int(d) <= 31), default=None)


def _load(ccy, today=None):
    today = today or dt.date.today()
    try:
        if ccy == "EUR":
            year = today.year
            urls = C.cached_disk(f"ois_ecb_releases_{year}", 7 * 86400, lambda: _ecb_links(year))
            periods = sorted({pair for url in urls for pair in _ecb_periods(_text(url))})
            if any(a[1] != b[0] for a, b in zip(periods, periods[1:])):
                raise ValueError("Inconsistent ECB calendars")
        elif ccy == "GBP":
            periods = _boe_periods(C.fetch(URLS[ccy], parse="text", timeout=6))
        else:
            holidays = _holidays(_text(HOLIDAYS)) if ccy == "JPY" else None
            text = _text(URLS[ccy])
            periods = _periods(ccy, text, holidays)
            if ccy in ("CAD", "AUD") and periods:
                first = dt.date.fromisoformat(periods[0][0])
                if today <= first <= today + 90 * DAY and first.month <= 2:
                    start = _year_end_start(ccy, text, first.year - 1)
                    if start and start <= today and 20 <= (first - start).days <= 90:
                        periods.insert(0, (start.isoformat(), first.isoformat()))
                    else:
                        # Keep the forward quotes, but don't cache missing history as a complete calendar.
                        C.note_partial([f"{ccy} previous policy decision"])
        _validate(periods, today)
        return periods
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        raise C.CompositeError(f"No verified {ccy} policy calendar. Meeting estimates withheld.", kind="upstream") from exc


def _validate(rows, today):
    # A dropped year or holiday table must not make two nonconsecutive periods neighbours.
    if not any(today <= dt.date.fromisoformat(s) <= today + 90 * DAY for s, _ in rows):
        raise ValueError("No near-term calendar")
    previous = None
    for s, e in rows:
        start, end = dt.date.fromisoformat(s), dt.date.fromisoformat(e)
        if not 20 <= (end - start).days <= 90 or (previous and not 0 <= (start - previous).days <= 10):
            raise ValueError("Discontinuous calendar")
        previous = end


def periods(ccy):
    """Cache only verified periods. Never extend past the last published boundary."""
    rows = C.cached_disk(f"ois_calendar_v3_{ccy}", 12 * 3600, lambda: _load(ccy))
    try:
        _validate(rows, dt.date.today())
    except (TypeError, ValueError) as exc:
        raise C.CompositeError(f"No current {ccy} calendar coverage. Meeting estimates withheld.", kind="not_covered") from exc
    return tuple((s, e) for s, e in rows)
