"""Offline BoE history checks with small nested XLSX fixtures."""

import datetime as dt
import io
import zipfile
import zlib
from unittest.mock import patch

from _common import check, done

import composite as C
from composite.rates import curve_sources, gilts, yield_store
from composite.rates.sovereign import Observation, YieldKey, load_yield


def packed(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def workbook(sheet, rows):
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    xml = ['<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1"><v>10</v></c><c r="E1"><v>2</v></c></row>']
    for n, values in enumerate(rows, 2):
        cells = "".join(f'<c r="{col}{n}"><v>{v}</v></c>' for col, v in zip("ABE", values) if v is not None)
        xml.append(f'<row r="{n}">{cells}</row>')
    return packed({
        "xl/workbook.xml": f'<workbook xmlns="{ns}" xmlns:r="{rel}"><sheets>'
                           f'<sheet name="{sheet}" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<Relationships><Relationship Id="rId1" Target="s.xml"/></Relationships>',
        "xl/sharedStrings.xml": f'<sst xmlns="{ns}"><si><t>years:</t></si></sst>',
        "xl/s.xml": f'<worksheet xmlns="{ns}"><sheetData>{"".join(xml)}</sheetData></worksheet>',
    })


def load(years, start, end, convention="zero-coupon", source="official"):
    return load_yield(f"YIELD:UK{years}Y", start, end, source=source, convention=convention,
                      store=yield_store.YieldStore())


old, new = "4. nominal spot curve", "4. spot curve"
dates = ["1979-01-02", "1980-01-02", "1981-01-02", "1982-01-04", "1983-01-04", "1984-01-04", "1985-01-04"]
serials = [28857, 29222, 29588, 29955, 30320, 30685, 31051]
books = {f"GLC Nominal daily data_{i}.xlsx": workbook(old if i < 5 else new, [(s, None, 12 - i)])
         for i, s in enumerate(serials)}
books["GLC Nominal daily data_present.xlsx"] = workbook(new, [(46356, 5.1, 4.7), (46366, None, 4.6)])
archive = packed(books)
latest = packed({"GLC Real daily data current month.xlsx": b"unrelated",
                 "GLC Nominal daily data current month.xlsx": workbook(new, [
                     ("#VALUE!", 35, 35), (46366.5, 35, 35), (46366, None, 4.5), (46367, 5.0200, 4.5583)])})
par = (b"DATE,IUDLNPY,IUDSNPY,IUDMNPY\r\n01 Nov 1993,,,7.0536\r\n"
       b"10 Dec 2026,5.4078,4.7675,5.0741\r\n11 Dec 2026,5.3451,4.6686,\r\n")


def download(url, *args, **kwargs):
    if url.endswith("glcnominalddata.zip"):
        return archive
    if url.endswith("latest-yield-curve-data.zip"):
        return latest
    if "_iadb-fromshowcolumns.asp" in url and "SeriesCodes=IUDSNPY,IUDMNPY,IUDLNPY&" in url:
        return par
    raise AssertionError(url)


day = "2026-12-11"
with patch.object(yield_store, "today", return_value=dt.date(2026, 12, 14)), \
        patch.object(C, "_download", side_effect=download) as get:
    two = load(2, "1979-01-01", day)
    check(two.key == YieldKey("boe", "zero-coupon", "UK", 2), "official spot identifies BoE")
    check(two.rows == tuple(Observation(d, 12 - i) for i, d in enumerate(dates)) + (
        Observation("2026-11-30", 4.7), Observation("2026-12-10", 4.5), Observation(day, 4.5583)),
        "eight books, pre-30000 dates, latest supersedes archive, invalid serials ignored")
    check(get.call_count == 2, "one download per ZIP across years, no IADB")
    check(load(2, dates[0], dates[0], source="boe").as_of == dates[0] and get.call_count == 2,
          "explicit BoE and official share sealed year")
    check(not list(C.CACHE_DIR.rglob("*.zip")) and list(C.CACHE_DIR.rglob("tail-2026.json")),
          "only parsed history persisted")

    spot = load(10, "2026-12-10", day)
    check(spot.rows == (Observation(day, 5.0200),), "10Y missing on Dec 10")
    for years, pct in [(5, 4.7675), (10, 5.0741), (20, 5.4078)]:
        series = load(years, "2026-12-10", "2026-12-10", "par")
        check(series.key == YieldKey("boe", "par", "UK", years)
              and series.rows == (Observation("2026-12-10", pct),), f"exact {years}Y nominal par column")
    check(load(10, "1993-01-01", "1993-11-01", "par").rows == (Observation("1993-11-01", 7.0536),),
          "10Y first par session")
    C._cache.clear()
    get.reset_mock()
    check(load(10, "2026-12-10", day, source="boe") == spot
          and load(10, "2026-12-10", day, "par", "boe").rows == (Observation("2026-12-10", 5.0741),)
          and not get.called, "neither convention fills gaps in the other on disk")
    try:
        load(2, day, day, "par")
    except ValueError:
        check(not get.called, "unsupported par tenor rejected before dispatch")
    else:
        check(False, "no UK2Y par")

    warm = load_yield("YIELD:UK2Y", "2026-11-30", day, source="official", convention="zero-coupon",
                      store=yield_store.YieldStore(tail_ttl=0))
    check(not warm.stale and warm.rows == two.rows[-3:] and get.call_count == 1
          and get.call_args.args[0].endswith(gilts._LATEST), "warm overlap bridges saved November without archive")
    check(list(gilts.daily(two.key, dates[0], dates[2])) == list(two.rows[:3]), "multi-year spot window")
    check(list(gilts.daily(YieldKey("boe", "par", "UK", 10), "1993-11-01", day)) ==
          [Observation("1993-11-01", 7.0536), Observation("2026-12-10", 5.0741)], "multi-year par window")
    C._cache.clear()

jan = packed({"Nominal daily.xlsx": workbook(new, [(46024, 4.2, 4.1)])})
with patch.object(yield_store, "today", return_value=dt.date(2026, 1, 5)), \
        patch.object(C, "_download", return_value=jan) as get:
    check(list(gilts.daily(two.key, "2026-01-01", "2026-01-05")) == [Observation("2026-01-02", 4.1)]
          and get.call_count == 1 and get.call_args.args[0].endswith(gilts._LATEST), "January starts after holiday")
    C._cache.clear()

missing = packed({"Nominal daily.xlsx": workbook("other", [(46367, 5, 4)])})
with patch.object(C, "_download", return_value=missing):
    try:
        gilts._spot(gilts._LATEST)
    except C.CompositeError as exc:
        check(exc.kind == "upstream", "missing spot sheet is a provider error")
    else:
        check(False, "missing sheet rejected")

for error in (zlib.error("invalid deflate"), EOFError()):
    with patch.object(C, "_download", return_value=latest), patch.object(zipfile.ZipFile, "read", side_effect=error):
        try:
            gilts._spot(gilts._LATEST)
        except C.CompositeError as exc:
            check(exc.kind == "upstream" and exc.__cause__ is error, "corrupt compressed data is upstream")
        else:
            check(False, "corruption rejected")

with patch.object(C, "_xlsx_rows", return_value=[(1, {"A": "1", "B": "2"}), (4, {"A": "years:", "B": "2"}),
                                                 (5, {"A": "46367", "B": "4.5583"})]):
    check(curve_sources._boe_sheet(None, new, {2}) == {day: [(2, 4.5583)]}, "skip pre-header numeric rows")

# A malformed refresh must leave the saved spot tail usable and dated.
with patch.object(yield_store, "today", return_value=dt.date(2026, 12, 15)), \
        patch.object(C, "_download", return_value=b"not a ZIP") as get:
    stale = load_yield("YIELD:UK10Y", "2026-12-10", day, source="official", convention="zero-coupon",
                       store=yield_store.YieldStore(tail_ttl=0))
    check(stale.stale and stale.rows == spot.rows and stale.saved_at == spot.saved_at
          and get.call_count == 1 and get.call_args.args[0].endswith("latest-yield-curve-data.zip"),
          "bad latest ZIP preserves the spot tail without par fallback")

with patch.object(C, "_download", return_value=par.replace(b"IUDMNPY", b"IUDMNZC")):
    try:
        load(10, "2000-01-01", "2000-12-31", "par")
    except C.CompositeError as exc:
        check(exc.kind == "upstream", "spot column rejected in a par response")
    else:
        check(False, "IADB spot cannot populate a par partition")

check([curve_sources._excel_date(s) for s in (1, 59, 60, 61, 28857)] ==
      ["1900-01-01", "1900-02-28", None, "1900-03-01", "1979-01-02"], "Excel leap-year bug")
check(all(curve_sources._excel_date(s) is None for s in (None, 0, -1, 1.5, "NaN", "inf", 2958466)),
      "invalid Excel dates rejected")

done("Gilts")
