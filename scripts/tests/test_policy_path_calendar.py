"""Policy dates are fixed by official calendars, independent of price, liquidity or the local clock."""

import datetime as dt
from unittest.mock import patch

from _common import check, done
import composite as c
from composite.core import contract
import ois_calendar as oc
import policy_path as pp

fed = ("2026 FOMC Meetings January 27-28 March 17-18* April 28-29 June 16-17 July 28-29 September 15-16 October 27-28 December 8-9 "
       "2027 FOMC Meetings January 26-27 March 16-17* April 27-28 June 8-9 July 27-28 September 14-15 October 26-27 "
       "Monetary Policy Strategy Meeting November 16-17* Note: A two-day meeting is scheduled for January 25-26, 2028.")
usd = oc._periods("USD", fed)
check(usd[-2:] == [("2027-09-15", "2027-11-17"), ("2027-11-17", "2028-01-26")],
      "strategy-only meeting excluded and January footnote supplies next year's end")
check(("2026-12-09", "2027-01-27") in usd, "year rollover")
check(not oc._periods("USD", fed.split("2027 FOMC")[0].replace("July 28-29", "")), "incomplete year rejected")

cad = "Schedule for 2027 " + " Interest rate announcement ".join(
    ["January 27", "March 3", "April 28", "June 2", "July 21", "September 8", "October 27", "December 8", ""])
aud = ("Board meeting schedule 2027 February 8-9 February 24 February March 22-23 March May 3-4 May June 21-22 June 3 June "
       "August 9-10 August 26 August September 27-28 September November 1-2 November December 13-14 December")
gbp = "2027 confirmed dates " + " ".join("Thursday " + d + " " + d.split()[1] + " MPC Summary" for d in
                                         ["4 February", "18 March", "29 April", "17 June", "29 July", "16 September", "4 November", "16 December"])
jpy = "Table : 2027 Date of MPM " + " ".join(m + " (Thu.), " + d + " (Fri.)" for m, d in [
    ("Jan. 21", "22"), ("Mar. 17", "18"), ("Apr. 27", "28"), ("June 10", "11"),
    ("July 21", "22"), ("Sept. 21", "22"), ("Oct. 28", "29"), ("Dec. 16", "17")])
holidays = oc._holidays("2027 Table: Holiday Schedule of the Bank 2026 Month Date January 1, 2, 3, 11 February 11, 23 March 21, 22 "
                        "April 29 May 3, 4, 5 June -- July 19 August 11 September 20, 23 October 11 November 3, 23 December 31")
ecb = ("8/2026 Thu, 17-Dec-26 Wed, 23-Dec-26 Tue, 09-Feb-27 1 Thu, 4-Feb-27 Wed, 10-Feb-27 Tue, 23-Mar-27 "
       "2 Thu, 18-Mar-27 Wed, 24-Mar-27 Wed, 05-May-27 3 Thu, 29-Apr-27 Thu, 06-May-27 Tue, 15-Jun-27 "
       "4 Thu, 10-Jun-27 Wed, 16-Jun-27 Tue, 27-Jul-27 5 Thu, 22-Jul-27 Wed, 28-Jul-27 Tue, 14-Sep-27 "
       "6 Thu, 09-Sep-27 Wed, 15-Sep-27 Tue, 02-Nov-27 7 Thu, 28-Oct-27 Wed, 03-Nov-27 Tue, 21-Dec-27 "
       "8 Thu, 16-Dec-27 Wed, 22-Dec-27 tbd")
schedules = {"USD": usd, "CAD": oc._periods("CAD", cad), "GBP": oc._periods("GBP", gbp),
             "AUD": oc._periods("AUD", aud), "JPY": oc._periods("JPY", jpy, holidays), "EUR": oc._ecb_periods(ecb)}
check(schedules["CAD"][2] == ("2027-04-29", "2027-06-03"), "CORRA starts the next day")
check(schedules["AUD"][0] == ("2027-02-10", "2027-03-24"), "ignore payments board")
check(schedules["GBP"][0] == ("2027-02-04", "2027-03-18"), "SONIA uses MPC dates")
check(schedules["EUR"][2] == ("2027-03-24", "2027-05-06") and schedules["EUR"][-1][1] == "2027-12-22",
      "maintenance start to day after published end, tbd withheld")
check(schedules["JPY"][0] == ("2027-01-25", "2027-03-18") and schedules["JPY"][2] == ("2027-04-30", "2027-06-11"),
      "TONA starts after weekend / Japanese bank holiday, ends on decision")
check(not oc._periods("JPY", jpy, {}), "no guessed Japanese business days")

for ccy, periods in schedules.items():
    for i, (start, end) in enumerate(periods[:-1]):
        # Even a very liquid nonmeeting forward must not replace the next valid period.
        date = dt.date.fromisoformat(start)
        rows = [{"start": s, "end": e, "rate": 4.1, "trades": 3} for s, e in periods]
        rows.extend([{"start": start, "end": (date + 28 * oc.DAY).isoformat(), "rate": 4.8, "trades": 999},
                     {"start": (date + oc.DAY).isoformat(), "end": end, "rate": 4.7, "trades": 999}])
        # Do not manufacture a duplicate when the real policy period itself has 28 days.
        rows = rows[:len(periods)] + [r for r in rows[len(periods):] if (r["start"], r["end"]) not in periods]
        valid = pp.meeting_path(rows, periods)
        with patch.object(pp, "_fetch", return_value=(valid, start)):
            for offset in (-1, 0, 1):
                result, _ = pp._current_path(ccy, date + offset * oc.DAY, periods)
                check(result[0]["start"] == periods[i + (offset > 0)][0] and result[0]["rate"] == 4.1,
                      f"{ccy} rollover at {start} offset {offset}")
        check(None not in pp.steps(valid)[1], f"{ccy} no artificial gaps over holidays")
        after = date + oc.DAY
        fixing = (4.0, start, pp.BANKS[ccy][2])
        baseline = pp._baseline(ccy, result, after, fixing)
        check((baseline is None if ccy == "USD" else baseline == fixing),
              f"{ccy} fixing dated on the period boundary, checked the next day")

for invalid in ([], [("2020-01-01", "2020-02-01")], [("2027-01-27", "2027-03-17"), ("2027-04-28", "2027-06-09")]):
    try:
        oc._validate(invalid, dt.date(2026, 12, 21))
        check(False, "expired or discontinuous calendar accepted")
    except ValueError:
        check(True, "expired or discontinuous calendar rejected")

with patch.object(oc, "_text", return_value="Unexpected document"):
    try:
        oc._load("USD")
        check(False, "malformed calendar must not be cached")
    except c.CompositeError as exc:
        check(exc.kind == "upstream", "malformed calendar withheld as a provider failure")

# Upcoming MPC table starts next year. Only monetary policy announcements supply historical boundaries.
recent = ('<a href="/monetary-policy-summary-and-minutes/2026/december-2026"><time datetime="2026-12-17"></time></a>'
          '<a href="/monetary-policy-report/2026/november-2026"><time datetime="2026-11-06"></time></a>'
          '<a href="/monetary-policy-summary-and-minutes/2026/november-2026"><time datetime="2026-11-05"></time></a>')
check(oc._boe_periods(gbp + recent)[:2] == [("2026-11-05", "2026-12-17"), ("2026-12-17", "2027-02-04")],
      "recover running SONIA and preceding period from published MPC announcements")

with patch.object(oc, "_decisions", return_value=[dt.date(2026, 12, 30), dt.date(2027, 2, 1)]):
    closed = {2026: {dt.date(2026, 12, 31)}, 2027: {dt.date(2027, 1, 1)}}
    check(oc._periods("JPY", jpy, closed) == [("2027-01-04", "2027-02-01")], "BoJ year-end closure and weekend")
    check(not oc._periods("JPY", jpy, {2026: closed[2026]}), "unknown next-year holidays leave date unconfirmed")

release = "/press/pr/date/2026/html/ecb.pr260630~9f54a0a4fb.en.html"
title = {"Title": "ECB publishes indicative operational calendars for 2027"}
with patch.object(c, "fetch", side_effect=[
    [{"version": "1", "hash": "abc"}], {"header": ["documentTypes", "publicationProperties"]},
    [["https://example.org/invalid"], title], [[release], title],
]) as fetch:
    check(oc._ecb_links(2027) == ["https://www.ecb.europa.eu" + release] and fetch.call_count == 4,
          "discover ECB annual release across chunks, ignoring non-ECB links")

day = dt.date.today()
saved = [((day - 20 * oc.DAY).isoformat(), (day + 20 * oc.DAY).isoformat()),
         ((day + 20 * oc.DAY).isoformat(), (day + 60 * oc.DAY).isoformat())]
with patch.object(oc, "_load", side_effect=c.CompositeError("calendar offline", kind="upstream")):
    for currency, pairs in [("USD", saved), ("EUR", [("2020-01-01", "2020-02-01")])]:
        c._write_json(c.CACHE_DIR / f"ois_calendar_v3_{currency}.json", {"t": 1, "v": pairs})
    token = c._STALE_NOTES.set([])
    try:
        check(oc.periods("USD") == tuple(saved) and c._STALE_NOTES.get() == [1], "in-range disk fallback is marked stale")
        try:
            oc.periods("EUR")
            check(False, "expired fallback served")
        except c.CompositeError as exc:
            check(exc.kind == "not_covered", "expired disk fallback has no current coverage")
    finally:
        c._STALE_NOTES.reset(token)


check(oc._year_end_start("CAD", "December 8, 2027 2.75 --- December 9, 2026 2.75 +0.25", 2027)
      == dt.date(2027, 12, 9), "unchanged BoC decision in a later year still creates a boundary")
with patch.object(oc, "_text", return_value="15 Dec 2027 -0.25 4.60 Statement Minutes"):
    check(oc._year_end_start("AUD", "", 2027) == dt.date(2027, 12, 15), "RBA cut already dated by effective day")

jan = dt.date(2027, 1, 18)
aud_plural = aud.replace("Board meeting schedule ", "Board meeting schedules ")
check(oc._periods("AUD", aud_plural) == schedules["AUD"], "RBA singular and plural schedule headings agree")
with patch.object(oc, "_text", side_effect=[aud_plural, c.CompositeError("RBA history offline", kind="upstream")]):
    token = c._PARTIAL_NOTES.set([])
    try:
        future = c.cached_disk("rba_history_offline", 43200, lambda: oc._load("AUD", jan))
        check(future == schedules["AUD"] and c._PARTIAL_NOTES.get() == ["AUD previous policy decision"],
              "RBA outage preserves forward periods and reports the missing decision once")
        check(not (c.CACHE_DIR / "rba_history_offline.json").exists(), "RBA outage cannot cache an incomplete calendar")
    finally:
        c._PARTIAL_NOTES.reset(token)

for ccy, schedule, history, boundary in (
    ("CAD", cad, "December 9, 2026 2.75 +0.25 October 28, 2026 2.50 --- ", "2026-12-10"),
    ("AUD", aud, "9 Dec 2026 0.00 4.85 Statement Minutes 4 Nov 2026 +0.25 4.85 Statement", "2026-12-09"),
):
    pages = {oc.URLS[ccy]: history + schedule if ccy == "CAD" else schedule, oc.RBA_HISTORY: history}
    with patch.object(oc, "_text", side_effect=pages.__getitem__):
        periods = oc._load(ccy, jan)
    start, end = schedules[ccy][0]
    check(periods == [(boundary, start)] + schedules[ccy], f"{ccy} December boundary from official history")
    path = [{"start": start, "end": end, "rate": 4.10, "trades": 10, "as_of": "2027-01-15"}]
    fixing = (4.05, "2027-01-15", pp.BANKS[ccy][2])
    with (patch.object(contract, "latest_possible", return_value=(jan + oc.DAY).isoformat()),
          patch.object(oc, "periods", return_value=periods),
          patch.object(pp, "_fetch", return_value=(pp.meeting_path(path, periods), "2027-01-15")),
          patch.object(pp, "_policy_rate", return_value=(None, None, [])),
          patch.object(pp, "_fixing_with_src", return_value=(fixing, False))):
        table = c.dispatch("policy_path_table", {"currency": ccy, "today": jan})
        rows = table["results"]
        check(table["as_of"] == "2027-01-15" and not table.get("notes"), f"{ccy} January fixing is confirmed")
        trace = pp.chart(currency=ccy, today=jan)["data"][0]
        check(rows[0]["rate"] == 4.05 and (rows[1]["step"], rows[1]["priced"], rows[1]["cum_bp"]) == (5, 20, 5)
              and trace["y"][:2] == [4.05, 4.10], f"{ccy} January fixing anchors chart and first move")
        nodes, _ = pp._current_path(ccy, jan, periods)
        check(pp._baseline(ccy, nodes, jan, (4.00, "2026-12-08", fixing[2])) is None,
              f"{ccy} reject pre-December fixing")
        stale_pages = {url: text.replace("2026", "2025") for url, text in pages.items()}
        with patch.object(oc, "_text", side_effect=stale_pages.__getitem__):
            key = f"missing_history_{ccy}"
            unconfirmed = c.cached_disk(key, 43200, lambda: oc._load(ccy, jan))
            check(not (c.CACHE_DIR / f"{key}.json").exists(), f"{ccy} missing history cannot overwrite a complete calendar")
        nodes, _ = pp._current_path(ccy, jan, unconfirmed)
        check(unconfirmed == schedules[ccy] and pp._baseline(ccy, nodes, jan, fixing) is None,
              f"{ccy} missing history preserves future quotes without guessing the current period")


def rollover(today, stamp):
    slice_day = (today - oc.DAY).isoformat()
    path = [{"start": "2026-12-09", "end": "2027-01-27", "rate": 3.88, "trades": 20, "as_of": "2026-12-09"},
            {"start": "2027-01-27", "end": "2027-03-17", "rate": 3.90, "trades": 10, "as_of": "2026-12-09"}]
    # DTCC's forward-only builder drops the running swap after the decision-day slice.
    path = [n for n in path if n["start"] >= slice_day]
    fixing = (3.63 if stamp <= "2026-12-09" else 3.88, stamp, "EFFR")
    with (patch.object(oc, "periods", return_value=usd),
          patch.object(pp, "_fetch", return_value=(pp.meeting_path(path, usd), slice_day)),
          patch.object(pp, "_policy_rate", return_value=(None, None, [])), patch.object(pp, "fed_range", return_value=None),
          patch.object(pp, "_fixing_with_src", return_value=(fixing, False))):
        table = c.dispatch("policy_path_table", {"today": today})
        if slice_day == "2026-12-09" and stamp <= "2026-12-09":
            check(table["status"] == "fallback" and any("OIS estimate" in msg for msg in table["notes"]),
                  "running-period estimate explicitly labelled as a fallback")
        return table["results"], pp.chart(today=today)["data"][0]


for stamp in ("2026-12-08", "2026-12-09"):
    rows, trace = rollover(dt.date(2026, 12, 10), stamp)
    check("OIS" in rows[0]["meeting"] and rows[0]["rate"] == 3.88
          and (rows[1]["step"], rows[1]["priced"], rows[1]["cum_bp"]) == (2, 8, 2),
          "a pre-hike fixing must not count the December hike as a January move")
    check(trace["y"][:2] == [3.88, 3.90] and "+2.0 bp" in trace["customdata"][1][1],
          "chart and table use the same running swap")
    rows, trace = rollover(dt.date(2026, 12, 11), stamp)
    check(rows[0]["step"] is None and rows[0]["priced"] is None and rows[0]["cum_bp"] is None and trace["y"][0] == 3.90,
          "no running swap or current fixing: leave moves blank")
rows, trace = rollover(dt.date(2026, 12, 11), "2026-12-10")
check("EFFR" in rows[0]["meeting"] and trace["y"][:2] == [3.88, 3.90]
      and (rows[1]["step"], rows[1]["priced"], rows[1]["cum_bp"]) == (2, 8, 2),
      "first post-decision EFFR restores moves without double-counting the hike")

done("test_policy_path_calendar")
