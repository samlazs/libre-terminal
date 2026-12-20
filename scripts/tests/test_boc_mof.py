"""Offline daily Bank of Canada and Japan MoF history and publication boundaries."""

import datetime as dt
import json
from unittest.mock import patch

from _common import check, done

import composite as C
from composite.rates import yield_store
from composite.rates.sovereign import Observation, YieldKey, bp_change, load_yield


def load(symbol, start, end, source="official", ttl=3600):
    return load_yield("YIELD:" + symbol, start, end, source=source, convention="bond yields",
                      store=yield_store.YieldStore(tail_ttl=ttl))


def valet(url, *args):
    code = url.split("/")[-2]
    check(url == f"https://www.bankofcanada.ca/valet/observations/{code}/json?start_date=2001-01-01&end_date=2001-12-31",
          "one complete Valet partition")
    return json.dumps({"observations": [{"d": "2001-01-03", code: {"v": "0"}},
                                        {"d": "2001-01-02", code: {"v": "5.61"}}]}).encode()


with patch.object(C, "_download", side_effect=valet) as get:
    check(not load("CA2Y", "1999-01-01", "2000-12-31").rows and not get.called, "no pre-2001 Valet request")
    for tenor in (2, 3, 5, 7, 10, 30):
        ca = load(f"CA{tenor}Y", "2000-01-01", "2001-02-01")
        code = "LONG" if tenor == 30 else f"{tenor}YR"
        check(f"/BD.CDN.{code}.DQ.YLD/" in get.call_args.args[0] and ca.key == YieldKey("boc", "bond yields", "CA", tenor)
              and ca.rows == (Observation("2001-01-02", 5.61), Observation("2001-01-03", 0)), f"Valet {code}")
    check(load_yield("YIELD:CA30Y", "2001-01-01", "2001-02-01", source="boc", convention="benchmark") == ca,
          "existing benchmark convention shares the same history")
    check(ca.key.label == "long benchmark", "CA30Y is the designated long benchmark")
    check(load("CA30Y", "2001-01-01", "2001-02-01", "boc") == ca and get.call_count == 6, "sealed Valet reuse")

header = b"Interest Rate,,,\r\nDate,10Y,2Y,40Y\r\n"
archive = header + (b"1974/9/24,-,9.362,-\r\n1986/7/5,5.103,4.913,-\r\n"
                    b"2026/11/30,-0.02,1.8,4.05\r\n2026/12/1,0.01,1.81,4.09\r\n")
current = header + b"2026/12/1,0.03,1.82,-\r\n2026/12/14,2.591,1.791,4.01\r\n"


def mof(url, *args):
    if url.endswith("/historical/jgbcme_all.csv"):
        return archive
    if url.endswith("/interest_rate/jgbcme.csv"):
        return current
    raise AssertionError(url)


with patch.object(yield_store, "today", return_value=dt.date(2026, 12, 15)), \
        patch.object(C, "_download", side_effect=mof) as get:
    check(not load("JP2Y", "1973-01-01", "1973-12-31").rows and not get.called, "no pre-1974 JGB request")
    check(not load("JP10Y", "1974-01-01", "1985-12-31").rows and not get.called, "no 10Y before 1986")
    two = load("JP2Y", "1974-01-01", "2026-12-15")
    check(two.key == YieldKey("mof", "bond yields", "JP", 2) and two.key.label == "semiannual constant maturity"
          and two.rows[0] == Observation("1974-09-24", 9.362) and two.rows[-1] == Observation("2026-12-14", 1.791),
          "JGB full history survives snapshot cutoff")
    ten = load("JP10Y", "1974-01-01", "2026-12-15", "mof")
    check(ten.rows == (Observation("1986-07-05", 5.103), Observation("2026-11-30", -0.02),
                       Observation("2026-12-01", 0.03), Observation("2026-12-14", 2.591)),
          "10Y archive, current correction and non-overlapping sessions")
    check(bp_change(ten, "2026-11-30", "2026-12-01") == 5.0, "negative to positive in basis points")
    check(load("JP40Y", "2026-12-01", "2026-12-01").rows == (Observation("2026-12-01", 4.09),),
          "missing current point preserves archive tenor")
    check(get.call_count == 2, "MoF files shared across years and tenors")
    C._cache.clear()
    get.reset_mock()
    fresh = load("JP10Y", "2026-11-30", "2026-12-15", ttl=0)
    check(not fresh.stale and fresh.rows == ten.rows[1:] and get.call_count == 1
          and get.call_args.args[0].endswith("/jgbcme.csv"), "tail overlap uses current file only")
    C._cache.clear()

with patch.object(yield_store, "today", return_value=dt.date(2027, 1, 5)), \
        patch.object(C, "_download", return_value=header + b"2027/1/4,2.5,1.8,4.1\n") as get:
    check(load("JP10Y", "2027-01-01", "2027-01-05").rows == (Observation("2027-01-04", 2.5),)
          and get.call_count == 1, "new year starts with current file alone")
    C._cache.clear()

for symbol, payload in (("CA2Y", b'{"observations":[{"d":"2026-12-14","wrong":{"v":"3"}}]}'),
                        ("JP5Y", b"Date,2Y,2Y\n2026/12/14,1,2\n")):
    with patch.object(C, "_download", return_value=payload), \
            patch.object(yield_store, "today", return_value=dt.date(2026, 12, 15)):
        try:
            load(symbol, "2026-12-01", "2026-12-14")
        except C.CompositeError as exc:
            check(exc.kind == "upstream", f"{symbol} rejects bad provider columns")
        else:
            check(False, "unexpected provider schema")

C._neg.clear()
with patch.object(yield_store, "today", return_value=dt.date(2026, 12, 16)), \
        patch.object(C, "_download", return_value=b"maintenance") as get:
    stale = load("JP10Y", "2026-11-30", "2026-12-15", ttl=0)
    check(get.call_count == 1 and stale.stale and stale.rows == fresh.rows and stale.saved_at == fresh.saved_at,
          "malformed current JGB file keeps the dated saved tail")

done("BoC and MoF")
