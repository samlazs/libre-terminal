"""The report each column of an SEC statement was first published in: the 10-K, 10-Q, 20-F or 40-F whose own period ends on the
column's last day, the earliest one filed (a later report repeats the year as a comparative, sometimes restated, and an
amendment is not the original). A last-twelve-months column blends several reports and has none.

The list of a company's filings (submissions) names the period of each report. Its recent part holds a thousand filings or a
year of them, so for a bank that files thousands of notes the older reports come from the history of one balance (total assets):
there, the period of a report is the latest date it gives a balance for."""

from __future__ import annotations

import datetime as dt

import composite as C
from . import sec_events
from .segments import PREDECESSOR

ANNUAL = ("10-K", "10-KT", "20-F", "40-F")
FORMS = ANNUAL + ("10-Q", "10-QT")
NEAR = 7                                # days between the period on the filing's cover and the one tagged in its figures (52-53 week years)
CONCEPT = "https://data.sec.gov/api/xbrl/companyconcept/CIK{cik}/{tax}/Assets.json"


def _day(s):
    try:
        return dt.date.fromisoformat(str(s or "")[:10])
    except ValueError:
        return None


def _recent(cik):
    """([(period end, filed, accession, form, cik)], whether older filings are listed elsewhere)."""
    sub = C.cached_disk(f"sec_submissions_{cik}", 6 * 3600, lambda: sec_events._get(sec_events.SUBMISSIONS.format(cik=cik), parse="json")) or {}
    r = (sub.get("filings") or {}).get("recent") or {}
    rows = zip(*(r.get(k) or [] for k in ("reportDate", "filingDate", "accessionNumber", "form")))
    return [(end, filed, acc, form, cik) for end, filed, acc, form in rows if form in FORMS and _day(end) and acc], bool((sub.get("filings") or {}).get("files"))


def _assets(cik):
    """[[balance date, filed, accession, form, currency]]: total assets in every report since 2009."""
    def run():
        out = []
        for tax in ("us-gaap", "ifrs-full"):
            try:
                got = sec_events._get(CONCEPT.format(cik=cik, tax=tax), parse="json") or {}
            except C.CompositeError as e:
                if getattr(e, "http_status", None) != 404:
                    raise
                continue
            out += [[x["end"], str(x.get("filed") or ""), x["accn"], x["form"], unit] for unit, rows in (got.get("units") or {}).items() for x in rows
                    if x.get("accn") and _day(x.get("end"))]
        return out                      # a company can move from one set of standards to the other
    return C.cached_disk(f"sec_assets_all_{cik}", 7 * 86400, run)


def _older(cik):
    """The rows of _recent from the history of total assets."""
    last = {}
    for end, filed, acc, form, _unit in _assets(cik):
        if form in FORMS:
            row = (end, filed, acc, form, cik)
            last[acc] = max(last.get(acc, row), row)
    return sorted(last.values())


def currencies(sym):
    """{balance date: the currencies the company filed its total assets of that day in}. Two where it adds a convenience translation."""
    cik, out = sec_events.cik_for(sym), {}
    for end, _filed, _acc, _form, unit in _assets(cik) if cik else ():
        out.setdefault(end, set()).add(unit)
    return out


def match(rows, end, annual):
    """The report for the period to `end`: the same day before a day near it, then the earliest filed."""
    day = _day(end)
    found = [(abs((_day(r[0]) - day).days), r[1], r[2], r) for r in rows if r[3] in (ANNUAL if annual else FORMS)]
    found = [f for f in found if f[0] <= NEAR]
    return min(found)[3] if found else None


def attach(out, sym):
    """The answer with filing_url, filing_form and filing_date on each column that is one report; a company's filings that do not
    answer leave the links out, said."""
    if out.get("source_provider") != "sec":
        return out
    wanted = [r for r in out["results"] if r.get("fiscal_period") != "LTM"]

    def find(rows):
        return {r["period_ending"]: match(rows, r["period_ending"], r.get("fiscal_period") == "FY") for r in wanted}
    try:
        cik = sec_events.cik_for(sym)
        if not cik:
            return out
        ciks = [c for c in (cik, PREDECESSOR.get(cik)) if c]
        got = [_recent(c) for c in ciks]
        rows = [r for part, _ in got for r in part]
        hit = find(rows)
        if not all(hit.values()) and any(more for _, more in got):
            try:
                hit = find(rows + [r for c, (_, more) in zip(ciks, got) if more for r in _older(c)])
            except C.CompositeError as e:               # the links found stay
                C.partial_from(e, "the links to the older original filings (SEC EDGAR)")
    except C.CompositeError as e:
        C.partial_from(e, "the links to the original filings (SEC EDGAR)")
        return out
    new = []
    for r in out["results"]:
        f = hit.get(r["period_ending"]) if r.get("fiscal_period") != "LTM" else None
        new.append(dict(r, filing_url=sec_events.filing_url(f[4], f[2]), filing_form=f[3], filing_date=f[1]) if f else r)
    return dict(out, results=new)
