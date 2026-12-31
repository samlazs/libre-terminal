"""Shareholder votes on executive pay and director nominees from SEC meeting results."""

from __future__ import annotations

import datetime as dt
import re

import composite as C

BASE = "https://execscout.org/api/v1/sp500/"
FEEDS = {"say-on-pay": "Advisory pay vote", "director-votes": "Director elections"}
SEC = re.compile(r"https://www\.sec\.gov/Archives/edgar/data/[0-9]+/[0-9]{18}/[A-Za-z0-9_.-]+\.html?")


def static_sources(name=None, params=None):
    return [C.src("ExecScout", "S&P 500 shareholder votes, CC BY 4.0", "https://execscout.org/data"),
            C.src("SEC EDGAR", "Meeting results in Form 8-K, Item 5.07", "https://www.sec.gov/edgar/search/")]


def _count(row, key):
    n = row.get(key)
    if n is not None and (type(n) is not int or n < 0):
        raise ValueError(key)
    return n


def _vote(row, pay):
    yes, no, abstain = (_count(row, k) for k in ("for", "against", "abstain"))
    withheld = None if pay else _count(row, "withheld")
    if yes is None or (no is None and withheld is None):
        raise ValueError("missing counts")
    # Some elections report both votes against and votes withheld. Neither belongs in abstentions.
    total = yes + (no or 0) + (withheld or 0)
    support = row["support"]
    if (not total or type(support) not in (int, float) or not 0 <= support <= 100
            or abs(100 * yes / total - support) > 0.00005001):  # four published decimals
        raise ValueError("vote totals")
    label = "Say on pay" if pay else row["director"]
    if not isinstance(label, str) or not label.strip() or not SEC.fullmatch(row["filing"]):
        raise ValueError("missing nominee or SEC filing")
    return {"vote": label, "support": support, "votes_for": yes, "against": no, "withheld": withheld, "abstain": abstain,
            "meeting": dt.date.fromisoformat(row["meeting"]).isoformat(), "document_url": row["filing"]}


def _snapshot(feed):
    try:
        doc = C.fetch(BASE + feed + ".json", parse="json", max_bytes=6 * 1024 * 1024)
    except C.CompositeError as e:
        # A 404 here means the whole file is missing. The request carries no ticker.
        if e.kind in ("not_covered", "input"):
            raise C.CompositeError(f"{FEEDS[feed]} file unavailable.", kind="upstream") from e
        raise
    if (not isinstance(doc, dict) or doc.get("schemaVersion") != 1 or doc.get("dataset") != "sp500-" + feed
            or not isinstance(doc.get("records"), list) or not doc["records"]):
        raise C.CompositeError(f"{FEEDS[feed]} data missing or in an unexpected format.", kind="upstream")
    by_symbol = {}
    try:
        if doc["counts"][feed] != len(doc["records"]):
            raise ValueError("incomplete snapshot")
        for row in doc["records"]:
            by_symbol.setdefault(row["ticker"], []).append(_vote(row, feed == "say-on-pay"))
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError) as e:
        raise C.CompositeError(f"Could not verify the {FEEDS[feed].lower()} data.", kind="upstream") from e
    return by_symbol


def shareholder_votes(symbol="AAPL", **_):
    """Pay first, then nominees with the least support first. Each row has its own meeting and filing."""
    symbols = C._syms(symbol, 2)
    if len(symbols) != 1:
        raise C.CompositeError("Enter one U.S. ticker.", kind="input")
    sym = symbols[0]
    C.us_only(sym, "The shareholder vote snapshot")
    sym = sym.replace(".", "-")  # BRK.B and BF.B
    rows, notes, failures = [], [], []
    for feed, label in FEEDS.items():
        try:
            # Cache the two public files separately, shared across all tickers. No query goes to the provider.
            records = C.cache(("shareholder_votes", feed), 3600, lambda feed=feed: _snapshot(feed))
        except C.CompositeError as e:
            failures.append((label, e))
            continue
        matches = records.get(sym, [])
        if not matches:
            notes.append(f"{label} missing from the snapshot for {sym}.")
        rows.extend(sorted(matches, key=lambda r: r["support"]))
    if not rows:
        if failures:
            raise failures[0][1]
        raise C.CompositeError(f"No shareholder votes for {sym} in the S&P 500 snapshot.", kind="not_covered")
    for label, error in failures:
        C.partial_from(error, label)
    return {"results": rows, "sources": static_sources(), "as_of": C.newest_date([r["meeting"] for r in rows]), "notes": notes}
