"""Offline Banque de France TEC and Banco de España daily sovereign series."""

import datetime as dt
import itertools
from unittest.mock import patch

from _common import check, done, make_tmp_dir

import composite as C
from composite.core.cache import REFRESH_SINCE
from composite.rates import tec_bde, yield_store
from composite.rates.sovereign import Observation, YieldKey, load_yield

FR = "https://webstat.banque-france.fr/export/csv-columns/fr/selection/5385693"
ES = "https://www.bde.es/webbe/es/estadisticas/compartido/datos/csv/si_1_2.csv"
# The exported order is neither numeric nor guaranteed. 905797 is volatility.
tec = """Titre :;10 ans;1 an;2 ans;25 ans;30 ans
Code série :;FM.D.FR.EUR.FR2.BB.FRMOYTEC10.HSTA;FM.D.FR.EUR.FR2.BB.FRMOYTEC1.HSTA;FM.D.FR.EUR.FR2.BB.FRMOYTEC2.HSTA;FM.D.FR.EUR.FR2.BB.FRMOYTEC25.HSTA;FM.D.FR.EUR.FR2.BB.FRMOYTEC30.HSTA
Unité :;Pourcent (PC);Pourcent (PC);Pourcent (PC);Pourcent (PC);Pourcent (PC)
Source :;Euronext;Euronext;Euronext;Euronext;Euronext
2026-12-14;4,424;3,29;"3,417";4,81;4,92
2026-12-13;-;-;-;-;-
2026-12-12;;;;;
2025-11-03;3,55;0;-0,123;4,01;4,12
2006-10-24;3,82;3,41;3,60;4,04;4,09
2006-10-02;3,70;3,40;3,55;-;3,96
2004-11-03;3,97;2,27;2,49;-;-
""".encode("utf-8-sig")
bde = '''"CÓDIGO DE LA SERIE",DPUDTGH000VR,DPUG0B1F0ZQ,DPUG0B1F0ZP,DPUDTES00U7,DPUG0B1F0ZO,DPUG0B1F0ZR,DPUG0B1F0ZN
"NÚMERO SECUENCIAL",905797,905798,905796,905793,905795,905799,905794
"DESCRIPCIÓN DE LA SERIE","Volatilidad","15 años","10 años","12 meses","5 años","30 años","3 años"
"FRECUENCIA","LABORABLE","LABORABLE","LABORABLE","LABORABLE","LABORABLE","LABORABLE","LABORABLE"
"03 ENE 2000",25.044,5.967,5.629,3.768,5.165,6.153,4.737
"04 ABR 2025",6,2.5,-0.05,0,1,3,2
"09 DIC 2026",6,3.924,"_",2.951,3.306,4.302,3.184
"10 DIC 2026",6.654,3.997,3.712,3.047,3.291,4.299,3.162
"FUENTE","","","","","","",""
"NOTAS","","","","","","",""
'''.encode("latin-1")


def load(symbol, start="1999-01-01", end="2026-12-14", source="official"):
    return load_yield("YIELD:" + symbol, start, end, source=source, store=yield_store.YieldStore(),
                      convention="constant maturity" if symbol.startswith("FR") else "benchmark")


clicks = itertools.count(1)


def refresh(symbol):
    with patch("time.monotonic_ns", return_value=next(clicks)) as tick:
        token = REFRESH_SINCE.set(tick())
        try:
            return load(symbol, "2026-01-01")
        finally:
            REFRESH_SINCE.reset(token)


files = {FR: tec, ES: bde}
with patch.object(yield_store, "today", return_value=dt.date(2026, 12, 14)), \
        patch.object(C, "_download", side_effect=lambda url, *_: files[url]) as get, \
        patch.object(tec_bde, "_parse_tec", wraps=tec_bde._parse_tec) as parse_tec, \
        patch.object(tec_bde, "_parse_bde", wraps=tec_bde._parse_bde) as parse_bde:
    check(not load("FR2Y", end="2003-12-31").rows and not load("ES10Y", end="1999-12-31").rows
          and not get.called, "no download before the first year")
    check(not load("FR25Y", end="2005-12-31").rows and not load("FR30Y", end="2005-12-31").rows
          and not get.called, "no download before FR25Y/FR30Y 2006 launch")
    fr = load("FR2Y")
    check(fr.key == YieldKey("tec", "constant maturity", "FR", 2) and fr.rows == (
        Observation("2004-11-03", 2.49), Observation("2006-10-02", 3.55),
        Observation("2006-10-24", 3.6), Observation("2025-11-03", -0.123), Observation("2026-12-14", 3.417)),
        "TEC decimal commas, descending dates and absent cells")
    check(load("FR10Y", "2026-12-14").rows == (Observation("2026-12-14", 4.424),), "distinct TEC 10Y column")
    check(load("FR1Y", "2025-01-01", "2025-12-31").rows == (Observation("2025-11-03", 0),), "zero survives")
    fr25 = load("FR25Y")
    fr30 = load("FR30Y")
    check(fr25.rows[0] == Observation("2006-10-24", 4.04) and fr30.rows[:2] == (
        Observation("2006-10-02", 3.96), Observation("2006-10-24", 4.09)), "FR25Y and FR30Y own launch dates")
    check(get.call_count == 1 and parse_tec.call_count == 1 and get.call_args.args[0] == FR,
          "one TEC download and one parse across years and tenors")

    es = load("ES10Y")
    check(es.key == YieldKey("bde", "benchmark", "ES", 10) and es.rows == (
        Observation("2000-01-03", 5.629), Observation("2025-04-04", -0.05), Observation("2026-12-10", 3.712)),
        "Spanish dates and 905796 only, no underscore carry")
    for tenor, expected in ((1, 3.047), (3, 3.162), (5, 3.291), (15, 3.997), (30, 4.299)):
        check(load(f"ES{tenor}Y", "2026-12-10").rows == (Observation("2026-12-10", expected),),
              f"BdE {tenor}Y by sequential number")
    check(load("ES1Y", "2026-12-10").key.label == "12-month Treasury bill", "identify the 1Y bill")
    check(get.call_count == 2 and parse_bde.call_count == 1 and get.call_args.args[0] == ES,
          "one BdE download and one parse across years and tenors")

    with patch.object(C, "cached", side_effect=AssertionError("expected a disk hit")):
        for symbol, source, row in (("FR2Y", "tec", fr.rows[3:4]), ("ES10Y", "bde", es.rows[1:2])):
            check(load(symbol, "2025-01-01", "2025-12-31", source).rows == row,
                  f"{source} sealed year shared with official")
        check(load("FR25Y", "1999-01-01", "2006-12-31").rows == fr25.rows[:1]
              and load("FR30Y", "1999-01-01", "2006-12-31").rows == fr30.rows[:2],
              "FR25Y and FR30Y full-history sealed reads never re-fetch pre-2006 empty years")
    files[FR] = tec.replace(b"3,417", b"3,420")
    check(refresh("FR2Y").rows == (Observation("2026-12-14", 3.42),), "manual refresh corrects the TEC tail")
    files[ES] = bde.replace(b"10 DIC 2026", b"31 FEB 2026")
    check(refresh("ES3Y").stale, "invalid Spanish session date rejects the refresh")
    C._neg.clear()
    before_missing = get.call_count
    files[ES] = bde.replace(b"905796", b"905797")
    stale = refresh("ES10Y")
    check(get.call_count == before_missing + 1 and stale.stale and stale.saved_at == es.saved_at
          and stale.rows == es.rows[-1:], "missing BdE number fetches and retains the dated last good tail")
    C._neg.clear()
    before_dup = get.call_count
    files[FR] = tec.replace(b"TEC10.", b"TEC2.")
    stale = refresh("FR2Y")
    check(get.call_count == before_dup + 1 and stale.stale and stale.rows == (Observation("2026-12-14", 3.42),),
          "duplicate TEC code fetches and fails closed")

# A transient HTTP 200 HTML page must fail inside C.cached (NEG_TTL only), never poisoning a 60s cache.
C.reset_runtime_caches()
bad_then_good = iter([b"<html>maintenance</html>", tec])
with patch.object(yield_store, "today", return_value=dt.date(2026, 12, 14)), \
        patch.object(C, "CACHE_DIR", make_tmp_dir()), \
        patch.object(C, "NEG_TTL", 0), \
        patch.object(C, "_download", side_effect=lambda *_: next(bad_then_good)) as get:
    fresh_store = yield_store.YieldStore()
    try:
        load_yield("YIELD:FR2Y", "2026-12-14", "2026-12-14", source="official",
                   store=fresh_store, convention="constant maturity")
        check(False, "HTML export must raise upstream error")
    except C.CompositeError as exc:
        check(exc.kind == "upstream", f"HTML export raises upstream ({exc.kind})")
    recovered = load_yield("YIELD:FR2Y", "2026-12-14", "2026-12-14", source="official",
                           store=fresh_store, convention="constant maturity")
    check(recovered.rows == (Observation("2026-12-14", 3.417),) and get.call_count == 2,
          "bad export is not positively cached for 60s and recovers immediately after NEG_TTL")

# One unusable column fails alone, is asked again after NEG_TTL, and never shortens a complete export's minute.
names = [f"FM.D.FR.EUR.FR2.BB.FRMOYTEC{t}.HSTA" for t in (1, 2, 3, 5, 7, 10, 15, 20, 25, 30)]


def export(codes, cells, *days):
    body = "".join(f"{day};{';'.join(cells)}\n" for day in days or ("2004-11-03", "2026-12-14"))
    return ("Code série :;" + ";".join(codes) + "\n" + body).encode("utf-8-sig")


def raw_column(tenor, lo="2004-11-03", hi="2026-12-14"):
    return tuple(tec_bde.daily(YieldKey("tec", "constant maturity", "FR", tenor), lo, hi))


good = ["1,5"] * 10
broken = {
    "missing": export(names[:5] + ["OTHER"] + names[6:], good),
    "repeated": export(names[:5] + [names[5]] * 2 + names[7:], good),
    "unreadable": export(names, good[:5] + ["n.d."] + good[6:]),
    "empty": export(names, good[:5] + ["-"] + good[6:]),
    "conflicting": export(names, good) + ("2026-12-14;" + ";".join(good[:5] + ["1,6"] + good[6:])).encode(),
    "early cut": export(names, good).replace(b"2004-11-03;1,5;1,5;1,5;1,5;1,5;1,5", b"2004-11-03;1,5;1,5;1,5;1,5;1,5;-"),
    "late cut": export(names, good).replace(b"2026-12-14;1,5;1,5;1,5;1,5;1,5;1,5", b"2026-12-14;1,5;1,5;1,5;1,5;1,5;-"),
}
now = [5000.0]
for label, body in broken.items():
    C.reset_runtime_caches()
    answers = [body, export(names, good)]
    with patch.object(C, "_download", side_effect=lambda *_, answers=answers: answers.pop(0)) as get, \
            patch.object(yield_store, "today", return_value=dt.date(2026, 12, 14)), \
            patch("composite.core.cache.time.monotonic", side_effect=lambda: now[0]):
        healthy = C._collect(lambda: raw_column(2))
        check(not isinstance(healthy, C.Partial) and healthy[0] == Observation("2004-11-03", 1.5),
              f"{label} 10Y leaves 2Y whole, without a partial note")
        try:
            raw_column(10)
            check(False, f"{label} column must fail")
        except C.CompositeError as exc:
            check(exc.kind == "upstream" and get.call_count == 1, f"{label} column fails alone")
        now[0] += C.NEG_TTL + 1
        check(len(raw_column(10)) == 2 and get.call_count == 2, f"{label} column recovers after NEG_TTL")
        now[0] += 40
        check(len(raw_column(2)) == 2 and get.call_count == 2, "a complete export is shared for its minute")
C.reset_runtime_caches()
with patch.object(C, "_download", return_value=export(names, good, "2010-01-04", "2020-12-02")), \
        patch.object(yield_store, "today", return_value=dt.date(2021, 1, 2)) as clock:
    check(len(raw_column(2, "2010-01-04", "2020-12-31")) == 2, "window inside a shortened history, one month of lag")
    for lo, hi, now_ in (("2004-11-03", "2020-12-02", "2021-01-02"), ("2010-01-04", "2020-12-31", "2021-12-21"),
                         ("2010-01-04", "2021-01-02", "2021-01-22")):
        clock.return_value = dt.date.fromisoformat(now_)
        try:
            raw_column(2, lo, hi)
            check(False, "a cut history must not seal years as complete")
        except C.CompositeError as exc:
            check(exc.kind == "upstream", "a cut history is reported")

done("France TEC and Spain BdE")
