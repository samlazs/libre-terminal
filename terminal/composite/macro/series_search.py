"""FRED series that match an ID or words, for the dashboard boxes that take a series ID (never a security)."""

from __future__ import annotations

import re

import composite as C

from .sets import MACRO_SETS

FRED_URL = "https://fred.stlouisfed.org/"
_ID = re.compile(r"[A-Z0-9_]{1,40}")


def _known():
    """{series id: name} of the FRED series the terminal's own charts use: found without a key and without a request."""
    out = {}
    for title, _, _, items in MACRO_SETS.values():
        for label, sid, *_ in items:
            if _ID.fullmatch(sid):
                out.setdefault(sid, f"{label} · {title}")
    return out


def _fred(words):
    def run():
        rows = C.api(C.V5, "economy/fred_search", _timeout=12, provider="fred", query=";".join(words), order_by="search_rank", limit=12) or []
        return [{"symbol": str(r["series_id"]).upper(), "name": str(r.get("title") or ""), "type_label": str(r.get("frequency") or r.get("frequency_short") or "Series"),
                 "exchange": str(r.get("units_short") or r.get("units") or "")} for r in rows if r.get("series_id")]
    return C.cached(("series_search", *words), 3600, run)


def series_search(query="", **_):
    """An exact ID first, then IDs that start with the query, then the order FRED gives."""
    words = [w.lower() for w in re.findall(r"[A-Za-z0-9_]+", str(query or "")[:80])]
    if not words:
        return {"results": [], "sources": [C.src("FRED", "series search", FRED_URL)]}
    notes = []
    try:
        rows = list(_fred(words))
    except C.CompositeError as e:
        rows = []
        C.partial_from(e, "FRED's own search")
        notes.append("FRED's own search did not answer (it needs a FRED key): only the series this terminal charts are listed.")
    have = {r["symbol"] for r in rows}
    rows += [{"symbol": s, "name": n, "type_label": "Series", "exchange": ""} for s, n in _known().items()
             if s not in have and (len(words) == 1 and s.lower().startswith(words[0]) or all(w in n.lower() for w in words))]
    ident = "".join(words).upper() if len(words) == 1 else ""
    rows.sort(key=lambda r: 2 if not ident else 0 if r["symbol"] == ident else 1 if r["symbol"].startswith(ident) else 2)
    return {"results": rows[:12], "sources": [C.src("FRED", "series search", FRED_URL)], **({"notes": notes} if notes else {})}
