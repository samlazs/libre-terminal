"""Economic calendar (owner 2026-12-04: Nasdaq lists each day's releases under the next day). Investing.com rows parsed
from its calendar service's HTML and turned from UTC into New York time (winter UTC-5, summer UTC-4); the window cut on
New York days; paging; the Nasdaq fallback; and the backend patch that measures and undoes Nasdaq's one-day lag."""

import asyncio
import importlib.util
import types
import urllib.parse

from _common import ROOT, check, check_as_of, done

import composite as c
import econcal

DAY_FRI = '<tr>      <td colspan="9" class="theDay" id="theDay1796342400">Friday, December 4, 2026</td>    </tr>'   # 2026-12-04 00:00 UTC
DAY_SAT = '<tr>      <td colspan="9" class="theDay" id="theDay1796428800">Saturday, December 5, 2026</td>    </tr>'


def ev(rid, stamp, time_txt, country, ccy, bulls, name, actual="", fore="", prev="", act_title="", prev_span=""):
    prev_html = f'<span title="{prev_span}">{prev}</span>' if prev_span else prev
    return (f'<tr id="eventRowId_{rid}" class="js-event-item " event_attr_ID="1" data-event-datetime="{stamp}">'
            f'<td class="first left time js-time"  title="">{time_txt}</td>'
            f'<td class="left flagCur noWrap"><span title="{country}" class="ceFlags" data-img_key="x">&nbsp;</span> {ccy}</td>'
            f'<td class="left textNum sentiment noWrap" title="t" data-img_key="bull{bulls}"><i class="grayFullBullishIcon"></i></td>'
            f'<td class="left event" title="Click"><a href="/economic-calendar/x-{rid}" target="_blank">      {name}</a>      </td>'
            f'<td class="bold act redFont event-{rid}-actual" title="{act_title}" id="eventActual_{rid}">{actual}</td>'
            f'<td class="fore  event-{rid}-forecast " id="eventForecast_{rid}">{fore}</td>'
            f'<td class="prev  event-{rid}-previous" id="eventPrevious_{rid}">{prev_html}</td>'
            f'<td class="alert js-injected-user-alert-container "><span class="js-plus-icon"></span></td></tr>')


HOLIDAY_SAT = ('<tr id="eventRowId_376"><td class="first left">All Day</td><td class="flagCur left"><span title="Russia" class="ceFlags">&nbsp;</span></td>'
               '<td class="left textNum sentiment"><span class="bold" >Holiday</span></td><td colspan="6" class="left event">Russia - Non Trading Day</td></tr>')

# ---------------------------------------------------------------- parsing and New York time
nfp = ev(561478, "2026/12/04 13:30:00", "13:30", "United States", "USD", 3, "Nonfarm Payrolls  (Nov)", "-6K", "92K", "144K",
         "Worse Than Expected", "Revised From 165K")
summer = ev(9, "2026/07/02 12:30:00", "12:30", "United States", "USD", 3, "Nonfarm Payrolls  (Jun)")
allday = ev(10, "2026/12/04 00:00:00", "All Day", "Japan", "JPY", 1, "Bank Holiday Eve")
late = ev(11, "2026/12/05 01:30:00", "01:30", "Australia", "AUD", 2, "Retail Sales (MoM)  (Oct)", "", "0.4%", "0.2%")
rows = econcal.parse_rows(DAY_FRI + nfp + summer + allday + DAY_SAT + HOLIDAY_SAT + late)
by = {r["id"]: r for r in rows}
r = by["561478"]
check(r["date"] == "2026-12-04 08:30" and r["country"] == "United States" and r["currency"] == "USD" and r["importance"] == "High",
      f"13:30 UTC in December = 08:30 New York (UTC-5): {r}")
check(r["event"] == "Nonfarm Payrolls (Nov)" and r["actual"] == "-6K" and r["consensus"] == "92K" and r["previous"] == "144K",
      f"values as printed, spaces folded: {r}")
check(r["revised_from"] == "165K" and r["vs_consensus"] == "Worse" and r["time_note"] == "", f"revision and surprise: {r}")
check(by["9"]["date"] == "2026-07-02 08:30", f"12:30 UTC in July = 08:30 New York (UTC-4, daylight saving): {by['9']}")
check(by["10"]["date"] == "2026-12-04" and by["10"]["time_note"] == "All Day" and by["10"]["importance"] == "Low",
      f"all-day event: a plain date (never 19:00 the day before): {by['10']}")
h = by["376"]
check(h["date"] == "2026-12-05" and h["importance"] == "Holiday" and h["country"] == "Russia" and h["event"] == "Russia - Non Trading Day",
      f"holiday row dated by the day header above it: {h}")
check(by["11"]["date"] == "2026-12-04 20:30" and by["11"]["importance"] == "Medium",
      f"01:30 UTC Saturday = 20:30 Friday in New York: {by['11']}")
check(econcal.parse_rows("") == [] and econcal.parse_rows("<tr><td>x</td></tr>") == [], "empty and foreign HTML -> no rows")

# ---------------------------------------------------------------- the card's Days chips (Friday 2026-12-04; weeks Monday to Sunday)
import datetime as dt
FRI = dt.date(2026, 12, 4)
W = {k: tuple(d.isoformat() for d in econcal.window_dates(k, FRI)) for k, _ in econcal.WINDOWS}
check(W == {"yesterday": ("2026-12-03", "2026-12-03"), "today": ("2026-12-04", "2026-12-04"), "tomorrow": ("2026-12-05", "2026-12-05"),
            "upcoming": ("2026-12-04", "2026-12-11"), "last_week": ("2026-11-23", "2026-11-29"), "this_week": ("2026-11-30", "2026-12-06"),
            "next_week": ("2026-12-07", "2026-12-13")}, f"windows from Friday 2026-12-04: {W}")
SUN = dt.date(2026, 12, 6)
check(econcal.window_dates("this_week", SUN) == (dt.date(2026, 11, 30), dt.date(2026, 12, 6)) and econcal.window_dates("bogus", SUN) == (SUN, dt.date(2026, 12, 13)),
      "a Sunday is the last day of its week; an unknown window is the next 7 days")

# ---------------------------------------------------------------- the service: pages, window, holidays once per day
calls = []
PAGES = {
    0: {"data": DAY_FRI + ev(1, "2026/12/04 03:00:00", "03:00", "China", "CNY", 2, "Thursday-evening release")   # 22:00 Thu in NY: out
        + nfp + DAY_SAT + HOLIDAY_SAT, "bind_scroll_handler": True},
    1: {"data": DAY_SAT + HOLIDAY_SAT + late + ev(2, "2026/12/12 02:00:00", "02:00", "Japan", "JPY", 1, "Friday-night release")  # Fri 21:00 NY: in
        + ev(3, "2026/12/12 15:00:00", "15:00", "Euro Zone", "EUR", 1, "Saturday release"), "bind_scroll_handler": False},   # Sat 10:00 NY: out
}


def fake_fetch(url, provider=None, parse="bytes", data=None, headers=None, **kw):
    q = dict(urllib.parse.parse_qsl(data.decode()))
    calls.append((url, provider, q, headers))
    page = int(q["limit_from"])
    if page in FAIL:
        raise c.CompositeError("HTTP 403", kind="upstream")
    return PAGES[page]


FAIL = set()
saved = c.fetch, c.api
try:
    c.fetch = fake_fetch
    import datetime as dt
    got = econcal.fetch_investing(dt.date(2026, 12, 4), dt.date(2026, 12, 11))
    q0 = calls[0][2]
    check(calls[0][0] == econcal.URL and calls[0][1] == "investing" and calls[0][3]["X-Requested-With"] == "XMLHttpRequest",
          "POST to the calendar service under the investing policy")
    check(q0["dateFrom"] == "2026-12-04" and q0["dateTo"] == "2026-12-12" and q0["timeZone"] == "55" and [x[2]["limit_from"] for x in calls] == ["0", "1"],
          f"UTC days start..end+1, page by page until the service says no more: {q0}, {[x[2]['limit_from'] for x in calls]}")
    ids = [x["id"] for x in got]
    check(sorted(ids) == sorted(["561478", "376", "11", "2"]), f"window on New York days, holiday once: {ids}")

    FAIL.add(1)
    calls.clear()
    part = econcal.fetch_investing(dt.date(2026, 12, 4), dt.date(2026, 12, 11))
    check(isinstance(part, c.Partial) and part.missing == ["Investing.com releases from 2026-12-04 on (a later page did not load)"]
          and len(part.value) == 2,
          f"a later page failing: rows kept, missing named from the New York day of the newest timed row read (Friday): {part!r}")
    FAIL.clear()
    saved_max = econcal.MAX_PAGES
    try:
        econcal.MAX_PAGES = 1                   # page 0 says more follow: a cap reached is partial, never a silent cut
        capped = econcal.fetch_investing(dt.date(2026, 12, 4), dt.date(2026, 12, 11))
    finally:
        econcal.MAX_PAGES = saved_max
    check(isinstance(capped, c.Partial) and capped.missing == ["Investing.com releases from 2026-12-04 on (more than 1 pages)"],
          f"page cap reached: partial: {capped!r}")
    FAIL.add(0)
    try:
        econcal.fetch_investing(dt.date(2026, 12, 4), dt.date(2026, 12, 11))
        check(False, "first page failing raises")
    except c.CompositeError as e:
        check(str(e) == "HTTP 403" or "Investing.com" in str(e), f"first page failing raises: {e}")
    FAIL.clear()

    # ---------------------------------------------------------------- the view (strict contract), filters
    c.reset_runtime_caches()
    out = c.dispatch("econ_calendar", {"start_date": "2026-12-04", "end_date": "2026-12-11"})
    res = out["results"]
    check(out["status"] == "ok" and out["sources"][0]["name"] == "Investing.com" and "id" not in res[0], f"envelope: {out['status']} {out['sources']}")
    check_as_of("econ_calendar", out, "2026-12-04T08:30", "Investing.com: the payrolls report is the newest actual")
    check([x["date"] for x in res] == ["2026-12-04 08:30", "2026-12-04 20:30", "2026-12-05", "2026-12-11 21:00"],
          f"soonest first, New York times: {[x['date'] for x in res]}")
    c.reset_runtime_caches()
    now_ny = dt.datetime.now(econcal.NY)
    later = (now_ny + dt.timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M")
    rows_saved = econcal.fetch_investing
    econcal.fetch_investing = lambda s, e: [{"id": "9", "date": later, "country": "X", "currency": "XXX", "event": "Odd", "importance": "Low",
                                             "actual": "1", "consensus": "", "previous": "", "revised_from": "", "vs_consensus": "", "time_note": ""}]
    try:
        odd = c.dispatch("econ_calendar", {"start_date": later[:10], "end_date": later[:10]})
    finally:
        econcal.fetch_investing = rows_saved
        c.reset_runtime_caches()
    check(odd["as_of"] != later.replace(" ", "T"), f"an actual dated after now never dates the answer: {odd['as_of']} vs {later}")
    check(out["controls"] == {"window": "range", "day": ""}, f"explicit dates: no Days chip lit: {out['controls']}")
    asked_q = []
    keep_fetch = c.fetch

    def spy(url, **kw):
        asked_q.append(dict(urllib.parse.parse_qsl(kw["data"].decode())))
        return keep_fetch(url, **kw)
    c.fetch = spy
    c.reset_runtime_caches()
    one = c.dispatch("econ_calendar", {"day": "2026-12-04", "window": "next_week"})
    check(one["controls"] == {"window": "day", "day": "2026-12-04"} and {x["date"][:10] for x in one["results"]} == {"2026-12-04"}
          and asked_q[0]["dateFrom"] == "2026-12-04" and asked_q[0]["dateTo"] == "2026-12-05",
          f"a picked day wins over the chips and lists that New York day only: {one['controls']} {asked_q[:1]}")
    c.fetch = keep_fetch
    hi = c.dispatch("econ_calendar", {"start_date": "2026-12-04", "end_date": "2026-12-11", "importance": "high"})["results"]
    check([x["event"] for x in hi] == ["Nonfarm Payrolls (Nov)"], f"high only: {hi}")
    au = c.dispatch("econ_calendar", {"start_date": "2026-12-04", "end_date": "2026-12-11", "country": "aud, Russia"})["results"]
    check(sorted(x["country"] for x in au) == ["Australia", "Russia"], f"country by currency code or name: {au}")
    for bad in ({"start_date": "2026-12-10", "end_date": "2026-12-04"}, {"start_date": "2026-12-01", "end_date": "2026-12-16"}, {"start_date": "12/04"}):
        try:
            c.dispatch("econ_calendar", bad)
            check(False, f"bad window refused: {bad}")
        except c.CompositeError as e:
            check(e.kind == "input", f"bad window is an input error: {bad} -> {e.kind}")

    # ---------------------------------------------------------------- Investing.com refusing: Nasdaq instead, said so
    FAIL.add(0)
    c.reset_runtime_caches()
    asked = []

    def fake_api(base, path, **params):
        asked.append((path, params))
        return [{"date": "2026-12-04T08:30:00", "country": "United States", "event": "Nonfarm Payrolls", "actual": "-6K", "consensus": "92K", "previous": "-"},
                {"date": "2026-12-05T00:00:00", "country": "China", "event": "Trade Balance", "actual": " ", "consensus": "", "previous": "95B"},
                {"date": "2026-12-03T10:00:00", "country": "United States", "event": "outside the window"}]
    c.api = fake_api
    fb = c.dispatch("econ_calendar", {"start_date": "2026-12-04", "end_date": "2026-12-11"})
    check(fb["status"] == "fallback" and fb["sources"][0]["name"] == "Nasdaq" and any("Nasdaq used instead" in n for n in fb["notes"]),
          f"fallback said: {fb['status']} {fb['notes']}")
    check_as_of("econ_calendar", fb, "2026-12-04T08:30", "Nasdaq fallback: the newest actual")
    check(asked[0] == ("economy/calendar", {"provider": "nasdaq", "start_date": "2026-12-04", "end_date": "2026-12-11"}), f"Nasdaq asked: {asked}")
    check([(x["date"], x["previous"], x["actual"]) for x in fb["results"]] == [("2026-12-04 08:30", "", "-6K"), ("2026-12-05", "95B", "")],
          f"Nasdaq rows: midnight is a date, '-' and blanks empty: {fb['results']}")
    c.reset_runtime_caches()
    fbh = c.dispatch("econ_calendar", {"start_date": "2026-12-04", "end_date": "2026-12-11", "importance": "high", "country": "usd"})
    check([x["event"] for x in fbh["results"]] == ["Nonfarm Payrolls"] and any("every release shown" in n for n in fbh["notes"]),
          f"fallback: importance filter not applied (Nasdaq rates none) and said; USD maps to United States: {fbh['results']} {fbh['notes']}")
    check(c.static_sources("econ_calendar", {})[0]["name"] == "Investing.com", "static sources")
finally:
    c.fetch, c.api = saved
    c.reset_runtime_caches()

# ---------------------------------------------------------------- backend patch: Nasdaq's one-day lag measured and undone
spec = importlib.util.spec_from_file_location("run_backend", ROOT / "scripts" / "run_backend.py")
rb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rb)
f = rb.nasdaq_calendar_shift_from
check(f([(21, 0)]) == 1 and f([(0, 18)]) == 0 and f([(0, 0), (12, 0)]) == 1 and f([(0, 0)]) is None and f([]) is None,
      "lag from U.S. rows on Saturday's vs Monday's page; a weekend of holidays tells nothing")
check(f([(0, 1)]) is None and f([(2, 0)]) is None and f([(5, 1)]) is None and f([(0, 1), (4, 0)]) == 1,
      "a thin holiday Friday or a stray weekend row tells nothing (the next weekend decides)")

US = {"rows": [{"country": "United States", "gmt": "08:30", "eventName": n} for n in ("Payrolls", "Claims", "Retail Sales")]}
NONE = {"rows": [{"country": "China", "gmt": "02:00", "eventName": "PMI"}]}


def pages(lagging):
    """A fake Nasdaq: weekdays have U.S. releases and weekends have none; lagging files each day under the next."""
    def real(day):
        if day == "2026-12-04":
            return {"rows": [{"country": "United States", "gmt": "08:30", "eventName": "Nonfarm Payrolls"},
                             {"country": "Euro Zone", "gmt": "All Day", "eventName": "Holiday"}]}
        return US if dt.date.fromisoformat(day).weekday() < 5 else NONE
    asked = []

    async def get(path, *a, **k):
        asked.append(path)
        day = path.rsplit("=", 1)[1]
        if lagging:
            day = (dt.date.fromisoformat(day) - dt.timedelta(days=1)).isoformat()
        return real(day)
    return get, asked


def fresh():
    rb._nasdaq_cal_shift.update(days=1, next=None, measured=False)


TODAY = dt.date(2026, 12, 4)                    # a Friday: the last Saturday before it is 2026-11-28
fresh()
get, asked = pages(lagging=True)
check(asyncio.run(rb.nasdaq_calendar_shift(get, TODAY)) == 1 and asked == ["calendar/economicevents?date=2026-11-28", "calendar/economicevents?date=2026-11-30"],
      f"lagging Nasdaq measured from Saturday 11-28 and Monday 11-30: {asked}")
asked.clear()
check(asyncio.run(rb.nasdaq_calendar_shift(get, TODAY)) == 1 and asked == [], "measured once per 6 hours")
fresh()
get, asked = pages(lagging=False)
check(asyncio.run(rb.nasdaq_calendar_shift(get, TODAY)) == 0, "a repaired Nasdaq: no shift")


async def boom(path, *a, **k):
    raise RuntimeError("HTTP 503")
fresh()
check(asyncio.run(rb.nasdaq_calendar_shift(boom, TODAY)) == 1 and rb._nasdaq_cal_shift["measured"] is False, "Nasdaq down: the last known lag kept")


async def limited(path, *a, **k):
    raise RuntimeError("Nasdaq rate limit active (HTTP 429). Cooling down for ~120s.")
fresh()
rb._nasdaq_cal_shift.update(measured=True)          # a 6-hour recheck that meets a rate limit: tried again in 10 minutes, not 6 hours
import time as _time  # noqa: E402
t_before = _time.monotonic()
try:
    asyncio.run(rb.nasdaq_calendar_shift(limited, TODAY))
    check(False, "rate limit raised")
except RuntimeError:
    t_after = _time.monotonic()
    left = rb._nasdaq_cal_shift["next"] - t_after
    check(rb.NASDAQ_CAL_RETRY_S - (t_after - t_before) - 1e-3 <= left <= rb.NASDAQ_CAL_RETRY_S + 1e-6,
          f"rate-limited recheck retried in 10 minutes ({left:.3f} s)")
fresh()
with rb._nasdaq_cal_probe:                           # another request is measuring: the last lag, no second probe
    get, asked = pages(lagging=False)
    check(asyncio.run(rb.nasdaq_calendar_shift(get, TODAY)) == 1 and asked == [], "concurrent measurement: one probe at a time")

# the patched fetcher on a fake openbb_nasdaq
for lag in (True, False):
    fresh()
    get, asked = pages(lagging=lag)
    nh = types.SimpleNamespace(get_nasdaq_data=get)

    async def orig(query, credentials, **kwargs):
        return "calendar/economicevents?date="
    F = type("NasdaqEconomicCalendarFetcher", (), {"aextract_data": staticmethod(orig)})
    import sys
    saved_mods = {k: sys.modules.get(k) for k in ("openbb_nasdaq", "openbb_nasdaq.models", "openbb_nasdaq.models.economic_calendar",
                                                  "openbb_nasdaq.utils", "openbb_nasdaq.utils.helpers")}
    try:
        sys.modules["openbb_nasdaq"] = types.ModuleType("openbb_nasdaq")
        sys.modules["openbb_nasdaq.models"] = types.ModuleType("openbb_nasdaq.models")
        sys.modules["openbb_nasdaq.models.economic_calendar"] = types.SimpleNamespace(NasdaqEconomicCalendarFetcher=F)
        sys.modules["openbb_nasdaq.utils"] = types.SimpleNamespace(helpers=nh)
        sys.modules["openbb_nasdaq.utils.helpers"] = nh
        sys.modules["openbb_nasdaq.models"].economic_calendar = sys.modules["openbb_nasdaq.models.economic_calendar"]
        sys.modules["openbb_nasdaq"].models = sys.modules["openbb_nasdaq.models"]
        sys.modules["openbb_nasdaq"].utils = sys.modules["openbb_nasdaq.utils"]
        applied = []
        rb.install_nasdaq_calendar_date_fix(applied)
        check(applied and F.aextract_data is not orig and F.extract_data is F.aextract_data,
              "patch applied on the fetcher, extract_data too (fetch_data calls it)")
        q = types.SimpleNamespace(start_date=dt.date(2026, 12, 4), end_date=dt.date(2026, 12, 4), country=None)
        rows = asyncio.run(F.aextract_data(q, None))
        check([(x["date"], x["eventName"]) for x in rows] == [("2026-12-04 08:30", "Nonfarm Payrolls"), ("2026-12-04 00:00", "Holiday")],
              f"payrolls dated Friday 2026-12-04 (lagging={lag}): {rows}")
        check(asked[-1] == "calendar/economicevents?date=" + ("2026-12-05" if lag else "2026-12-04"), f"page asked (lagging={lag}): {asked[-1]}")
        q.country = "euro_zone"
        check([x["eventName"] for x in asyncio.run(F.aextract_data(q, None))] == ["Holiday"], "country filter kept")
        good = nh.get_nasdaq_data

        async def one_day_down(path, *a, **k):
            if path.endswith("2026-12-07" if lag else "2026-12-06"):
                raise RuntimeError("HTTP 503")
            return await good(path)
        nh.get_nasdaq_data = one_day_down
        q2 = types.SimpleNamespace(start_date=dt.date(2026, 12, 4), end_date=dt.date(2026, 12, 8), country=None)
        try:
            asyncio.run(F.aextract_data(q2, None))
            check(False, "a day that failed raises")
        except RuntimeError as e:
            check(str(e) == "HTTP 503", f"one day failing fails the request (never a calendar short of a day): {e}")
        nh.get_nasdaq_data = good
        n = len(applied)
        rb.install_nasdaq_calendar_date_fix(applied)
        check(len(applied) == n, "installed once")
    finally:
        for k, v in saved_mods.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
fresh()

done("test_econcal")
