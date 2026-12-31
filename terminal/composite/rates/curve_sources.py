"""Country curve metadata and official central-bank / MoF / OECD curve fetchers."""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re
import xml.etree.ElementTree as ET
import zipfile

import composite as C

# ---------------------------------------------------------------- sovereign curves
# key -> (label, curve source, unused, ISO2 for BIS policy rates)
# Daily official curves where a keyless official source exists; everywhere else the OECD's monthly 3-month and 10-year
# rates, shown as two points and labelled as such (no curve is drawn through them).
COUNTRIES = {
    "united_states": ("United States", "treasury", None, "US"),
    "euro_area": ("Euro area (AAA govt)", "ecb", None, "XM"),
    "germany": ("Germany", "buba", None, "XM"),
    "united_kingdom": ("United Kingdom", "boe", None, "GB"),
    "japan": ("Japan", "mof", None, "JP"),
    "canada": ("Canada", "boc", None, "CA"),
    "sweden": ("Sweden", "riks", None, "SE"),
    "brazil": ("Brazil", "tesouro", None, "BR"),
    "france": ("France", "tec", None, "XM"),
    "italy": ("Italy", "oecd", None, "XM"),
    "spain": ("Spain", "bde", None, "XM"),
    "netherlands": ("Netherlands", "oecd", None, "XM"),
    "belgium": ("Belgium", "oecd", None, "XM"),
    "austria": ("Austria", "oecd", None, "XM"),
    "portugal": ("Portugal", "oecd", None, "XM"),
    "ireland": ("Ireland", "oecd", None, "XM"),
    "greece": ("Greece", "oecd", None, "XM"),
    "finland": ("Finland", "oecd", None, "XM"),
    "switzerland": ("Switzerland", "snb", None, "CH"),
    "norway": ("Norway", "norges", None, "NO"),
    "denmark": ("Denmark", "oecd", None, "DK"),
    "poland": ("Poland", "oecd", None, "PL"),
    "czech_republic": ("Czechia", "oecd", None, "CZ"),
    "hungary": ("Hungary", "oecd", None, "HU"),
    "australia": ("Australia", "rba", None, "AU"),
    "new_zealand": ("New Zealand", "oecd", None, "NZ"),
    "south_korea": ("South Korea", "oecd", None, "KR"),
    "china": ("China", "chinabond", None, "CN"),
    "singapore": ("Singapore", "mas", None, "SG"),
    "india": ("India", "oecd", None, "IN"),
    "mexico": ("Mexico", "oecd", None, "MX"),
    "chile": ("Chile", "oecd", None, "CL"),
    "colombia": ("Colombia", "oecd", None, "CO"),
    "israel": ("Israel", "oecd", None, "IL"),
    "south_africa": ("South Africa", "oecd", None, "ZA"),
}

CURVE_SOURCES = {"fed": "Federal Reserve (Treasury par curve)", "ecb": "ECB (AAA-rated euro-area government curve)", "buba": "Deutsche Bundesbank (Bund curve, Svensson)",
                 "boe": "Bank of England (gilt nominal spot curve)", "mof": "Japan Ministry of Finance (JGB yields)", "boc": "Bank of Canada (benchmark bonds and T-bills)",
                 "riks": "Sveriges Riksbank (T-bills and government bonds)", "tesouro": "Tesouro Direto (fixed-rate bonds, buy rates)", "oecd": "OECD (monthly 3-month and 10-year rates)",
                 "fred": "FRED (Treasury constant-maturity yields, Fed H.15)", "treasury": "US Treasury (daily par yield curve)",
                 "bbssy": "Deutsche Bundesbank (current benchmark issues)", "tec": "Banque de France (TEC constant maturities)",
                 "bde": "Banco de España (benchmark bonds)", "rba": "Reserve Bank of Australia (interpolated benchmarks, table F2)",
                 "norges": "Norges Bank (generic government bond yields)", "snb": "Swiss National Bank (10-year spot rate, last year only)",
                 "chinabond": "ChinaBond (fitted government curve, 2Y rounded to 0.01)", "mas": "Monetary Authority of Singapore (SGS benchmark dealer bids)"}

CURVE_URLS = {"fed": "https://www.federalreserve.gov/releases/h15/", "ecb": "https://data.ecb.europa.eu/data/datasets/YC",
              "buba": "https://www.bundesbank.de/en/statistics/money-and-capital-markets/interest-rates-and-yields/term-structure-of-interest-rates",
              "boe": "https://www.bankofengland.co.uk/statistics/yield-curves", "mof": "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/index.htm",
              "boc": "https://www.bankofcanada.ca/rates/interest-rates/", "riks": "https://www.riksbank.se/en-gb/statistics/interest-rates-and-exchange-rates/",
              "tesouro": "https://www.tesourodireto.com.br/", "oecd": "https://data-explorer.oecd.org/", "fred": "https://fred.stlouisfed.org/series/DGS10",
              "treasury": "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_yield_curve",
              "bbssy": "https://www.bundesbank.de/en/statistics/money-and-capital-markets/interest-rates-and-yields",
              "tec": "https://webstat.banque-france.fr/en/", "bde": "https://www.bde.es/webbe/en/estadisticas/",
              "rba": "https://www.rba.gov.au/statistics/tables/", "norges": "https://www.norges-bank.no/en/topics/statistics/",
              "snb": "https://www.snb.ch/public/rates/interestRates", "chinabond": "https://yield.chinabond.com.cn/",
              "mas": "https://eservices.mas.gov.sg/statistics/fdanet/SgsBenchmarkIssuePrices.aspx"}

CURVE_SHORT = {"fed": "Federal Reserve", "ecb": "ECB", "buba": "Bundesbank", "boe": "Bank of England", "mof": "Japan MoF", "boc": "Bank of Canada",
               "riks": "Riksbank", "tesouro": "Tesouro Direto", "oecd": "OECD", "fred": "FRED", "treasury": "US Treasury",
               "bbssy": "Bundesbank", "tec": "Banque de France", "bde": "Banco de España", "rba": "RBA", "norges": "Norges Bank", "snb": "SNB",
               "chinabond": "ChinaBond", "mas": "MAS"}

# What each curve is: par yields and zero-coupon (spot) yields differ by tens of bp at the long end of a steep curve, so a
# chart mixing them says so. Fed and FRED: Treasury par curve (H.15). ECB: spot rates (the backend's default
# yield_curve_type). Bundesbank BBSIS ZST: "method by Svensson", a fitted zero-coupon curve. BoE: nominal spot curve.
# The rest are yields of actual bonds (MoF JGB, benchmark bonds, Tesouro buy rates); OECD: monthly averages.
CURVE_KIND = {"fed": "par", "fred": "par", "ecb": "zero-coupon", "buba": "zero-coupon", "boe": "zero-coupon", "mof": "bond yields",
              "boc": "bond yields", "riks": "bond yields", "tesouro": "bond yields", "oecd": "monthly averages",
              "treasury": "par", "bbssy": "current issues", "tec": "constant maturity", "bde": "benchmark bonds", "rba": "interpolated benchmark",
              "norges": "generic", "snb": "zero-coupon", "chinabond": "fitted government curve", "mas": "dealer bid"}

# Daily feeds read tenor by tenor from sovereign.py. Sweden, Brazil and the others above have a whole-curve source.
CURVE_FEEDS = {"bbssy": ("DE", "current issues"), "tec": ("FR", "constant maturity"), "bde": ("ES", "benchmark"), "rba": ("AU", "benchmark"),
               "norges": ("NO", "generic"), "snb": ("CH", "zero-coupon"), "chinabond": ("CN", "government"), "mas": ("SG", "dealer bid")}


def curve_label(code):
    """'Bundesbank (zero-coupon)': the source and what kind of curve it publishes."""
    return f"{CURVE_SHORT.get(code, code)} ({CURVE_KIND[code]})" if code in CURVE_KIND else CURVE_SHORT.get(code, code)


FRED_CURVE = [("DGS1MO", 1 / 12), ("DGS3MO", 0.25), ("DGS6MO", 0.5), ("DGS1", 1.0), ("DGS2", 2.0), ("DGS3", 3.0), ("DGS5", 5.0), ("DGS7", 7.0),
              ("DGS10", 10.0), ("DGS20", 20.0), ("DGS30", 30.0)]


def curve_source(code, country_label=""):
    detail = CURVE_SOURCES.get(code, code) + (f": {country_label}" if country_label else "")
    if code == "fred":
        detail += " (series " + ", ".join(i for i, _ in FRED_CURVE) + ")"
    return C.src(CURVE_SHORT.get(code, code), detail, CURVE_URLS.get(code, ""))


def fed_treasury_rates(start, end):
    """H.15 daily constant maturities. Only the V5 response uses fractional yields."""
    def run():
        rows = C.api(C.V5, "fixedincome/government/treasury_rates", provider="federal_reserve",
                     start_date=start, end_date=end)
        if not isinstance(rows, list) or not rows or any(not isinstance(r, dict) for r in rows):
            raise C.CompositeError("No daily H.15 rates returned.", kind="upstream")
        return rows

    return C.cached(("h15", start, end), 60, run)


def _dgs_table(sid):
    """FRED's keyless series table splits the first 1,000 rows from the rest."""
    page = C.fetch(f"https://fred.stlouisfed.org/data/{sid}.txt", provider="fred", parse="text")
    dates = re.search(r"<td>(\d{4}-\d\d-\d\d) to (\d{4}-\d\d-\d\d)</td>", page)
    if not dates or not all(f"<td>{text}</td>" in page for text in (sid, "Daily", "Percent")):
        return None
    rows = re.findall(r"<th\b[^>]*>(\d{4}-\d\d-\d\d)</th>\s*<td\b[^>]*>\s*([^<\s]+)\s*</td>", page)
    rows.extend(re.findall(r"#(\d{4}-\d\d-\d\d)\|[ \t]*(\S+)", page))
    if not rows or (rows[0][0], rows[-1][0]) != dates.groups():
        return None
    return rows


def fred_treasury_rates(tenor, start):
    """FRED returns percentage points, including through its public CSV fallback."""
    sid = next(sid for sid, years in FRED_CURVE if years == tenor)

    def run():
        # FRED's public table also serves the full archive when dated CSV downloads fail.
        if start < "1990":
            try:
                rows = _dgs_table(sid)
            except C.CompositeError as exc:
                if exc.kind == "rate_limited":
                    raise
            else:
                if rows:
                    return rows
        series, _ = C._fred_any([sid], start)
        return series.get(sid, ())

    return C.cached(("dgs", sid, start), 60, run)


def _src_fred_us():
    """U.S. Treasury curve from FRED's constant-maturity series (the Fed's H.15 numbers): the alternative to the Fed route."""
    ser, _ = C._fred([i for i, _ in FRED_CURVE], C._curve_since().isoformat())
    out = {}
    for sid, yrs in FRED_CURVE:
        for d, v in ser.get(sid, []):
            out.setdefault(d, []).append((yrs, v))
    return {d: sorted(p) for d, p in out.items() if len(p) >= 6}


_COVERAGE = {"oecd": " (monthly, 3M and 10Y only)", "snb": " (10Y only)"}
COUNTRY_OPTIONS = [{"label": v[0] + _COVERAGE.get(v[1], ""), "value": k} for k, v in COUNTRIES.items()]


def monthly_name(key):
    """The name a country's OECD rates go under. The daily euro-area curve is of AAA governments only, the OECD's rate is of all."""
    return "Euro area" if key == "euro_area" else COUNTRIES[key][0] if key in COUNTRIES else key.replace("_", " ").title()


PLAIN_COUNTRY_OPTIONS = [{"label": monthly_name(k), "value": k} for k in COUNTRIES]

TENORS = [("m3", 0.25, "3M"), ("y1", 1, "1Y"), ("y2", 2, "2Y"), ("y5", 5, "5Y"), ("y10", 10, "10Y"), ("y30", 30, "30Y")]

CURVE_DAYS = 420                     # history kept per source: enough for "1 year ago" comparisons


def _curve_since():
    return dt.date.today() - dt.timedelta(days=CURVE_DAYS)


def _curve_fetch(code, ttl, run):
    """cached_disk for a curve source, where a file that changed shape (a renamed sheet, a new date format, a
    maintenance page instead of JSON) counts as the source failing, like a timeout: the last saved curves are served
    and curves() goes on with the other countries. Without this a parser's StopIteration or ValueError escaped
    curves() and blanked every country."""
    who = CURVE_SHORT.get(code, code)

    def guarded():
        try:
            return run()
        except C.CompositeError:
            raise
        except (KeyError, IndexError, ValueError, TypeError, AttributeError, StopIteration, zipfile.BadZipFile, ET.ParseError, csv.Error) as e:
            raise C.CompositeError(f"{who} answered in an unexpected format ({type(e).__name__}); its file may have changed.") from e
    return C.cached_disk(f"curve_{code}", ttl, guarded)


def buba_current_issues(start, end, *, store=None):
    """German benchmark bonds in years and percent, separate from the Svensson curve."""
    from .sovereign import TENORS, load_yield

    out = {}
    for years in TENORS["bbssy", "current issues", "DE"]:
        series = load_yield(f"YIELD:DE{years}Y", start, end, source="official", convention="current issues", store=store)
        for row in series.rows:
            out.setdefault(row.date, []).append((years, row.yield_pct))
    return out


def _src_buba():
    """Germany: Bundesbank daily Svensson zero-coupon curve for listed Federal securities (0.5 to 30 years)."""
    keep = {0.5, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 15, 20, 25, 30}

    def run():
        url = ("https://api.statistiken.bundesbank.de/rest/data/BBSIS/D.I.ZST.ZI.EUR.S1311.B.A604..R.A.A._Z._Z.A"
               f"?format=csv&lang=en&startPeriod={C._curve_since().isoformat()}")
        rows = list(csv.reader(io.StringIO(C._download(url, 90).decode("utf-8-sig", "replace"))))
        if not rows:
            raise C.CompositeError("Bundesbank returned nothing.")
        cols = {}
        for i, k in enumerate(rows[0]):
            m = re.search(r"\.A604\.R(\d+)(X|XX)\.", k)
            if m and not k.endswith("_FLAGS"):
                yrs = int(m.group(1)) if m.group(2) == "XX" else int(m.group(1)) / 10
                if yrs in keep:
                    cols[i] = float(yrs)
        out = {}
        for r in rows[1:]:
            if r and re.match(r"\d{4}-\d{2}-\d{2}$", r[0]):
                pts = [(y, v) for i, y in cols.items() if i < len(r) and (v := C._num_or_none(r[i])) is not None]
                if pts:
                    out[r[0]] = sorted(pts)
        if not out:
            raise C.CompositeError("Bundesbank returned no curve data.")
        return C._curve_store("buba", out)
    return C._curve_fetch("buba", 6 * 3600, run)


_MOF_URL = "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/"
_MOF_ARCHIVE = "historical/jgbcme_all.csv"
_MOF_CURRENT = "jgbcme.csv"


def _mof_file(file, since=""):
    """Read JGB percentage yields by year. Only snapshots supply a rolling cutoff."""
    raw = C._download(_MOF_URL + file, 60)
    by_year = {}
    columns = {}
    try:
        # The current file includes a Japanese footnote after the final session.
        for row in csv.reader(io.StringIO(raw.decode("utf-8-sig", "replace")), strict=True):
            if not row:
                continue
            if row[0] == "Date":
                columns = {int(h[:-1]): i for i, h in enumerate(row) if re.fullmatch(r"[0-9]+Y", h)}
                if not columns or len(columns) != len(row) - 1:
                    raise ValueError("Missing or duplicate JGB tenors")
                continue
            if not re.fullmatch(r"[0-9]{4}/[0-9]{1,2}/[0-9]{1,2}", row[0]):
                continue
            day = dt.date(*map(int, row[0].split("/"))).isoformat()
            if day < since:
                continue
            if not columns or len(row) != len(columns) + 1:
                raise ValueError("Unexpected JGB row width")
            points = {y: float(row[i]) for y, i in columns.items() if row[i].strip() not in ("", "-")}
            year = by_year.setdefault(day[:4], {})
            if any(C.num(v) is None for v in points.values()) or year.setdefault(day, points) != points:
                raise ValueError("Invalid or conflicting JGB yields")
        if not columns or (not since and not by_year):
            raise ValueError("Empty JGB file")
    except (csv.Error, ValueError) as exc:
        raise C.CompositeError("Unexpected Japan Ministry of Finance yield CSV.", kind="upstream") from exc
    return columns, by_year


def _mof_needs_archive(key, start, recent):
    from .yield_store import archive_start

    first = min((d for d, points in recent.items() if key.tenor in points), default=None)
    if first is None or any(start <= d < first for d in recent):
        return True
    if start >= first:
        return False
    day = archive_start(key, start)
    # The first JGB publication after January 1-3 may follow a weekend.
    while day.weekday() >= 5 or (day.month == 1 and day.day <= 3):
        day += dt.timedelta(days=1)
    return day.isoformat() < first


def _mof_daily(key, lo, hi):
    """MoF semiannual constant-maturity yields. A new point replaces only its own tenor."""
    from . import yield_store
    from .sovereign import Observation

    lo = max(lo, "1986-01-01" if key.tenor == 10 else "1974-01-01")
    if lo > hi:
        return
    now = yield_store.today()
    current = {}
    # At a month boundary the current file can still be the previous month's.
    previous = now.replace(day=1) - dt.timedelta(days=1)
    if hi[:7] >= previous.isoformat()[:7]:
        columns, current = C.cached(("mof", _MOF_CURRENT), 300, lambda: _mof_file(_MOF_CURRENT))
        if key.tenor not in columns:
            raise C.CompositeError("Missing current JGB tenor.", kind="upstream")
    for year in range(int(lo[:4]), int(hi[:4]) + 1):
        recent = current.get(str(year), {})
        start = max(lo, f"{year}-01-01")
        history = {}
        if _mof_needs_archive(key, start, recent):
            columns, archive = C.cached(("mof", _MOF_ARCHIVE), 3600, lambda: _mof_file(_MOF_ARCHIVE))
            if key.tenor not in columns:
                raise C.CompositeError("Missing historical JGB tenor.", kind="upstream")
            history = archive.get(str(year), {})
        for day in sorted(history.keys() | recent.keys()):
            if lo <= day <= hi:
                raw = recent.get(day, {}).get(key.tenor, history.get(day, {}).get(key.tenor))
                if (value := C.banded("yield_pct", raw)) is not None:
                    yield Observation(day, value)


def _src_mof():
    """Japan: Ministry of Finance JGB yields by maturity (1 to 40 years), daily."""
    def run():
        out = {}
        since = C._curve_since().isoformat()
        for file in (_MOF_ARCHIVE, _MOF_CURRENT):
            try:
                _, years = _mof_file(file, since)
            except C.CompositeError:
                if file == _MOF_ARCHIVE:
                    continue
                raise
            for rows in years.values():
                for day, points in rows.items():
                    if points:
                        out[day] = sorted(points.items())
        if not out:
            raise C.CompositeError("Japan's Ministry of Finance returned no JGB yields.")
        return C._curve_store("mof", out)
    return C._curve_fetch("mof", 6 * 3600, run)


BOC_SERIES = {"V80691342": 1 / 12, "V80691344": 0.25, "V80691345": 0.5, "V80691346": 1.0, "BD.CDN.2YR.DQ.YLD": 2.0, "BD.CDN.3YR.DQ.YLD": 3.0,
              "BD.CDN.5YR.DQ.YLD": 5.0, "BD.CDN.7YR.DQ.YLD": 7.0, "BD.CDN.10YR.DQ.YLD": 10.0, "BD.CDN.LONG.DQ.YLD": 30.0}


_VALET = "https://www.bankofcanada.ca/valet/observations/"


def _src_boc():
    """Canada: Bank of Canada Valet API, Government of Canada T-bills (1M-1Y) and benchmark bonds (2Y-long)."""
    def run():
        j = json.loads(C._download(_VALET + ",".join(BOC_SERIES) + f"/json?start_date={C._curve_since().isoformat()}", 60))
        out, bills = {}, {}
        for o in sorted(j.get("observations") or [], key=lambda o: o["d"]):
            pts = {y: v for s, y in BOC_SERIES.items() if (v := C._num_or_none((o.get(s) or {}).get("v"))) is not None}
            for y in [y for y in pts if y < 2]:
                bills[y] = (o["d"], pts[y])
            if any(y >= 2 for y in pts):               # a bond day; T-bills are published a day later, so take the latest within 5 days
                for y, (bd, v) in bills.items():
                    if y not in pts and (dt.date.fromisoformat(o["d"]) - dt.date.fromisoformat(bd)).days <= 5:
                        pts[y] = v
                out[o["d"]] = sorted(pts.items())
        if not out:
            raise C.CompositeError("Bank of Canada returned no bond yields.")
        return C._curve_store("boc", out)
    return C._curve_fetch("boc", 6 * 3600, run)


SWEA = "https://api.riksbank.se/swea/v1/Observations/"
RIKS_SERIES = {"SETB1MBENCHC": 1 / 12, "SETB3MBENCH": 0.25, "SETB6MBENCH": 0.5, "SETB12MBENCH": 1.0, "SEGVB2YC": 2.0, "SEGVB5YC": 5.0, "SEGVB7YC": 7.0, "SEGVB10YC": 10.0}


def _src_riks():
    """Sweden: Riksbank SWEA API, Treasury bills (1M-12M) and government bonds (2Y-10Y)."""
    def run():
        by_date = {}
        since = (dt.date.today() - dt.timedelta(days=364)).isoformat()  # ByGroup allows one year
        for group in (6, 7):
            for r in C.fetch(f"{SWEA}ByGroup/{group}/{since}", provider="riksbank", parse="json") or []:
                y = RIKS_SERIES.get(r.get("seriesId"))
                if y is not None and r.get("value") is not None:
                    by_date.setdefault(r["date"], []).append((y, float(r["value"])))
        out = {d: sorted(p) for d, p in by_date.items() if any(y >= 2 for y, _ in p)}
        if not out:
            raise C.CompositeError("Riksbank returned no yields.")
        return C._curve_store("riks", out)
    return C._curve_fetch("riks", 6 * 3600, run)


def _xlsx_rows(zf, sheet_name):
    """[(row number, {column letters: value})] of one sheet of an .xlsx (standard library only)."""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main", "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
    wb = ET.fromstring(zf.read("xl/workbook.xml"))
    rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
    target = {r.get("Id"): r.get("Target") for r in rels}
    names = (sheet_name,) if isinstance(sheet_name, str) else sheet_name
    sid = next((s.get("{%s}id" % ns["r"]) for s in wb.find("m:sheets", ns) if s.get("name") in names), None)
    if not sid:
        raise C.CompositeError(f"Sheet '{sheet_name}' not found.", kind="upstream")
    path = "xl/" + target[sid].lstrip("/").replace("xl/", "")
    strings = []
    if "xl/sharedStrings.xml" in zf.namelist():
        strings = ["".join(t.text or "" for t in si.iter("{%s}t" % ns["m"])) for si in ET.fromstring(zf.read("xl/sharedStrings.xml"))]
    out = []
    for row in ET.fromstring(zf.read(path)).find("m:sheetData", ns):
        cells = {}
        for c in row:
            v = c.find("m:v", ns)
            if v is None or v.text is None:
                continue
            col = re.match(r"[A-Z]+", c.get("r")).group(0)
            cells[col] = strings[int(v.text)] if c.get("t") == "s" else v.text
        out.append((int(row.get("r")), cells))
    return out


def _excel_date(value):
    """Whole-day serial in Excel's 1900 system. Serial 60 is the fictitious 1900-02-29."""
    serial = C.num(value)
    if serial is None or not serial.is_integer() or not 1 <= serial <= 2958465 or serial == 60:
        return None
    epoch = dt.date(1899, 12, 31) if serial < 60 else dt.date(1899, 12, 30)
    return (epoch + dt.timedelta(days=int(serial))).isoformat()


def _boe_sheet(zf, name, wanted):
    rows = C._xlsx_rows(zf, name)
    header, years = next(((n, cells) for n, cells in rows
                          if (cells.get("A") or "").strip().lower() == "years:"), (0, {}))
    cols = {}
    for col, v in years.items():
        y = C._num_or_none(v)
        if col != "A" and y is not None and any(abs(y - w) < 1e-3 for w in wanted):
            cols[col] = round(y * 4) / 4 if y >= 1 else round(y, 2)
    out = {}
    for n, cells in rows:
        if n <= header:
            continue
        iso = _excel_date(cells.get("A"))
        if iso is None:
            continue
        pts = [(y, v) for col, y in cols.items() if (v := C._num_or_none(cells.get(col))) is not None]
        if pts and out.setdefault(iso, pts) != pts:
            raise ValueError("Conflicting BoE spot rows")
    return out


def _src_boe():
    """United Kingdom: Bank of England nominal spot (zero-coupon) gilt curve, daily, from its current-month file;
    earlier dates come from the saved history and, for 5, 10 and 20 years, from the Bank's statistical database."""
    want_short, want_long = {0.25, 0.5}, {1, 2, 3, 5, 7, 10, 15, 20, 25, 30, 40}

    def run():
        out = {}
        try:      # partial history: 5, 10 and 20-year zero-coupon yields (Bank of England database)
            start = C._curve_since().strftime("%d/%b/%Y")
            text = C._download("https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp?csv.x=yes&Datefrom=" + start +
                             "&Dateto=now&SeriesCodes=IUDSNZC,IUDMNZC,IUDLNZC&CSVF=TN&UsingCodes=Y&VPD=Y&VFD=N", 60).decode("utf-8", "replace")
            for r in csv.reader(io.StringIO(text)):
                if len(r) == 4 and re.match(r"\d{2} \w{3} \d{4}$", r[0]):
                    iso = dt.datetime.strptime(r[0], "%d %b %Y").date().isoformat()
                    out[iso] = [(y, v) for y, s in zip((5.0, 10.0, 20.0), r[1:]) if (v := C._num_or_none(s)) is not None]
        except C.CompositeError as e:
            C.partial_from(e, "Bank of England database (days before this month)")
        z = zipfile.ZipFile(io.BytesIO(C._download("https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves/latest-yield-curve-data.zip", 60)))
        name = next(n for n in z.namelist() if "Nominal daily" in n)
        x = zipfile.ZipFile(io.BytesIO(z.read(name)))
        short, long_ = _boe_sheet(x, "3. spot, short end", want_short), _boe_sheet(x, "4. spot curve", want_long)
        for d in set(short) | set(long_):
            out[d] = sorted(dict(short.get(d, []) + long_.get(d, [])).items())
        if not out:
            raise C.CompositeError("Bank of England returned no curve data.")
        return C._curve_store("boe", out)
    return C._curve_fetch("boe", 6 * 3600, run)


def _src_tesouro():
    """Brazil: rates of the fixed-rate Treasury bonds sold to the public (Tesouro Direto prefixado LTN / NTN-F), daily.
    The file holds all history (about 15 MB), so it is fetched at most once a day."""
    def run():
        text = C._download("https://www.tesourotransparente.gov.br/ckan/dataset/df56aa42-484a-4a59-8184-7676580c81e3/resource/"
                         "796d2059-14e9-44e3-80c9-2d9e30b405c1/download/precotaxatesourodireto.csv", 120, ua=C.BROWSER_UA).decode("latin-1", "replace")
        # (open data under ODbL; the portal's firewall resets connections from non-browser user agents)
        since = C._curve_since()
        out = {}
        for r in csv.reader(io.StringIO(text), delimiter=";"):
            if len(r) < 5 or not r[0].startswith("Tesouro Prefixado"):
                continue
            try:
                venc = dt.datetime.strptime(r[1], "%d/%m/%Y").date()
                base = dt.datetime.strptime(r[2], "%d/%m/%Y").date()
            except ValueError:
                continue
            if base < since or venc <= base:
                continue
            rate = C._num_or_none(r[3]) or C._num_or_none(r[4])
            if rate:
                out.setdefault(base.isoformat(), {})[round((venc - base).days / 365.25, 2)] = rate
        out = {d: sorted(p.items()) for d, p in out.items()}
        if not out:
            raise C.CompositeError("Tesouro Direto returned no fixed-rate bond rates.")
        return C._curve_store("tesouro", out)
    return C._curve_fetch("tesouro", 20 * 3600, run)


def _src_oecd(country):
    """Monthly 3-month and 10-year rates for one country (OECD), as two-point 'curves' by month."""
    short, long_ = C._oecd_latest("short"), C._oecd_latest("long")
    by_key = {C._oecd_key(n): n for n in set(short) | set(long_)}
    name = by_key.get(C.OECD_ALIAS.get(country, country)) or by_key.get(country)
    out = {}
    for y, ser in ((0.25, short.get(name) or []), (10.0, long_.get(name) or [])):
        for d, v in ser:
            out.setdefault(d, []).append((y, v))
    # The newest month can have its 3-month rate weeks before its 10-year yield.
    whole = any(len(p) == 2 for p in out.values())
    return {d: sorted(p) for d, p in out.items() if not whole or p[-1][0] == 10.0}


HIST_SOURCES = {"buba": _src_buba, "mof": _src_mof, "boc": _src_boc, "riks": _src_riks, "boe": _src_boe, "tesouro": _src_tesouro}


def _src_treasury(dates=None):
    """US Treasury par curves of the years that can hold the nearest session to each date, or the latest ones."""
    from .treasury import treasury_curve

    today, week = C._today(), dt.timedelta(days=7)
    years = {(d + gap).year for d in dates for gap in (-week, week)} if dates else {(today - week).year, today.year}
    out = {}
    for year in sorted(y for y in years if y <= today.year):
        try:
            out.update(treasury_curve(year))
        except C.CompositeError:
            # A new year's file is empty until its first session, January 2 to 4.
            if not out or year != today.year or (today.month, today.day) > (1, 4):
                raise
    return out


def _feed_points(code, spans):
    """{date: [(years, pct)]}. A tenor missing on a session stays missing, never taken from another one."""
    from .chinabond_mas import _windows
    from .sovereign import TENORS as FEED_TENORS, YieldKey, load_yield

    country, convention = CURVE_FEEDS[code]

    def load(job):
        years, (lo, hi) = job
        try:
            if code == "chinabond":     # by month, because load_yield completes whole years first
                rows, failed = _windows(YieldKey(code, convention, country, years), lo, hi)
                if failed and not rows:
                    raise next(iter(failed.values()))
                C.note_partial(f"ChinaBond {month}" for month in failed)
                return [(r.date, v) for r in rows if (v := C.banded("yield_pct", r.yield_pct)) is not None]
            series = load_yield(f"YIELD:{country}{years}Y", lo, hi, source=code, convention=convention)
            return [(r.date, r.yield_pct) for r in series.rows]
        except C.CompositeError as exc:
            return exc

    jobs = [(years, span) for years in FEED_TENORS[code, convention, country] for span in spans]
    with C.cf.ThreadPoolExecutor(max_workers=4) as pool:
        parts = list(pool.map(load, jobs))
    out, failed = {}, []
    for (years, _), part in zip(jobs, parts):
        if isinstance(part, C.CompositeError):
            failed.append((years, part))
            continue
        for day, value in part:
            out.setdefault(day, {})[float(years)] = value
    if failed and not out:
        raise failed[0][1]
    for years, exc in failed:
        C.partial_from(exc, f"{CURVE_SHORT[code]} {years}Y")
    # Tenors are requested apart, so the newest session can briefly lack the main one.
    whole = any(10.0 in points for points in out.values())
    return {day: sorted(points.items()) for day, points in out.items() if 10.0 in points or not whole}


def _src_feed(code, dates=None):
    """Curves of a CURVE_FEEDS source around each date, or its latest ones. No market pauses for ten days."""
    today, near = C._today(), dt.timedelta(days=10)
    spans = [((d - near).isoformat(), (d + near).isoformat()) for d in dates or ()]
    # Slow publishers and a stale saved copy still show their last session. ChinaBond costs two requests per month.
    last = [((today - dt.timedelta(days=20 if code == "chinabond" else 60)).isoformat(), (today + dt.timedelta(days=1)).isoformat())]
    if code == "mas":        # the page shows about six sessions: keep the ones seen, as for the Bank of England
        return C._curve_fetch(code, 3600, lambda: C._curve_store(code, _feed_points(code, last)))
    if code == "chinabond" and not dates:
        return C._curve_fetch(code, 3600, lambda: _feed_points(code, last))
    return _feed_points(code, spans or last)


def _backend_curve(source, dates):
    d = ",".join(x.isoformat() for x in dates) if dates else None
    rows = C.api(C.V5, "fixedincome/government/yield_curve", provider="federal_reserve" if source == "fed" else "ecb", date=d)
    out = {}
    for r in rows or []:
        if r.get("rate") is not None and r.get("maturity_years") is not None:
            out.setdefault(str(r.get("date"))[:10], []).append((float(r["maturity_years"]), round(float(r["rate"]) * 100, 4)))
    return {k: sorted(v) for k, v in out.items()}
