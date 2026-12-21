"""Daily Banque de France constant maturities and Banco de España government yields."""

from __future__ import annotations

import csv
import datetime as dt
import io

import composite as C

from .sovereign import Observation, session_date

_TEC = "https://webstat.banque-france.fr/export/csv-columns/fr/selection/5385693"
_BDE = "https://www.bde.es/webbe/es/estadisticas/compartido/datos/csv/si_1_2.csv"
# 1Y is a 12-month Treasury bill. 905797 is volatility, not a yield.
_BDE_CODES = {1: "905793", 3: "905794", 5: "905795", 10: "905796", 15: "905798", 30: "905799"}
_MONTHS = "ENE FEB MAR ABR MAY JUN JUL AGO SEP OCT NOV DIC".split()


def _spanish_date(label):
    day, month, year = label.split()
    return dt.date(int(year), _MONTHS.index(month) + 1, int(day)).isoformat()


def daily(key, lo, hi):
    """Share the export between tenors. Band only when the store requests each year."""
    french = key.source == "tec"
    url = _TEC if french else _BDE
    code = f"FM.D.FR.EUR.FR2.BB.FRMOYTEC{key.tenor}.HSTA" if french else _BDE_CODES[key.tenor]
    raw = C.cached(("sovereign-csv", url), 60, lambda: C._download(url, 60))
    try:
        text = raw.decode("utf-8-sig" if french else "latin-1")
        rows = csv.reader(io.StringIO(text), delimiter=";" if french else ",", strict=True)
        header = "Code série :" if french else "NÚMERO SECUENCIAL"
        codes = next((row for row in rows if row and row[0].strip() == header), [])
        if codes.count(code) != 1:
            raise ValueError("Missing or ambiguous series code")
        column = codes.index(code)
        seen_date = False
        for row in rows:
            if not row:
                continue
            label = row[0].strip()
            if not french and label in ("FUENTE", "NOTAS"):
                continue
            if not seen_date and not label[:1].isdigit():
                continue
            day = session_date(label).isoformat() if french else _spanish_date(label)
            seen_date = True
            if not lo <= day <= hi:
                continue
            if len(row) != len(codes):
                raise ValueError("Unexpected number of yield columns")
            cell = row[column].strip()
            if not cell or cell == ("-" if french else "_"):
                continue
            value = C.num(cell.replace(",", ".") if french else cell)
            if value is None:
                raise ValueError("Invalid daily yield")
            yield Observation(day, value)
        if not seen_date:
            raise ValueError("Missing daily observations")
    except (ValueError, csv.Error) as exc:
        source = "Banque de France TEC" if french else "Banco de España"
        raise C.CompositeError(f"Unexpected {source} yield export.", kind="upstream") from exc
