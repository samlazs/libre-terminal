"""Yield-curve source parsers on small recorded samples (Bundesbank, Japan MoF, Tesouro Direto) and the curve store."""

import datetime as dt
import json

from _common import check, done

import composite as c

today = dt.date.today()
d1, d2 = (today - dt.timedelta(days=3)).isoformat(), (today - dt.timedelta(days=2)).isoformat()
SAMPLES = {
    # Bundesbank: tenor codes R005X = 0.5 years, R01XX = 1 year; _FLAGS columns and tenors not kept are skipped
    "bundesbank": ("Date,BBSIS.D.I.ZST.ZI.EUR.S1311.B.A604.R005X.R.A.A._Z._Z.A,BBSIS.D.I.ZST.ZI.EUR.S1311.B.A604.R005X.R.A.A._Z._Z.A_FLAGS,"
                   "BBSIS.D.I.ZST.ZI.EUR.S1311.B.A604.R01XX.R.A.A._Z._Z.A,BBSIS.D.I.ZST.ZI.EUR.S1311.B.A604.R11XX.R.A.A._Z._Z.A,"
                   "BBSIS.D.I.ZST.ZI.EUR.S1311.B.A604.R10XX.R.A.A._Z._Z.A\n"
                   "unit,,,,,\n"
                   f"{d1},1.91,x,1.95,2.4,2.61\n{d2},.,,1.97,2.41,2.63\n"),
    # Japan MoF: header row "Date,1Y,...", dates as YYYY/M/D, "-" for no value
    "mof": ("Interest Rate,,,\nDate,1Y,2Y,10Y,40Y\n"
            f"{today.year - 20}/1/4,0.1,0.2,1.5,\n"
            f"{(today - dt.timedelta(days=3)).strftime('%Y/%m/%d').replace('/0', '/')},0.71,0.92,1.69,-\n"),
    # Tesouro Direto: semicolons, dd/mm/yyyy, comma decimals; only fixed-rate ("Prefixado") bonds not yet matured
    "tesouro": ("Tipo Titulo;Data Vencimento;Data Base;Taxa Compra Manha;Taxa Venda Manha\n"
                f"Tesouro Prefixado;01/01/{today.year + 3};{(today - dt.timedelta(days=3)).strftime('%d/%m/%Y')};13,45;13,57\n"
                f"Tesouro Prefixado com Juros Semestrais;01/01/{today.year + 10};{(today - dt.timedelta(days=3)).strftime('%d/%m/%Y')};;13,90\n"
                f"Tesouro Selic;01/03/{today.year + 2};{(today - dt.timedelta(days=3)).strftime('%d/%m/%Y')};0,05;0,10\n"
                f"Tesouro Prefixado;01/01/2020;01/01/2020;9,0;9,1\n"),
}
saved = c._download, c.cached_disk
try:
    c.cached_disk = lambda name, ttl, fn: fn()
    c._download = lambda url, *a, **k: SAMPLES["bundesbank"].encode()
    buba = c._src_buba()
    check(buba[d1] == [(0.5, 1.91), (1.0, 1.95), (10.0, 2.61)], "Bundesbank: 0.5Y and 1Y codes, 11Y dropped, flags skipped")
    check(buba[d2] == [(1.0, 1.97), (10.0, 2.63)], "Bundesbank: missing value '.' skipped")

    c._download = lambda url, *a, **k: SAMPLES["mof"].encode()
    mof = c._src_mof()
    day = (today - dt.timedelta(days=3)).isoformat()
    check(list(mof) == [day], "MoF: rows older than the curve window dropped")
    check(mof[day] == [(1.0, 0.71), (2.0, 0.92), (10.0, 1.69)], "MoF: '-' skipped, tenors from the header")

    c._download = lambda url, *a, **k: SAMPLES["tesouro"].encode("latin-1")
    tes = c._src_tesouro()
    check(list(tes) == [day], "Tesouro: matured bonds dropped")
    pts = dict(tes[day])
    base = today - dt.timedelta(days=3)
    yrs = [round((dt.date(today.year + n, 1, 1) - base).days / 365.25, 2) for n in (3, 10)]
    check(sorted(pts) == yrs, "Tesouro: maturities in years from the base date")
    check(pts[min(pts)] == 13.45 and pts[max(pts)] == 13.90, "Tesouro: comma decimals; sell rate when the buy rate is empty; Selic bonds ignored")
finally:
    c._download, c.cached_disk = saved

# ---- curve store, per maturity: the newest answer wins for every maturity it has (a corrected value replaces the
# saved one even when that answer is partial), maturities it lacks keep their saved value; history older than 800 days dropped
old_day = (today - dt.timedelta(days=900)).isoformat()
(c.CACHE_DIR).mkdir(parents=True, exist_ok=True)
(c.CACHE_DIR / "curvestore_t.json").write_text(json.dumps({d1: [[1, 2.0], [2, 2.1], [10, 2.5]], old_day: [[1, 1.0]]}), encoding="utf-8")
got = c._curve_store("t", {d1: [(1, 2.2)], d2: [(1, 2.3), (2, 2.4)]})
check([tuple(p) for p in got[d1]] == [(1, 2.2), (2, 2.1), (10, 2.5)], "partial answer: its corrected 1Y (2.0 -> 2.2) wins, the saved 2Y and 10Y stay")
check([tuple(p) for p in got[d2]] == [(1, 2.3), (2, 2.4)] and old_day not in got, "new days added, days older than 800 dropped")
got = c._curve_store("t", {d1: [(1, 2.2), (2, 2.3), (10, 2.6)]})
check([tuple(p) for p in got[d1]] == [(1, 2.2), (2, 2.3), (10, 2.6)], "a full answer overwrites every maturity")
check(json.loads((c.CACHE_DIR / "curvestore_t.json").read_text(encoding="utf-8"))[d1] == [[1, 2.2], [2, 2.3], [10, 2.6]], "saved to disk")
check(not list(c.CACHE_DIR.glob("curvestore_t*.tmp")), "no temporary file left behind")

# ---- a source file that changed shape is a source failure (audit C2): the last saved copy is served, else a plain
# CompositeError, so curves() goes on with the other countries instead of failing for all of them
import io
import zipfile
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w") as z:
    z.writestr("GLC Real daily data current month.xlsx", b"not the nominal file")      # BoE renamed or dropped the nominal file
saved_dl = c._download
try:
    c._download = lambda url, *a, **k: buf.getvalue() if url.endswith(".zip") else b""
    (c.CACHE_DIR / "curve_boe.json").write_text(json.dumps({"t": 0, "v": {d1: [[5.0, 4.1], [10.0, 4.6]]}}), encoding="utf-8")
    c._cache.clear(); c._backoff.clear()
    check(c._src_boe() == {d1: [[5.0, 4.1], [10.0, 4.6]]}, "BoE file without its nominal sheet: the saved curve is served")
    (c.CACHE_DIR / "curve_boe.json").unlink()
    c._cache.clear(); c._backoff.clear()
    try:
        c._src_boe()
        check(False, "BoE format change without a saved copy raises")
    except c.CompositeError as e:
        check("unexpected format" in str(e) and "Bank of England" in str(e), "... a CompositeError naming the source (was StopIteration)")
    page = b"<html><body>Valet is down for maintenance</body></html>"
    c._download = lambda url, *a, **k: page
    c._cache.clear(); c._backoff.clear()
    try:
        c._src_boc()
        check(False, "BoC maintenance page raises")
    except c.CompositeError as e:
        check("Bank of Canada" in str(e), "BoC maintenance page instead of JSON: CompositeError (was JSONDecodeError)")
    c._cache.clear(); c._backoff.clear()
    c._download = lambda url, *a, **k: page if "valet" in url else SAMPLES["bundesbank"].encode()
    got = c.curves(["canada", "germany"])
    check(not got["canada"] and got["germany"], "curves(): Canada's broken file leaves Germany's curve in place")
finally:
    c._download = saved_dl
    c._cache.clear(); c._backoff.clear()

# ---- interpolation between tenors, never extrapolation
pts = [(1.0, 2.0), (2.0, 3.0), (10.0, 4.0)]
check(abs(c._interp(pts, 1.5) - 2.5) < 1e-9 and c._interp(pts, 2.0) == 3.0, "interpolates between and hits exact tenors")
check(c._interp(pts, 30.0) is None and c._interp(pts, 0.25) is None, "never extrapolates")

# ---- U.S.: Treasury's own par curve, across a year boundary and with its 1.5-month bill
from unittest.mock import patch

from composite.rates import chinabond_mas, cnbc
from composite.rates.sovereign import Observation, YieldKey, YieldSeries


def reset():
    c.reset_runtime_caches()


def down(*_a, **_k):
    raise c.CompositeError("The source did not answer.", kind="upstream")


CSV = {2025: 'Date,"1.5 Month","2 Mo","10 Yr"\n12/31/2025,3.70,3.71,4.17\n12/30/2025,3.72,3.73,4.15\n',
       2026: 'Date,"1.5 Month","2 Mo","10 Yr"\n01/05/2026,3.66,3.67,4.20\n01/02/2026,,3.69,4.19\n'}


def annual(url, *_a, **_k):
    year = int(url.split("csv/")[1][:4])
    if year not in CSV:
        raise c.CompositeError("No file", kind="upstream")
    return CSV[year].encode()


try:
    with patch.object(c, "_download", annual), patch.object(c, "_today", lambda: dt.date(2026, 1, 5)):
        reset()
        got = c.curves(["united_states"], [dt.date(2026, 1, 1)])
        check(got["united_states"] == {"2025-12-31": [(0.125, 3.7), (2 / 12, 3.71), (10.0, 4.17)]}, "New Year's Day: the session before, from last year's file")
        check(c.curves(["united_states"])["united_states"] == {"2026-01-05": [(0.125, 3.66), (2 / 12, 3.67), (10.0, 4.2)]}, "the newest session of the new year")
        rows = c.yield_curve_table(country="united_states", compare="")["results"]
        check([r["maturity"] for r in rows] == ["1.5M", "2M", "10Y"], "the 1.5-month bill is not a second 2M")
    del CSV[2026]
    with patch.object(c, "_download", annual), patch.object(c, "_today", lambda: dt.date(2026, 1, 2)):
        reset()
        check(list(c._src_treasury()) == ["2025-12-31", "2025-12-30"], "January 2 before the first publication: last year's curve")
    with patch.object(c, "_download", annual), patch.object(c, "_today", lambda: dt.date(2026, 1, 5)):
        reset()
        try:
            c._src_treasury()
            check(False, "January 5 without this year's file raises")
        except c.CompositeError:
            check(True, "January 5 without this year's file is an outage, not last year's curve")
finally:
    reset()

# ---- daily feeds by tenor: a session keeps only its own yields, a failed tenor is named, a failed feed becomes monthly
FR = {2: {"2026-12-17": 3.40, "2026-12-18": 3.42}, 10: {"2026-12-17": 4.50, "2026-12-18": 4.54}, 30: {"2026-12-17": 5.20}}
asked = []


def feed(symbol, start, end, *, source, convention, store=None):
    asked.append((symbol, source, convention))
    years = int(symbol[8:-1])
    if years == 7:
        down()
    return YieldSeries(YieldKey(source, convention, symbol[6:8], years), tuple(Observation(d, v) for d, v in FR.get(years, {}).items() if start <= d <= end))


MONTHLY = {"short": {"France": [["2026-10-01", 2.2], ["2026-11-01", 2.3]]}, "long": {"France": [["2026-10-01", 4.6], ["2026-11-01", 4.7]]}}
try:
    with patch.object(c, "_today", lambda: dt.date(2026, 12, 21)), patch.object(c, "_oecd_latest", lambda d: MONTHLY[d]):
        with patch("composite.rates.sovereign.load_yield", feed):
            reset()
            got = c._collect(lambda: c.curves(["france"]))
            check(got.value["france"] == {"2026-12-18": [(2.0, 3.42), (10.0, 4.54)]} and got.value["__src__"] == {"france": "tec"},
                  "France: the newest TEC session, without the 30Y of the day before")
            check(got.missing == ["Banque de France 7Y"] and not got.fallbacks, "the tenor that failed is named")
            check(set(a[1:] for a in asked) == {("tec", "constant maturity")} and len(asked) == 10, "every TEC tenor from its own feed")
            out = c.yield_curves(country="france")
            check([t["name"] for t in out["data"]] == ["France (2026-12-18, constant maturity)"] and out["as_of"] == "2026-12-18", "the legend names date and convention")
        with patch("composite.rates.sovereign.load_yield", down):
            reset()
            got = c._collect(lambda: c.curves(["france", "singapore"]))
            check(got.value["france"] == {"2026-11-01": [(0.25, 2.3), (10.0, 4.7)]} and got.value["__src__"]["france"] == "oecd"
                  and got.fallbacks == ["OECD's monthly rates for France used instead: Banque de France did not answer (upstream)"],
                  f"a failed feed: OECD's month under its own name ({got.fallbacks})")
            check(not got.value["singapore"] and set(got.missing) == {"Banque de France", "Singapore"} and got.short,
                  "both are asked again soon, not in 15 minutes")
            out = c.yield_curves(country="france", compare="1M")
            check([t["name"] for t in out["data"]] == ["France (monthly 2026-11: 3M and 10Y only)", "France 1M ago (2026-10-01)"] and out["data"][0]["mode"] == "markers",
                  "the fallback counts back from its own month and draws no line")
    mixed = {"france": {"2025-12-22": [(10.0, 3.6)]}, "__src__": {"france": "tec"}}
    with patch.object(c, "curves", lambda k, dates=None, us_source="auto": mixed if dates else {"france": {"2026-11-01": [(10.0, 4.7)]}, "__src__": {"france": "oecd"}}):
        row = c.yield_curve_table(country="france", compare="1Y")["results"][0]
        check(row["yield"] == 4.7 and "chg_1y" not in row and len(c.yield_curves(country="france", compare="1Y")["data"]) == 1,
              "a monthly average is never compared with a constant maturity")
finally:
    reset()

# ---- today's curve stands when an earlier one is missing (nothing that far back) or fails (named, and asked again soon)
SG = {"2026-12-18": [(2.0, 1.80), (10.0, 2.19)]}
try:
    with patch.object(c, "_today", lambda: dt.date(2026, 12, 21)):
        with patch.object(c, "_src_feed", lambda code, dates=None: SG):
            reset()
            got = c._collect(lambda: c.yield_curve_table(country="singapore", compare="1Y"))
            rows = (got.value if isinstance(got, c.Partial) else got)["results"]
            check(not isinstance(got, c.Partial) and [(r["maturity"], r["yield"], r.get("chg_1y")) for r in rows] == [("2Y", 1.8, None), ("10Y", 2.19, None)],
                  "Singapore, 1Y: the page starts in 2026, so blank comparisons and no fault")
            check([t["name"] for t in c.yield_curves(country="singapore", compare="1Y")["data"]] == ["Singapore (2026-12-18, dealer bid)"], "Singapore chart, 1Y")
        with patch.object(c, "_src_feed", lambda code, dates=None: down() if dates else SG), patch.object(c, "_oecd_latest", lambda d: {}):
            reset()
            got = c._collect(lambda: c.yield_curve_table(country="singapore", compare="1Y"))
            check(len(got.value["results"]) == 2 and got.missing == ["the earlier curves"] and not got.fallbacks, f"a failed comparison is named ({got.missing})")
        with patch.object(c, "_src_feed", lambda code, dates=None: down() if dates else SG), patch.object(c, "_oecd_latest", lambda d: MONTHLY[d]):
            reset()
            got = c._collect(lambda: c.yield_curves(country="france", compare="1M"))
            check(len(got.value["data"]) == 1 and got.missing == ["Banque de France for the earlier dates"] and not got.fallbacks,
                  f"OECD's month is not said to replace a curve that it is not compared with ({got.missing}, {got.fallbacks})")
    with patch.object(c, "_oecd_latest", lambda d: {"Italy": [["2026-10-01", 2.8 if d == "short" else 4.68]] + ([["2026-11-01", 2.9]] if d == "short" else [])}):
        check(c._src_oecd("italy") == {"2026-10-01": [(0.25, 2.8), (10.0, 4.68)]}, "OECD: a month without its 10-year yield yet does not replace the last whole one")
    now, old = {"2026-12-18": [(0.25, 4.4), (0.5, 4.5), (1.0, 4.7), (2.0, 4.8), (10.0, 5.0)]}, {"2025-12-19": [(1.5 / 12, 3.7), (10.0, 4.16)]}
    with patch.object(c, "curves", lambda k, dates=None, us_source="auto": {"united_states": old if dates else now, "__src__": {"united_states": "fred" if dates else "treasury"}}):
        out = c.yield_curves(country="united_states", compare="1Y")
        check(out["data"][1]["name"] == "United States 1Y ago (2025-12-19) (1.5M, 10Y only)" and [s["name"] for s in out["sources"]] == ["US Treasury", "FRED"], "the earlier curve names its tenors and source")
        check([s["name"] for s in c.yield_curve_table(country="united_states", compare="1Y")["sources"]] == ["US Treasury", "FRED"], "table: both sources")
finally:
    reset()

# ---- ChinaBond asks only for the months around a date; MAS keeps the sessions it has shown
months = []
try:
    with patch.object(c, "_today", lambda: dt.date(2026, 12, 21)):
        with patch.object(chinabond_mas, "_month", lambda two, first: months.append((two, first.isoformat())) or {
                t: (Observation(first.isoformat()[:8] + "18", 1.5 + t / 100),) for t in ((2,) if two else (1, 3, 5, 7, 10, 30))}):
            reset()
            got = c._src_feed("chinabond", [dt.date(2025, 12, 18)])
            check(got == {"2025-12-18": [(1.0, 1.51), (2.0, 1.52), (3.0, 1.53), (5.0, 1.55), (7.0, 1.57), (10.0, 1.6), (30.0, 1.8)]}
                  and set(months) == {(True, "2025-12-01"), (False, "2025-12-01")}, "China: one month in both editions")
        page = {"2026-12-18": 2.19}
        with patch("composite.rates.sovereign.load_yield", lambda s, lo, hi, *, source, convention, store=None: YieldSeries(
                YieldKey(source, convention, "SG", int(s[8:-1])), tuple(Observation(d, v) for d, v in page.items()))):
            reset()
            c._src_feed("mas")
            page = {"2026-12-21": 2.15}
            c._cache.clear()
            (c.CACHE_DIR / "curve_mas.json").unlink()
            check([dict(p)[10.0] for _, p in sorted(c._src_feed("mas").items())] == [2.19, 2.15], "Singapore: a session that left the page is kept")
finally:
    reset()

# ---- CNBC beside the curve: separate, dated, only when asked, never in a change
NOW = dt.datetime(2026, 12, 21, 22, 10, tzinfo=dt.timezone.utc)


def quote(key):
    if key.tenor == 30:
        down()
    day = "2026-12-01" if key.tenor == 5 else "2026-12-21"
    return cnbc.Quote(key, Observation(day, 5.016, quote_ts=day + "T17:05:00-05:00"), "Test", "1")


def one_curve(k, dates=None, us_source="auto"):
    day = "2025-12-19" if dates else "2026-12-18"
    return {**{x: {day: [(2.0, 4.0 if dates else 4.8), (10.0, 4.2 if dates else 5.0)]} for x in k}, "__src__": {x: c.COUNTRIES[x][1] for x in k}}


with patch.object(c, "curves", one_curve), patch.object(c, "_today", lambda: NOW.date()):
    with patch.object(cnbc, "quote", quote):
        out = c.yield_curves(country="united_states,euro_area", source="auto")
        extra = out["data"][2]
        check(len(out["data"]) == 3 and extra["name"] == "United States market yield (CNBC)" and extra["x"] == [2, 10] and extra["mode"] == "markers"
              and extra["customdata"] == ["2026-12-21 17:05 EST"] * 2, "market yields: own markers, no 30Y that failed, no 5Y of three weeks ago")
        check(out["as_of"] == "2026-12-21" and out["yield_as_of"] == "2026-12-18" and out["sources"][-1]["name"] == "CNBC"
              and "CNBC" in out["layout"]["annotations"][0]["text"], "the newest figure and the newest official curve are dated apart")
        check(out["notes"] == ["Newest official yield: 2026-12-18"], "the footer date is the quote's: a note gives the curve's")
        rows = {r["maturity"]: r for r in c.yield_curve_table(country="switzerland", compare="1Y", source="auto")["results"]}
        check((rows["10Y"]["yield"], rows["10Y"]["market"], rows["10Y"]["chg_1y"], rows["10Y"]["market_at"]) == (5.0, 5.016, 80.0, "2026-12-21 17:05 EST"),
              "5.00 - 4.20 = 80 bp, from official yields only")
        many = c.yield_curve_table(country="italy", compare="", source="auto")
        check([r["maturity"] for r in many["results"]] == ["2Y", "10Y"] and many["as_of"] == "2026-12-21" and many["yield_as_of"] == "2026-12-18", "table dates")
    with patch.object(cnbc, "quote", down):
        out = c.yield_curves(country="united_states", source="auto")
        check(len(out["data"]) == 1 and out["notes"] == ["CNBC market yields are not available just now: official yields only"] and out["as_of"] == "2026-12-18",
              "CNBC down: the official curve and a note")
    with patch.object(cnbc, "quote", side_effect=AssertionError("CNBC asked")):
        for choice in ("official", "fred"):
            check(len(c.yield_curves(country="united_states", source=choice)["data"]) == 1
                  and "market" not in c.yield_curve_table(country="united_states", source=choice)["results"][0], f"{choice}: no CNBC request")
        check(len(c.yield_curves(country="euro_area", source="auto")["data"]) == 1, "no CNBC symbol for the euro area: no request and no note")

check([s["name"] for s in c.static_sources("yield_curves", {"country": "united_states,singapore"})] == ["US Treasury", "MAS"], "sources named without a request")
opts = {o["value"]: o["label"] for o in c.COUNTRY_OPTIONS}
check((opts["singapore"], opts["switzerland"], opts["italy"]) == ("Singapore", "Switzerland (10Y only)", "Italy (monthly, 3M and 10Y only)"), "the pickers say what each country has")
check(set(c.CURVE_KIND) == set(c.CURVE_SOURCES) == set(c.CURVE_SHORT) == set(c.CURVE_URLS), "every curve source has a kind, a name and a link")
done("test_curves")
