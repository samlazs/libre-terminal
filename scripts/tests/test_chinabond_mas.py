"""Offline ChinaBond monthly windows and the rolling MAS benchmark page."""

import calendar
import datetime as dt
import itertools
import json
import re
from unittest.mock import patch

from _common import check, done, make_tmp_dir

import composite as C
from composite.core.cache import REFRESH_SINCE
from composite.rates import yield_store
from composite.rates.sovereign import Observation, YieldKey, bp_change, load_yield

CURVE = "ChinaBond Government Bond Yield Curve"
today = [dt.date(2026, 12, 21)]
fixed = {"2026-12-18": 1.5054, "2026-12-21": 1.5150, "2006-03-01": 2.9, "2010-02-01": 3.5406}
broken = {}  # month -> body served instead
calls = []


def pbc(rows, flag=None, curve=CURVE):
    flag = ("" if rows else "3") if flag is None else flag
    head = ("<table><tr><td><!-- 曲线名称 -->Yield Curve Name</td><td>From:</td></tr></table>"
            "<table  border='0'><tr><td><!-- 曲线名称 -->Yield Curve Name</td><td><!-- 日期 -->Date</td>"
            + "".join(f"<td>{n}<!-- 年 -->{u}</td>" for n, u in ((3, "M"), (6, "M"), *((y, "Y") for y in (1, 3, 5, 7, 10, 30))))
            + "</tr>")
    # Distinct columns prove the tenor mapping. 3M and 6M must never leak into a year tenor.
    body = "".join(f"<tr><td style='text-align: left'>{curve}</td><td>{d}</td><td>9.1</td><td>9.2</td><td>{v - .5:.4f}</td>"
                   f"<td>{v - .4:.4f}</td><td>{v - .2:.4f}</td><td>{v - .1:.4f}</td><td>{v:.4f}</td><td>{v + .5:.4f}</td></tr>"
                   for d, v in rows)
    return f'<script>var flg = "{flag}";</script>{head}{body}</table>'.encode()


def mof(rows):
    return json.dumps({"heList": [{"workTime": d, "twoYear": f"{v - .4:.2f}", "tenYear": f"{v:.2f}", "twentyYear": None,
                                   "qxmc": CURVE} for d, v in rows] or None, "flag": "0" if rows else "1"}).encode()


def serve(url, *_):
    lo, hi = re.search(r"startDate=([0-9-]+)&endDate=([0-9-]+)", url).groups()
    calls.append(url)
    month = lo[:7]
    check(lo.endswith("-01") and hi[:7] == month, "one calendar month per request")
    if month in broken:
        if isinstance(broken[month], Exception):
            raise broken[month]
        return broken[month]
    days = range(calendar.monthrange(int(month[:4]), int(month[5:]))[1], 0, -1)
    rows = [(f"{month}-{d:02d}", fixed.get(f"{month}-{d:02d}", 2.0)) for d in days
            if f"{month}-{d:02d}" <= min(hi, today[0].isoformat()) and dt.date.fromisoformat(f"{month}-{d:02d}").weekday() < 5]
    return (mof if "/czb/" in url else pbc)(rows)


store = yield_store.YieldStore()


def load(symbol, start, end="2026-12-21", source="official"):
    return load_yield("YIELD:" + symbol, start, end, source=source, store=store,
                      convention="government" if symbol.startswith("CN") else "dealer bid")


def fresh(folder=True):
    global store
    C.reset_runtime_caches()
    if folder:
        C.CACHE_DIR = make_tmp_dir()
    store = yield_store.YieldStore()
    calls.clear()


clicks = itertools.count(1)


def click(fn):
    with patch("time.monotonic_ns", return_value=next(clicks)) as tick:
        token = REFRESH_SINCE.set(tick())
        try:
            return fn()
        finally:
            REFRESH_SINCE.reset(token)


def fails(fn, label):
    try:
        fn()
    except C.CompositeError as exc:
        check(exc.kind == "upstream", f"{label} ({exc.kind})")
    else:
        check(False, label)


fresh()
with patch.object(yield_store, "today", side_effect=lambda: today[0]), patch.object(C, "_download", side_effect=serve):
    check(not load("CN10Y", "2002-01-01", "2006-02-28").rows and not calls, "no request before March 2006")
    ten = load("CN10Y", "2026-01-01")
    check(ten.key == YieldKey("chinabond", "government", "CN", 10) and len(calls) == 12 and ten.as_of == "2026-12-21",
          "twelve bounded windows")
    check(bp_change(ten, "2026-12-18", "2026-12-21") == 0.96, "1.5150 - 1.5054 = +0.96 bp")
    last = [load(f"CN{t}Y", "2026-12-21").rows[0].yield_pct for t in (1, 3, 5, 7, 30)]
    check(last == [1.015, 1.115, 1.315, 1.415, 2.015] and len(calls) == 12, "tenor columns, one download for all")
    two = load("CN2Y", "2026-12-01")
    check(two.rows[-1].yield_pct == 1.11 and "0.01" in two.key.label and len(calls) == 24
          and all("cbweb-czb-web" in url for url in calls[12:]), "2Y only from the Ministry of Finance edition")
    check(load("CN10Y", "2006-01-01", "2006-12-31").rows[0] == Observation("2006-03-01", 2.9) and len(calls) == 34,
          "first year asks for ten months")
    fresh(folder=False)
    load("CN10Y", "2006-01-01", "2006-12-31", "chinabond")
    check(not calls, "sealed year read from disk")

    # An empty or cut finished month: good months answer, the gap is named, nothing is saved as complete.
    full = serve("startDate=2010-05-01&endDate=2010-05-31").decode()
    for label, body in {"empty": pbc([]), "late cut": pbc([("2010-05-04", 3.3)]), "early cut": pbc([("2010-05-28", 3.3)]),
                        "HTML": b"<html>maintenance</html>", "no rows without flag": pbc([], ""),
                        "other curve": full.replace(CURVE, "ChinaBond CP&Note Yield Curve (AAA)").encode(),
                        "bad value": full.replace("2.0000", "n/a").encode(),
                        "conflicting day": full.replace("</table>", f"<tr><td>{CURVE}</td><td>2010-05-31</td>" + "<td>1</td>" * 8
                                                        + "</tr></table>").encode(),
                        "nested table": b"<table><tr><td>Maintenance<table></table></td></tr></table>",
                        "outside window": full.replace("2010-05-31", "2010-06-01").encode()}.items():
        fresh()
        broken["2010-05"] = body
        part = C._collect(lambda: load("CN10Y", "2009-06-01", "2010-12-31"))
        check(isinstance(part, C.Partial) and part.missing == ["ChinaBond 2010-05"] and not part.value.stale,
              f"{label} month is named")
        months = {row.date[:7] for row in part.value.rows}
        check(len(months) == 18 and "2010-05" not in months and len(calls) == 24, f"{label}: other months stay")
        broken.clear()
        C._neg.clear()
        whole = C._collect(lambda: load("CN10Y", "2009-06-01", "2010-12-31"))
        check(not isinstance(whole, C.Partial) and len({row.date[:7] for row in whole.rows}) == 19 and len(calls) == 25,
              f"{label}: only the missing month is asked again")
    fresh()
    broken["2010-05"] = pbc([])
    fails(lambda: load("CN10Y", "2010-05-03", "2010-05-28"), "nothing but the gap is an error")
    broken.clear()

    # An implausible print is blanked with a note, on both the saved and the partial path.
    fresh()
    fixed["2010-02-03"] = 55.0
    blanked = C._collect(lambda: load("CN10Y", "2010-01-01", "2010-12-31"))
    check(blanked.blanked and not blanked.missing and "2010-02-03" not in {r.date for r in blanked.value.rows}, "blanked")
    del fixed["2010-02-03"]

    # Outage keeps the dated tail. A holiday at the start of the open month is not a gap.
    fresh()
    tail = load("CN10Y", "2026-12-01")
    broken["2026-12"] = C.CompositeError("down", kind="upstream")
    kept = click(lambda: load("CN10Y", "2026-12-01"))
    check(kept.stale and kept.rows == tail.rows and kept.saved_at == tail.saved_at, "dated copy on outage")
    today[0] = dt.date(2027, 1, 2)
    fresh()
    broken.clear()
    broken["2027-01"] = pbc([])
    holiday = C._collect(lambda: load("CN10Y", "2026-12-01", "2027-01-02"))
    check(not isinstance(holiday, C.Partial) and holiday.as_of == "2026-12-31", "open month may still be empty")
    # The Ministry of Finance answers null for a window without sessions, as on the last day of a month.
    broken.clear()
    for day, last in (("2026-10-31", "2026-10-30"), ("2026-10-03", "2026-09-30")):
        today[0] = dt.date.fromisoformat(day)
        if day == "2026-10-03":
            broken["2026-10"] = mof([])
        fresh()
        got = C._collect(lambda: load("CN2Y", "2026-09-01", day))
        check(not isinstance(got, C.Partial) and not got.stale and got.as_of == last, f"CN2Y on {day}")
    today[0] = dt.date(2026, 12, 21)
    broken.clear()
    broken["2026-12"] = pbc([])
    fresh()
    gone = C._collect(lambda: load("CN10Y", "2026-11-01"))
    check(isinstance(gone, C.Partial) and gone.missing == ["ChinaBond 2026-12"], "an open month empty after three weeks is a gap")
    broken.clear()
    # A deadline during a long first load keeps the newest years.
    fresh()
    with patch.object(C, "_download", side_effect=lambda url, *_: serve(url) if len(calls) < 24 else (_ for _ in ()).throw(
            C.CompositeError("no time left", kind="timeout"))):
        short = C._collect(lambda: load("CN10Y", "2020-01-01"))
    check(short.value.as_of == "2026-12-21" and short.missing[0] == "ChinaBond 2020-01", "newest years load first")
today[0] = dt.date(2026, 12, 21)

labels = ["6-Mth", "1-Year", "2-Year", "5-Year", "10-Year", "15-Year", "20-Year", "30-Year", "50-Year"]
KINDS = "<tr class='yield'><td>Yield</td><td>Yield</td>" + "<td>Price</td><td>Yield</td>" * 7 + "</tr>"


def mas(rows, names=labels, kinds=KINDS):
    head = "".join(f"<td class='tenor'{'' if i < 2 else ' colspan=2'}>{name}</td>" for i, name in enumerate(names))
    body = "".join(f"<tr><td class='date'>{day}</td><td>2.14</td><td>2.06</td>"
                   + "".join(f"<td>{100 + i}.34</td><td>{cell}</td>" for i, cell in enumerate(cells)) + "</tr>" for day, cells in rows)
    table = (f"<thead><tr><td>&nbsp;</td><td colspan=2>Treasury Bills</td><td colspan=14>Bonds</td></tr><tr><td>&nbsp;</td>{head}</tr>"
             f"<tr><th rowspan=2><b>Issue Code</b><br/>Coupon</th><th colspan=2><b>N523100W</b><br/>2.875%</th></tr>{kinds}</thead>")
    return (f"<table id='ContentPlaceHolder1_ClosingLevelsTable'>{table}<tbody>{body}</tbody></table>"
            f"<table id='ContentPlaceHolder1_HighLowLevelsTable'>{table}<tbody>{body.replace('2.1', '7.7')}</tbody></table>").encode()


page = [("18 Dec 2026", ["2.04", "2.01", "2.15", "2.22", "2.21", "2.29", "2.46"]),
        ("21 Dec 2026", ["2.03", "2.00", "2.17", "-", "2.21", "2.28", "2.46"])]
fresh()
with patch.object(yield_store, "today", side_effect=lambda: today[0]), \
        patch.object(C, "_download", return_value=mas(page)) as get:
    sg = load("SG10Y", "2020-01-01")
    check(sg.key == YieldKey("mas", "dealer bid", "SG", 10) and sg.rows == (
        Observation("2026-12-18", 2.15), Observation("2026-12-21", 2.17)), "yields, not prices or high/low")
    check(bp_change(sg, "2026-12-18", "2026-12-21") == 2, "2.17 - 2.15 = +2 bp")
    check([load(f"SG{t}Y", "2026-12-18", "2026-12-18").rows[0].yield_pct for t in (2, 5, 15, 20, 30, 50)]
          == [2.04, 2.01, 2.22, 2.21, 2.29, 2.46] and get.call_count == 1, "one page for every tenor")
    check(load("SG15Y", "2026-01-01").as_of == "2026-12-18", "absent bid is not carried")
    check(not load("SG10Y", "2020-01-01", "2026-12-17").rows, "no invented history")
    get.return_value = mas([("22 Dec 2026", page[1][1])])
    today[0] = dt.date(2026, 12, 22)
    check(click(lambda: load("SG10Y", "2020-01-01", "2026-12-22")).rows == (Observation("2026-12-22", 2.17),),
          "rolling window replaced")
    for label, body in {"HTML": b"<html></html>", "future row": mas([("22 Dec 2027", page[1][1])]), "older page": mas(page), "nested table": b"<table><tr><td>x<table></table></td>",
                        "conflicting day": mas([("22 Dec 2026", page[0][1]), ("22 Dec 2026", page[1][1])]), "no sessions": mas([]), "lost column": mas(page, labels[:-1]),
                        "repeated tenor": mas(page, labels[:-1] + ["10-Year"]), "bad bid": mas([("22 Dec 2026", ["x"] * 7)]),
                        "swapped cells": mas(page, kinds=KINDS.replace("Price", "Bid"))}.items():
        C.reset_runtime_caches()
        get.return_value = body
        old = click(lambda: load("SG10Y", "2020-01-01", "2026-12-22"))
        check(old.stale and old.rows == (Observation("2026-12-22", 2.17),), f"MAS {label} keeps the dated copy")
    try:
        load_yield("YIELD:SG10Y", "2026-12-18", "2026-12-21", source="cnbc", convention="market", store=store)
        check(False, "SG has no market feed")
    except ValueError:
        check(True, "SG is official only")

done("ChinaBond and MAS")
