"""Merger, tender-offer and proxy-contest filings of all companies, from SEC EDGAR full-text search (efts.sec.gov, no key).

/x/deals_activism  The filings of the last days, newest first: third-party tender offers (SC TO-T), merger proxies, preliminary and final (PREM14A,
                   DEFM14A), the target's answer to a tender offer (SC 14D9), proxy material of someone other than the company (DFAN14A, mostly
                   activist holders), and on request merger communications (425, more than all the others together). Amendments (/A) are listed as
                   filed. Names, forms, dates and links only: no price is read and nothing is said about whether a deal closes.

The search names the company a filing is about first and the party that filed it second (checked 2026-12-22 against the header of 84 filings with
two parties); a filing with one party is the company's own.
"""

from __future__ import annotations

import datetime as dt

import composite as C
from composite.equity import offerings as O
from composite.equity import sec_events as SE

TYPES = {"SC TO-T": "Tender offer", "PREM14A": "Merger proxy, preliminary", "DEFM14A": "Merger proxy, final", "SC 14D9": "Target's response",
         "DFAN14A": "Outside proxy material", "425": "Merger communication"}
KINDS = {"all": "All but 425", "tender": "Tender offers", "merger": "Merger proxies", "target": "Target responses", "activist": "Activist proxies",
         "425": "Merger communications (425)"}
FORMS = {"tender": ("SC TO-T",), "merger": ("PREM14A", "DEFM14A"), "target": ("SC 14D9",), "activist": ("DFAN14A",), "425": ("425",)}
CORE = tuple(f for k, forms in FORMS.items() if k != "425" for f in forms)
BY_OTHERS = ("SC TO-T", "DFAN14A")          # never the company's own filing
DAY_OPTIONS = ("7", "30", "90")
VIEW_TTL = 15 * 60


def _src(forms):
    return C.src("SEC EDGAR", f"Forms {', '.join(forms)} (full-text search index)", O.SEARCH_URL + "forms=" + "%2C".join(f.replace(" ", "%20") for f in forms))


def row(hit):
    """One filing: the company it is about, who filed it, form and link."""
    x = hit["_source"]
    form = str(x["form"])
    base = form.removesuffix("/A")
    who = O.parties(x)
    others = " / ".join(p[0] for p in who[1:])
    return {"filing_date": SE._iso(x["file_date"]), "ticker": O.ticker_of(who[:1]), "company": who[0][0] if who else None, "type": TYPES.get(base, base),
            "filed_by": others or (None if base in BY_OTHERS or not who else "The company"), "form": form, "accession": x["adsh"], "document_url": O.document_url(hit)}


def _listed(forms, start, today):
    """(rows newest first, filings in the index)."""
    hits, total = O.search(forms, start, today, "filings")
    return sorted((row(h) for h in hits.values()), key=lambda r: (r["filing_date"], r["accession"]), reverse=True), total


def deals_activism(kind="all", days="30", **_):
    """Tender offers, merger proxies, target responses and outside proxy material filed in the last days; Form 425 only when picked."""
    k = O.choice(kind, tuple(KINDS), "a type")
    n = int(O.choice(days, DAY_OPTIONS, "days"))
    today = O._today()
    start = today - dt.timedelta(days=n)
    forms = FORMS.get(k, CORE)
    rows, total = C.cache(("deals_activism", k == "425", n, today.isoformat()), VIEW_TTL, lambda: _listed(FORMS["425"] if k == "425" else CORE, start, today))
    notes = []
    shown = [r for r in rows if r["form"].removesuffix("/A") in forms]
    if shown:
        count = []
        for f in forms:
            of = [r["form"] for r in shown if r["form"].removesuffix("/A") == f]
            changed = sum(x.endswith("/A") for x in of)
            count.append(f"{f} {len(of):,}" + (f" (/A: {changed:,})" if changed else ""))
        notes.append("Filings by form: " + ", ".join(count) + ".")
    if total > O.MAX_PAGES * O.PAGE:
        notes.append(f"The newest {len(rows):,} of {total:,} filings are read.")
    elif total > len(rows):
        notes.append(f"EDGAR's search counts {total - len(rows):,} more than it lists: its servers' counts differ by a few, but a filing can be missing.")
    if k == "all":
        try:
            others = C.cache(("deals_425_count", n, today.isoformat()), VIEW_TTL, lambda: O.search(FORMS["425"], start, today, "425 filings", pages=1)[1])
            if others:
                notes.append(f"{others:,} merger communications (Form 425) are left out: pick them under Type.")
        except C.CompositeError as e:
            C.partial_from(e, "the count of Form 425 filings")
    alone = sum(r["filed_by"] is None for r in shown)
    if alone:
        notes.append(f"{alone} filing(s) name one party only: open them to see who filed.")
    out = {"results": shown, "sources": [_src(forms)], "window": {"from": start.isoformat(), "to": today.isoformat()},
           "convention": f"Filings since {start}, one row each; a deal can have many. A filing is not a completed deal, and a proxy filed by others can come from an "
                         "activist holder or a bidder. Terms are in the documents and are not read here. EDGAR's search can miss filings of the last hours."}
    if notes:
        out["notes"] = notes
    if shown:
        return dict(out, as_of=C.newest_date([r["filing_date"] for r in shown]))
    return dict(out, as_of_na=f"No such filing since {start}.")


def static_sources(name=None, params=None):
    return [_src(CORE)]
