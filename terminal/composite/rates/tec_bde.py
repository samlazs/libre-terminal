"""Daily Banque de France constant maturities and Banco de España government yields."""

from __future__ import annotations

import csv
import datetime as dt
import io

import composite as C

from . import yield_store
from .sovereign import Observation, session_date

_TEC = "https://webstat.banque-france.fr/export/csv-columns/fr/selection/5385693"
_BDE = "https://www.bde.es/webbe/es/estadisticas/compartido/datos/csv/si_1_2.csv"
# 1Y is a 12-month Treasury bill. 905797 is volatility, not a yield.
_BDE_CODES = {1: "905793", 3: "905794", 5: "905795", 10: "905796", 15: "905798", 30: "905799"}
_MONTHS = "ENE FEB MAR ABR MAY JUN JUL AGO SEP OCT NOV DIC".split()
_TEC_CODES = {t: f"FM.D.FR.EUR.FR2.BB.FRMOYTEC{t}.HSTA" for t in (1, 2, 3, 5, 7, 10, 15, 20, 25, 30)}


def _spanish_date(label):
    day, month, year = label.split()
    return dt.date(int(year), _MONTHS.index(month) + 1, int(day)).isoformat()


def parse_columns(rows, header, codes, day_of, missing="", footer=(), number=C.num, ragged=False):
    """Daily columns by publisher code. None marks one that is absent, repeated or unreadable. A broken file raises.

    ragged accepts rows without their empty trailing cells."""
    names = next(([cell.strip() for cell in row] for row in rows if row and row[0].strip() == header), [])
    table = {code: [] if names.count(code) == 1 else None for code in codes}
    if all(column is None for column in table.values()):
        raise ValueError("Missing known series codes")
    dated = False
    for row in rows:
        label = row[0].strip() if row else ""
        if not label or label in footer or not dated and not label[:1].isdigit():
            continue
        day = day_of(label)
        dated = True
        if ragged:
            row = row + [""] * (len(names) - len(row))
        if len(row) != len(names):
            raise ValueError("Unexpected number of yield columns")
        for code, column in table.items():
            if column is None:
                continue
            cell = row[names.index(code)].strip()
            if not cell or cell == missing:
                continue
            value = number(cell)
            if value is None:
                table[code] = None
            else:
                column.append(Observation(day, value))
    if not dated:
        raise ValueError("Missing daily observations")
    return table


def _covers(rows, lo, hi):
    """A cut file would otherwise seal an incomplete year. lo is never before the launch, and only the last month
    may still lack sessions, because publishers lag by days. YieldStore seals the previous year after January 21."""
    if not rows or len({row.date for row in rows}) != len(set(rows)):
        return False
    dates = [row.date for row in rows]
    now = yield_store.today()
    settled = now - dt.timedelta(days=31)
    if (now.month, now.day) > (1, 21):
        settled = max(settled, dt.date(now.year - 1, 12, 31))
    return min(dates) <= lo and max(dates) >= min(hi, settled.isoformat())


def column(name, source, url, parse, code, lo, hi):
    """Share one parsed export between tenors. An unusable column fails alone and is asked again after NEG_TTL."""
    def run():
        raw = C._download(url, 60)
        try:
            return parse(raw)
        except (KeyError, ValueError, csv.Error) as exc:
            raise C.CompositeError(f"Unexpected {source} yield export.", kind="upstream") from exc

    for ttl in (60, C.NEG_TTL):
        rows = C.cached(("sovereign-csv", name), ttl, run)[code]
        if _covers(rows, lo, hi):
            return (row for row in rows if lo <= row.date <= hi)
    raise C.CompositeError(f"The {source} export does not cover this tenor and period.", kind="upstream")


def _parse_tec(raw):
    return parse_columns(csv.reader(io.StringIO(raw.decode("utf-8-sig")), delimiter=";", strict=True), "Code série :",
                         _TEC_CODES.values(), lambda label: session_date(label).isoformat(), "-",
                         number=lambda cell: C.num(cell.replace(",", ".")))


def _parse_bde(raw):
    return parse_columns(csv.reader(io.StringIO(raw.decode("latin-1")), strict=True), "NÚMERO SECUENCIAL",
                         _BDE_CODES.values(), _spanish_date, "_", ("FUENTE", "NOTAS"))


def daily(key, lo, hi):
    if key.source == "tec":
        return column("tec", "Banque de France TEC", _TEC, _parse_tec, _TEC_CODES[key.tenor], lo, hi)
    return column("bde", "Banco de España", _BDE, _parse_bde, _BDE_CODES[key.tenor], lo, hi)
