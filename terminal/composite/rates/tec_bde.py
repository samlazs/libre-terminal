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


_TEC_TENORS = (1, 2, 3, 5, 7, 10, 15, 20, 25, 30)
_TEC_CODES = {t: f"FM.D.FR.EUR.FR2.BB.FRMOYTEC{t}.HSTA" for t in _TEC_TENORS}


def _spanish_date(label):
    day, month, year = label.split()
    return dt.date(int(year), _MONTHS.index(month) + 1, int(day)).isoformat()


def _parse_export(raw, french):
    text = raw.decode("utf-8-sig" if french else "latin-1")
    rows = csv.reader(io.StringIO(text), delimiter=";" if french else ",", strict=True)
    header = "Code série :" if french else "NÚMERO SECUENCIAL"
    codes = next((row for row in rows if row and row[0].strip() == header), [])
    if not codes:
        raise ValueError("Missing series header")
    known = set(_TEC_CODES.values() if french else _BDE_CODES.values())
    columns = {}
    for idx, cell in enumerate(codes):
        c = cell.strip()
        if c in known:
            if c in columns:
                raise ValueError("Ambiguous series code")
            columns[c] = idx
    if not columns:
        raise ValueError("Missing known series codes")
    out = {c: [] for c in columns}
    seen_date = False
    missing_tok = "-" if french else "_"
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
        if len(row) != len(codes):
            raise ValueError("Unexpected number of yield columns")
        for c, idx in columns.items():
            cell = row[idx].strip()
            if not cell or cell == missing_tok:
                continue
            value = C.num(cell.replace(",", ".") if french else cell)
            if value is None:
                raise ValueError("Invalid daily yield")
            out[c].append(Observation(day, value))
    if not seen_date:
        raise ValueError("Missing daily observations")
    return {c: tuple(obs) for c, obs in out.items()}


def _load_export(french):
    url = _TEC if french else _BDE
    source = "Banque de France TEC" if french else "Banco de España"

    def run():
        raw = C._download(url, 60)
        try:
            return _parse_export(raw, french)
        except (ValueError, csv.Error) as exc:
            raise C.CompositeError(f"Unexpected {source} yield export.", kind="upstream") from exc

    return C.cached(("sovereign-csv", "tec" if french else "bde"), 60, run)


def daily(key, lo, hi):
    """Share the parsed export between tenors. Band only when the store requests each year."""
    french = key.source == "tec"
    code = _TEC_CODES[key.tenor] if french else _BDE_CODES[key.tenor]
    table = _load_export(french)
    series = table.get(code)
    if series is None:
        source = "Banque de France TEC" if french else "Banco de España"
        raise C.CompositeError(f"Unexpected {source} yield export.", kind="upstream")
    for obs in series:
        if lo <= obs.date <= hi:
            yield obs
