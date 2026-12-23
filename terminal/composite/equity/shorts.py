"""Settlement histories for U.S. listings. Both series are balances, never daily short-sale flows."""

import base64
import datetime as dt
import io
import json
import re
import zipfile
import zlib
from decimal import Decimal
from urllib.parse import urljoin, urlsplit

import composite as C
from . import sec_events

FINRA = "https://api.finra.org/data/group/otcMarket/name/consolidatedShortInterest"
FINRA_PAGE_SIZE = 1000
FINRA_MAX_PAGES = 5
SEC_INDEX = "https://www.sec.gov/data-research/sec-markets-data/fails-deliver-data"
SOURCES = {
    "short_interest_chart": C.src("FINRA", "Consolidated Short Interest", FINRA),
    "sec_ftd": C.src("SEC", "Fails-to-Deliver Data (CNS)", SEC_INDEX),
}


def static_sources(name, params=None):
    return [SOURCES[name]]


def _symbol(symbol, source):
    sym = (C._syms(symbol, 1) or [""])[0]
    if not sym:
        raise C.CompositeError("Enter a ticker.", kind="input")
    C.us_only(sym, source)
    # Both feeds encode share classes without Yahoo's separator (BRK-B -> BRKB).
    return re.sub(r"[.-]([A-C])$", r"\1", sym)


def _history(name, rows, label, second, right, convention, note):
    """Rows arrive newest first. Reverse only for Plotly."""
    ordered = rows[::-1]
    x = [r["settlement_date"] for r in ordered]
    dollars = second == "notional_usd"
    bar = dict(type="bar", name=label, x=x, y=[r["shares"] for r in ordered],
               marker={"color": C.PALETTE[0]}, hovertemplate="%{y:,.0f} shares<extra></extra>")
    if not dollars:
        bar["customdata"] = [f"{r['change_pct']:+.2f}%" if r["change_pct"] is not None else "—" for r in ordered]
        bar["hovertemplate"] = "%{y:,.0f} shares · change %{customdata}<extra></extra>"
    line = dict(type="scatter", mode="markers" if dollars else "lines" if len(rows) > 80 else "lines+markers", name=right,
                x=x, y=[r[second] for r in ordered], yaxis="y2", line={"color": C.PALETTE[1], "width": 1.5},
                marker={"size": 5, "color": C.PALETTE[1]},
                hovertemplate=("$%{y:,.2f}" if dollars else "%{y:,.2f} days") + "<extra></extra>")
    layout = C._layout(True)
    layout["yaxis"]["title"] = {"text": "Shares"}
    layout["yaxis2"] = dict(overlaying="y", side="right", showgrid=False, zeroline=False, automargin=True,
                            rangemode="tozero", title={"text": "USD" if dollars else "Days"})
    layout["annotations"] = [C._note(note)]
    return dict(data=[bar, line], layout=layout, results=rows, as_of=x[-1], sources=static_sources(name),
                units="shares and USD" if dollars else "shares, percent and days", convention=convention)


def _interest_records(sym):
    # no sortFields: FINRA answers 400 to a sort without a filter on the settlement date (seen 2026-12-23); _interest sorts
    query = {"domainFilters": [{"fieldName": "symbolCode", "values": [sym]}], "limit": FINRA_PAGE_SIZE}
    for page in range(FINRA_MAX_PAGES):
        query["offset"] = page * FINRA_PAGE_SIZE
        records = C.fetch(FINRA, parse="json", data=json.dumps(query).encode(), headers={"Content-Type": "application/json"})
        if records == {"results": []}:  # fetch normalizes HTTP 204 to an empty envelope
            return
        if not isinstance(records, list):
            raise C.CompositeError("FINRA returned an unreadable short interest response.", kind="upstream")
        yield from records
        if len(records) < FINRA_PAGE_SIZE:
            return
    C.note_partial(["part of the FINRA short interest history"])


def _interest(sym):
    by_day = {}
    for item in _interest_records(sym):
        if not isinstance(item, dict) or item.get("symbolCode") != sym:
            continue
        try:
            day = dt.date.fromisoformat(str(item.get("settlementDate"))).isoformat()
        except ValueError:
            continue
        shares = C.num(item.get("currentShortPositionQuantity"))
        if shares is None or shares < 0 or not shares.is_integer():
            continue
        prev = C.num(item.get("previousShortPositionQuantity"))
        days = C.num(item.get("daysToCoverQuantity"))
        revised = str(item.get("revisionFlag")).strip().upper() in {"R", "Y", "1", "TRUE"}
        split = str(item.get("stockSplitFlag")).strip().upper() in {"S", "Y", "1", "TRUE"}
        if day not in by_day or revised:
            by_day[day] = dict(settlement_date=day, shares=int(shares), stock_split=split,
                               change_pct=100 * (shares - prev) / prev if not split and prev and prev > 0 else None,
                               days_to_cover=days if days is not None and days >= 0 else None)
    if not by_day:
        raise C.CompositeError(f"FINRA has no consolidated short interest for {sym}.", kind="not_covered")
    return [by_day[d] for d in sorted(by_day, reverse=True)]


def short_interest_chart(symbol="AAPL"):
    sym = _symbol(symbol, "FINRA consolidated short interest")
    rows = C.cache(("finra_si", sym), 6 * 3600, lambda: _interest(sym))
    return _history("short_interest_chart", rows, "Short interest", "days_to_cover", "Days to cover",
                    "FINRA consolidated short interest is the open short position in shares at twice-monthly "
                    "settlements. Change (%) uses FINRA’s previous position and is omitted on split dates. "
                    "Days to cover are as reported by FINRA. Daily Reg SHO short volume measures trading activity, "
                    "not open positions.",
                    f"{sym} · twice monthly · settlement date")


def _files(page, n=4):
    # Restrict links to the SEC's own archive, deduplicate and sort independently of page order.
    urls = {}
    for href in re.findall(r"""(?i)href\s*=\s*['"]([^'"]+)['"]""", page):
        url = urlsplit(urljoin(SEC_INDEX, href))
        match = re.fullmatch(r"/files/data/fails-deliver-data/cnsfails(\d{6}[ab])\.zip", url.path)
        if match and url.netloc == "www.sec.gov" and url.scheme == "https":
            urls[match[1]] = url.geturl()
    if len(urls) < 4:
        raise C.CompositeError("SEC did not list four recent fails-to-deliver files.", kind="upstream")
    return [urls[key] for key in sorted(urls, reverse=True)[:n]]


def _read_half(raw, index):
    """Count each CUSIP once and value only the shares with a reported price."""
    unpriced_shares = {}
    totals = {}
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            member = next(n for n in archive.namelist() if n.lower().endswith(".txt"))
            with archive.open(member) as stream:
                if not stream.readline().startswith(b"SETTLEMENT DATE|CUSIP|SYMBOL|QUANTITY (FAILS)|"):
                    raise ValueError("unexpected SEC columns")
                for line in stream:
                    fields = line.rstrip(b"\r\n").split(b"|")
                    if len(fields) != 6:
                        continue
                    date, cusip, ticker, quantity, _, price = fields
                    sym = ticker.decode("ascii", errors="replace").strip().upper()
                    if not sym or len(date) != 8 or not date.isdigit() or not quantity.isdigit():
                        continue
                    try:
                        day = dt.date.fromisoformat(date.decode()).isoformat()
                    except ValueError:
                        continue
                    px = C.num(price.decode("ascii", errors="replace"))
                    key = (sym, day, cusip)
                    shares, priced, dollars = totals.get((sym, day), (0, 0, 0))
                    if key not in unpriced_shares:
                        unpriced_shares[key] = int(quantity)
                        shares += unpriced_shares[key]
                    # A duplicate may supply a missing price, but never value a CUSIP twice.
                    if unpriced_shares[key] and px is not None and px > 0:
                        priced += unpriced_shares[key]
                        dollars += unpriced_shares[key] * Decimal(str(px))
                        unpriced_shares[key] = 0
                    totals[sym, day] = shares, priced, dollars
    except (ValueError, StopIteration, zipfile.BadZipFile, zlib.error, EOFError) as exc:
        raise C.CompositeError("SEC returned an unreadable fails-to-deliver archive.", kind="upstream") from exc
    if not unpriced_shares:
        raise C.CompositeError("SEC returned an empty fails-to-deliver file.", kind="upstream")
    for (sym, day), (shares, priced, dollars) in totals.items():
        price = float(dollars / priced) if priced else None
        notional = float(round(dollars, 2)) if priced else None
        index.setdefault(sym, {})[day] = (shares, price, notional)


def _ftd_index():
    # Share EDGAR's fair-access pacing, cooldown and SEC_USER_AGENT across all SEC downloads.
    page = C.fetch(SEC_INDEX, provider=sec_events.PROVIDER, parse="text")
    index = {}
    for url in _files(page):
        _read_half(C.fetch(url, provider=sec_events.PROVIDER), index)

    # One rolling disk entry for all four files. Compress by ticker so a lookup only expands its own dates.
    packed = {sym: base64.b64encode(zlib.compress(json.dumps(days, separators=(",", ":")).encode())).decode()
              for sym, days in index.items()}
    if len(json.dumps(packed)) >= 4_999_000:
        return C.Partial(packed)  # memory only if a future release outgrows the disk budget
    return packed


def sec_ftd(symbol="AAPL"):
    sym = _symbol(symbol, "SEC fails to deliver")
    index = C.cached_disk("sec_ftd_v3", 24 * 3600, _ftd_index)
    if sym not in index:
        raise C.CompositeError(f"SEC reports no fails for {sym} in the latest four files.", kind="not_covered")
    days = json.loads(zlib.decompress(base64.b64decode(index[sym])))
    rows = []
    for day, (shares, price, notional) in sorted(days.items(), reverse=True):
        rows.append(dict(settlement_date=day, shares=shares, price_usd=price, notional_usd=notional))
    return _history("sec_ftd", rows, "Outstanding fails", "notional_usd", "Notional (USD)",
                    "SEC cumulative fail balances combine shares across CUSIPs for each symbol, never across "
                    "dates. Only reported settlements are shown. USD notional sums shares × SEC price for priced "
                    "CUSIPs only. Price is share-weighted over those CUSIPs. "
                    "Fails can arise from long or short sales. Publication lag is 15–30 days.",
                    f"{sym} · outstanding balance · 15–30 day lag")
