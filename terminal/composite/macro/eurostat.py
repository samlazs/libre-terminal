"""Growth, unemployment and harmonised inflation of the euro area and six countries, from Eurostat's keyless statistics API.

Used by the Country Monitor ahead of the OECD. One small JSON file per indicator, each with its own published rate: nothing is
calculated here. The euro area is EA21 (21 countries, from 2026), whose history Eurostat gives for all three."""

from __future__ import annotations

import datetime as dt
import re
import urllib.parse

import composite as C

URL = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"
TTL = 6 * 3600
SHORT_TTL = 600                     # a file without one of its usual countries is asked again after 10 minutes
GEO = {"euro_area": "EA21", "germany": "DE", "france": "FR", "italy": "IT", "spain": "ES", "sweden": "SE", "switzerland": "CH"}

# indicator -> dataset, what it is, the one category asked in each of its dimensions, and the form of its periods
DATASETS = {
    "gdp": ("namq_10_gdp", "real GDP", {"freq": "Q", "unit": "CLV_PCH_SM", "s_adj": "SCA", "na_item": "B1GQ"}, r"\d{4}-Q[1-4]"),
    "unemp": ("une_rt_m", "unemployment", {"freq": "M", "unit": "PC_ACT", "s_adj": "SA", "age": "TOTAL", "sex": "T"}, r"\d{4}-(0[1-9]|1[0-2])"),
    "hicp": ("prc_hicp_minr", "harmonised consumer prices", {"freq": "M", "unit": "RCH_A", "coicop18": "TOTAL"}, r"\d{4}-(0[1-9]|1[0-2])"),
}
DETAIL = {"gdp": "real GDP against the same quarter a year earlier, seasonally and calendar adjusted (namq_10_gdp)",
          "unemp": "unemployment rate, seasonally adjusted (une_rt_m)",
          "hicp": "harmonised index of consumer prices, annual rate of change (prc_hicp_minr)"}
SOURCES = {k: C.src("Eurostat", DETAIL[k], f"https://ec.europa.eu/eurostat/databrowser/view/{code}/default/table") for k, (code, *_) in DATASETS.items()}
FLAGS = {"p": "provisional", "e": "estimated", "b": "break in series", "u": "low reliability", "d": "definition differs", "s": "Eurostat estimate"}


def _url(kind, since):
    code, _, fixed, _ = DATASETS[kind]
    return URL + code + "?" + urllib.parse.urlencode([("format", "JSON"), ("lang", "EN"), *fixed.items(), *(("geo", g) for g in GEO.values()),
                                                      ("sinceTimePeriod", since)])


def _read(kind, body):
    """{"updated": date, "rows": {country: [period, percent, flag]}}: each country's latest figure in a JSON-stat file. Values
    are numbered row by row over the dimensions; each one but country and period must hold exactly the category asked."""
    code, what, fixed, form = DATASETS[kind]
    bad = C.CompositeError(f"The Eurostat {what} file could not be read.", kind="upstream")
    try:
        ids, size = list(body["id"]), [int(n) for n in body["size"]]
        index = {d: body["dimension"][d]["category"]["index"] for d in ids}
        if ids[-2:] != ["geo", "time"] or set(ids[:-2]) != set(fixed) or any(index[d] != {want: 0} for d, want in fixed.items()):
            raise bad
        geos, times = index["geo"], index["time"]
        for n, places in ((size[-2], geos), (size[-1], times)):
            if sorted(places.values()) != list(range(n)):
                raise bad
        values, flags = body["value"], body.get("status") or {}
        if not all(re.fullmatch(form, t) for t in times) or not all(0 <= int(k) < size[-2] * size[-1] for k in values):
            raise bad
        rows = {}
        for country, geo in GEO.items():
            for period in sorted(times, reverse=True) if geo in geos else ():
                at = str(geos[geo] * size[-1] + times[period])
                value = C.num(values.get(at))
                if value is not None:
                    rows[country] = [period.replace("-Q", " Q"), value, str(flags.get(at) or "")]
                    break
        updated = dt.date.fromisoformat(str(body["updated"])[:10]).isoformat()
    except (KeyError, TypeError, ValueError, AttributeError, IndexError):
        raise bad from None
    if not rows:
        raise C.CompositeError(f"The Eurostat {what} file has no figures.", kind="upstream")
    return {"updated": updated, "rows": rows}


def latest(kind):
    """The latest figure of each country: {"updated": date, "rows": {country: [period, percent, flag]}}."""
    since = str(C._today().year - 1) + ("-Q1" if kind == "gdp" else "-01")

    def run():
        try:
            out = _read(kind, C.fetch(_url(kind, since), parse="json"))
        except C.CompositeError as e:
            if getattr(e, "http_status", None) in (400, 404):      # the request is fixed: "no data" is the service's failure
                raise C.CompositeError(f"Eurostat has no {DATASETS[kind][1]} data right now.", kind="upstream") from None
            raise
        lost = [k for k in GEO if k not in out["rows"]]
        if lost:
            C.note_partial([f"Eurostat {DATASETS[kind][1]} for {', '.join(C.MONITOR_LABELS.get(k, C.COUNTRIES[k][0]) for k in lost)}"])
        return out
    return C.cached_disk(f"eurostat_{kind}", TTL, run, partial_ttl=SHORT_TTL)


def series(kind, country, flag=""):
    """The figure's series, for the row that shows it: dataset, area, adjustment and Eurostat's flag."""
    how = {"gdp": "chain-linked volumes, seasonally and calendar adjusted", "unemp": "monthly, seasonally adjusted, all persons 15-74",
           "hicp": "all items, annual rate of change"}[kind]
    said = [FLAGS[f] for f in flag if f in FLAGS]
    return f"Eurostat {DATASETS[kind][0]}: {GEO[country]}, {how}" + (f" ({', '.join(said)})" if said else "")
