"""Commodity futures term structure, composite/markets/curves_comm.py, offline.

Expected figures are worked out by hand from the fixture quotes. The quotes are Yahoo's of the evening of 21 December 2026,
the expiry dates are the ones Yahoo lists for each contract."""

import datetime as dt
import re
from unittest.mock import patch

from _common import check, check_as_of, done, refused
from _fixtures import no_retry_delays, serve

import composite as C
import xwidgets
from composite.core import contract as K
from composite.markets import curves_comm as cc
from dashboards import layouts as L

NIGHT = dt.datetime(2026, 12, 21, 21, 45)          # after the January crude contract's last session
MID, CLOSE = "bid/ask mid", "previous close"
CL = {"2027-01": (81.94, CLOSE), "2027-02": (81.505, MID), "2027-03": (80.79, MID), "2027-07": (76.705, MID), "2027-08": (75.555, MID), "2027-09": (74.415, MID)}
NG = {"2027-01": (3.508, MID), "2027-02": (3.1425, MID), "2027-07": (2.8105, MID)}
GC = {"2026-12": (3614.6, MID), "2027-01": (3620.5, MID), "2027-02": (3633.1, MID), "2027-06": (3693.9, MID)}
HG = {"2026-12": (5.4345, MID), "2027-01": (5.448, MID), "2027-03": (5.5028, MID), "2027-05": (5.5583, MID), "2027-06": (5.584, MID), "2027-07": (5.6145, MID)}
ZS = {"2027-01": (1294.375, MID), "2027-03": (1294.875, MID), "2027-07": (1303.5, MID)}
KC = {"2027-03": (287.9, MID), "2027-05": (279.125, MID), "2027-09": (268.3, MID)}
ALL = {"CL": CL, "NG": NG, "GC": GC, "HG": HG, "ZS": ZS, "KC": KC}
STAMP = {"CLG27.NYM": 1797906919, "NGF27.NYM": 1797906899, "GCZ26.CMX": 1797888042, "HGZ26.CMX": 1797888042,
         "ZSF27.CBT": 1797906866, "KCH27.NYB": 1797877799}                      # last trades, all on 21 December in New York


def rows(curve):
    return {"results": [{"expiration": m, "price": p, "basis": b} for m, (p, b) in curve.items()]}


def day_chart(symbol, at, offset=-18000):
    return {"chart": {"result": [{"meta": {"symbol": symbol, "regularMarketTime": at, "gmtoffset": offset}}]}}


def ask(params, curves=ALL, stamps=STAMP, now=NIGHT):
    """The view's answer; a root or a contract without a fixture answers 404."""
    for d in (C._cache, C._neg, C._backoff):
        d.clear()
    routes = {rf"/derivatives/futures/curve\?.*symbol={r}(&|$)": rows(c) for r, c in curves.items()}
    routes.update({rf"/v8/finance/chart/{re.escape(s)}\?": day_chart(s, t) for s, t in stamps.items()})
    with no_retry_delays(), serve(routes) as rec:
        out = C.dispatch("futures_term_structure", dict(params, now=now))
    return out, {r["root"]: r for r in out["results"]}, rec.urls


# ================================================================ 1. last trading days, as Yahoo lists them
EXPIRY = {
    "CL": {"2027-01": "2026-12-21", "2027-02": "2027-01-20", "2027-03": "2027-02-22", "2027-04": "2027-03-22", "2027-07": "2027-06-22", "2027-12": "2027-11-19",
           "2028-01": "2027-12-20", "2028-06": "2028-05-22", "2028-09": "2028-08-22"},
    "NG": {"2027-01": "2026-12-29", "2027-02": "2027-01-27", "2027-04": "2027-03-29", "2027-06": "2027-05-26", "2027-12": "2027-11-26", "2028-01": "2027-12-29"},
    "GC": {"2026-12": "2026-12-29", "2027-02": "2027-02-24", "2027-06": "2027-06-28", "2027-12": "2027-12-29", "2028-12": "2028-12-27"},
    "HG": {"2027-03": "2027-03-29", "2027-05": "2027-05-26", "2027-09": "2027-09-28"},
    "ZS": {"2027-01": "2027-01-14", "2027-03": "2027-03-12", "2027-08": "2027-08-13", "2027-11": "2027-11-12"},
    "KC": {"2027-03": "2027-03-18", "2027-05": "2027-05-18", "2027-07": "2027-07-20", "2027-09": "2027-09-20", "2027-12": "2027-12-20", "2028-03": "2028-03-21"},
}
ROOT = {r.symbol: r for r in cc.ROOTS}
for sym, days in EXPIRY.items():
    got = {m: cc._last_trade(ROOT[sym].expiry, int(m[:4]) * 12 + int(m[5:]) - 1).isoformat() for m in days}
    check(got == days, f"{sym}: last trading days ({ {m: (got[m], days[m]) for m in days if got[m] != days[m]} })")
# the evening session belongs to the next day; at 17:59 the January contract is still the front
check(cc._trade_date(dt.datetime(2026, 12, 21, 17, 59)) == dt.date(2026, 12, 21) and cc._trade_date(dt.datetime(2026, 12, 21, 18, 0)) == dt.date(2026, 12, 22), "18:00 New York")


def months(root, day):
    return [cc._name(k) if k is not None else None for k in cc._legs(ROOT[root], dt.date.fromisoformat(day))]


check(months("CL", "2026-12-21") == ["Jan 2027", "Feb 2027", "Jul 2027"] and months("CL", "2026-12-22") == ["Feb 2027", "Mar 2027", "Aug 2027"], "crude rolls after its last session")
check(months("GC", "2027-01-04") == ["Feb 2027", "Apr 2027", "Aug 2027"], "gold skips the thin January and March months")
check(months("HG", "2027-06-29") == ["Jul 2027", "Sep 2027", "Dec 2027"], "copper July: December, 5 months out, stands for January")
check(months("KC", "2027-03-19") == ["May 2027", "Jul 2027", "Dec 2027"], "coffee May: December, 7 months out, stands for November")
check(months("ZS", "2027-07-15") == ["Aug 2027", "Sep 2027", "Jan 2028"], "soybeans August: five and seven months tie, the nearer one")

# ================================================================ 2. the figures
out, by, urls = ask({})
check_as_of("futures_term_structure", out, "2026-12-21", "all six")
check([r["root"] for r in out["results"]] == ["CL", "NG", "GC", "HG", "ZS", "KC"] and out["status"] == "ok", "six curves in order")
cl = by["CL"]
check((cl["front_month"], cl["next_month"], cl["far_month"]) == ("Feb 2027", "Mar 2027", "Aug 2027") and cl["front"] == 81.505,
      "the expired January contract, still quoted at its 81.94 close, is not the front")
check(cl["spread"] == 0.715 and cl["slope"] == -14.6 and cl["structure"] == "Backwardation", f"81.505 - 80.79; (75.555 / 81.505 - 1) x 2 = -14.60% ({cl['slope']})")
ng = by["NG"]
check(ng["spread"] == 0.3655 and ng["slope"] == -39.77 and ng["unit"] == "$/MMBtu", f"3.508 - 3.1425; (2.8105 / 3.508 - 1) x 2 = -39.77% ({ng['slope']})")
gc = by["GC"]
check(gc["next_month"] == "Feb 2027" and gc["spread"] == -18.5 and gc["slope"] == 4.39 and gc["structure"] == "Contango", f"gold: (3693.9 / 3614.6 - 1) x 2 = 4.39% ({gc['slope']})")
hg = by["HG"]
check((hg["next_month"], hg["far_month"]) == ("Mar 2027", "May 2027") and hg["slope"] == 5.47, f"copper over 5 months: (5.5583 / 5.4345 - 1) x 12 / 5 = 5.47% ({hg['slope']})")
check(by["ZS"]["spread"] == -0.5 and by["ZS"]["slope"] == 1.41 and by["ZS"]["unit"] == "¢/bu", "soybeans: (1303.5 / 1294.375 - 1) x 2 = 1.41%")
check(by["KC"]["spread"] == 8.775 and by["KC"]["slope"] == -13.62 and by["KC"]["far_month"] == "Sep 2027", "coffee: (268.3 / 287.9 - 1) x 2 = -13.62%")
check(all(r["basis"] == MID and r["note"] is None and r["as_of"] == "2026-12-21" for r in out["results"]), "one basis per row, nothing to explain")
check(cc.shape(0.049) == "Flat" and cc.shape(-0.05) == "Backwardation" and cc.shape(None) is None, "a slope shown as 0.0% is flat")
text = " ".join(out["notes"])
check("not a roll return" in text and "seasonal" in text and "Delayed prices" in text, "what the slope is not, seasons and the delay are said")

# the last session of January crude: it is still the front, on a previous close against live mids
out, by, _ = ask({"group": "energy"}, stamps=dict(STAMP, **{"CLF27.NYM": 1797795000}), now=dt.datetime(2026, 12, 21, 12, 0))
check_as_of("futures_term_structure", out, "2026-12-21", "energy, gas is the newer")
cl = by["CL"]
check(set(by) == {"CL", "NG"} and cl["as_of"] is None and "does not date the front's previous close" in cl["note"],
      "a settlement is not dated by a later trade")
check(cl["front_month"] == "Jan 2027" and cl["basis"] == "mixed" and cl["front"] == 81.94, "the front keeps its price")
check(cl["spread"] is None and cl["slope"] is None and cl["structure"] is None and "previous close" in cl["note"] and "not compared" in cl["note"],
      f"a close is never set against a mid ({cl['note']})")
only_next = cc.term_row(ROOT["CL"], {cc._listed(ROOT["CL"], dt.date(2026, 12, 22))[i]: v for i, v in {0: (80.0, CLOSE), 1: (79.0, CLOSE), 6: (78.0, MID)}.items()}, dt.date(2026, 12, 22))
check(only_next["spread"] == 1.0 and only_next["slope"] is None and only_next["basis"] == "mixed", "two closes compare, the mid six months out does not")

# missing months: never replaced by a neighbour
out, by, _ = ask({"group": "energy"}, curves={"CL": {k: v for k, v in CL.items() if k not in ("2027-03", "2027-08")}, "NG": {k: v for k, v in NG.items() if k != "2027-01"}})
cl, ng = by["CL"], by["NG"]
check(cl["next"] is None and cl["far"] is None and cl["spread"] is None and cl["slope"] is None and "No quote received for Mar 2027. No quote received for Aug 2027." == cl["note"], f"July and September do not stand in ({cl['note']})")
check(ng["front"] is None and ng["front_month"] == "Jan 2027" and ng["next"] == 3.1425 and ng["spread"] is None and ng["slope"] is None and ng["as_of"] is None, "no front, no spread")
check(out["status"] == "partial" and all(any(m in n for n in out["notes"]) for m in ("WTI crude Mar 2027", "WTI crude Aug 2027", "(Henry Hub) Jan 2027")),
      f"a contract that did not arrive makes the answer partial ({out['notes']})")
held = {k[1]: v for k, v in C._cache.items() if isinstance(k, tuple) and k[0] == "futures_curve"}
check(set(held) == {"CL", "NG"} and all(isinstance(v[1], C.Partial) for v in held.values()), "the short curves are kept as partial")
with patch.object(C, "cache", wraps=C.cache) as cache:
    out, _, _ = ask({"group": "metals"})
check(out["status"] == "ok" and {c.args[1] for c in cache.call_args_list if c.args[0][0] in ("futures_curve", "futures_day")} == {120}, "quotes are held 120 s, no longer")

# ================================================================ 3. failures and refusals
out, by, _ = ask({}, curves={"CL": CL, "GC": GC})
check(set(by) == {"CL", "GC"} and out["status"] == "partial" and any("Natural gas" in n for n in out["notes"]), "curves that fail are named, the others stay")
out, by, _ = ask({"group": "agri"}, stamps={})
check(out.get("as_of") is None and "no date" in out["as_of_na"] and out["status"] == "partial" and by["ZS"]["slope"] == 1.41, "no trade date: the prices stay, undated and partial")
out, by, _ = ask({"group": "metals"}, stamps={"GCZ26.CMX": 1797715242, "HGZ26.CMX": 1797701600})
check_as_of("futures_term_structure", out, "2026-12-19", "metals, both last traded on the 19th")
bad = {"results": [{"expiration": "2027-02", "price": 81.0}, {"expiration": "2027-03", "price": 0, "basis": MID}, {"expiration": None, "price": 5, "basis": MID}]}
C._cache.clear()
with no_retry_delays(), serve({r"/derivatives/futures/curve": bad}):
    try:
        C.dispatch("futures_term_structure", {"now": NIGHT})
        check(False, "answered without usable quotes")
    except C.CompositeError as e:
        check(K.kind_of(e) == "upstream", "no price with a stated basis: an upstream error, not a guess")
refused("futures_term_structure", {"group": "power"}, "input")
refused("futures_term_structure", {"symbol": "CL"}, "input")

# ================================================================ 4. widget and places
w = xwidgets.widgets()["x_futures_term_structure"]
cols = {c["field"]: c for c in w["data"]["table"]["columnsDefs"]}
check(set(cols) == set(ask({"group": "agri"})[1]["ZS"]) - {"_fmt"}, "the table declares exactly the columns of a row")
check(all(c.get("unit") and K.column_unit("futures_term_structure", f) for f, c in cols.items() if c["cellDataType"] == "number"), "every number has a unit and a convention")
check(all(s["name"] == "Yahoo Finance" for s in C.static_sources("futures_term_structure", {})) and "KC=F" in C.static_sources("futures_term_structure", {})[0]["detail"], "sources known without fetching")
tab_of = lambda did, name: next(t for t in next(d for d in L.DASHBOARDS if d["id"] == did)["tabs"] if t["name"] == name)  # noqa: E731
check(tab_of("futures", "Futures")["auto"][-1]["ep"] == "x:futures_term_structure", "futures: last on its tab, so the ids before it do not move")
check([[c["ep"] for c in row] for row in tab_of("commodities", "Prices & Curves")["rows"][2:]] == [["x:futures_term_structure"], ["commodity/price/spot"]],
      "commodities: the term structure right under the four curves")
done("test_curves_comm")
