"""Daily Reserve Bank of Australia and Norges Bank government yields."""

from __future__ import annotations

import csv
import datetime as dt
import io

import composite as C

from .sovereign import Observation, session_date
from .tec_bde import column, parse_columns

_RBA = "https://www.rba.gov.au/statistics/tables/csv/f2-data.csv"
_RBA_CODES = {tenor: f"FCMYGBAG{tenor}D" for tenor in (2, 3, 5, 10)}
_NORGES = "https://data.norges-bank.no/api/data/"


def _parse_rba(raw):
    # Public holidays are a bare date.
    return parse_columns(csv.reader(io.StringIO(raw.decode("utf-8-sig")), strict=True), "Series ID", _RBA_CODES.values(),
                         lambda label: dt.datetime.strptime(label, "%d-%b-%Y").date().isoformat(), ragged=True)


def rba_daily(key, lo, hi):
    """F2 is updated some days after the session. The last published date is never carried forward."""
    return column("rba", "Reserve Bank of Australia", _RBA, _parse_rba, _RBA_CODES[key.tenor], lo, hi)


def _parse_norges(raw, tenor, generic):
    series = {"FREQ": "B", "TENOR": f"{tenor}Y"} | ({"INSTRUMENT_TYPE": "GBON"} if generic else {})
    rows = []
    for row in csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), delimiter=";", strict=True):
        if any(row[name] != value for name, value in series.items()):
            raise ValueError("Unexpected Norges Bank series")
        if row["OBS_VALUE"] == "":
            continue
        value = C.num(row["OBS_VALUE"])
        if value is None:
            raise ValueError("Invalid Norges Bank yield")
        rows.append(Observation(session_date(row["TIME_PERIOD"]).isoformat(), value))
    return {tenor: rows}


def norges_daily(key, lo, hi):
    """Generic rates are traded benchmarks. The zero-coupon dataset is a fitted curve with its own start."""
    generic = key.convention == "generic"
    path = f"GOVT_GENERIC_RATES/B.{key.tenor}Y.GBON" if generic else f"GOVT_ZEROCOUPON/B.{key.tenor}Y"
    return column(path, "Norges Bank", f"{_NORGES}{path}?format=csv&locale=en",
                  lambda raw: _parse_norges(raw, key.tenor, generic), key.tenor, lo, hi)
