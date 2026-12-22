"""Bitcoin, ether and solana perpetual futures on OKX, Bybit and Deribit: /x/crypto_perps.

funding a year = rate x (24 / hours the rate covers) x 365, not compounded. Positive: longs pay shorts.
basis          = (mark - index) / index, each contract against its own venue's index.
open interest  = one side of every contract, in dollars. A coin-margined contract is worth a fixed number of dollars; a USDT or
                 USDC contract is counted at coins x mark price, a stablecoin at one dollar.

What the venues send differs (their API documentation, checked 2026-12-22):
- OKX and Bybit send the rate expected for the funding period under way; the period is the contract's own (8, 4, 2 or 1 hours).
- Deribit charges funding continuously: funding_8h is what the last eight hours came to (it equals get_funding_rate_value over
  them, not since the last 8-hour mark as the documentation has it). current_funding, the rate of this second, is left out: it
  is zero most of the time. Its ticker allows one request a second, so the book summaries are read, one per currency; their
  estimated_delivery_price is the index of a perpetual.
- Bybit's openInterest counts both sides of each contract, twice what the others count. singleOpenInterest is the one side.
- Deribit reports open interest eight hours late.
Binance is not asked: it refuses requests from the United States and other countries."""

from __future__ import annotations

import datetime as dt

import composite as C

OKX, BYBIT, DERIBIT = "https://www.okx.com/api/v5/", "https://api.bybit.com/v5/market/tickers", "https://www.deribit.com/api/v2/public/get_book_summary_by_currency"
COINS = {"BTC": "Bitcoin", "ETH": "Ether", "SOL": "Solana"}
OPTIONS = [{"label": "All coins", "value": "ALL"}, *({"label": k, "value": k} for k in COINS)]
# venue -> [(coin, contract, what margins it, an inverse contract: worth a number of dollars, not of coins)]
CONTRACTS = {
    "OKX": [(c, f"{c}-{q}-SWAP", m, q == "USD") for c in COINS for q, m in (("USDT", "USDT"), ("USD", c))],
    "Bybit": [(c, c + q, m, q == "USD") for c in COINS for q, m in (("USDT", "USDT"), ("PERP", "USDC"), ("USD", c))],
    "Deribit": [(c, f"{c}{q}-PERPETUAL", m, not q) for c in COINS for q, m in (("", c), ("_USDC", "USDC")) if (c, q) != ("SOL", "")],
}
TTL = 60
SOURCES = [C.src("OKX", "Funding rate, mark and index price, open interest", "https://www.okx.com/docs-v5/en/#public-data-rest-api"),
           C.src("Bybit", "Tickers: funding rate, mark and index price, single-side open interest", "https://bybit-exchange.github.io/docs/v5/market/tickers"),
           C.src("Deribit", "Book summaries: 8-hour funding, mark and index price, open interest", "https://docs.deribit.com/api-reference/market-data/public-get_book_summary_by_currency")]


def static_sources(name, params=None):
    return SOURCES


def annualized(rate, hours):
    """A funding rate (fraction) over `hours`, in percent a year of 365 days."""
    return rate * 24 / hours * 365 * 100 if rate is not None and hours and 0 < hours <= 24 else None


def _bad(venue, what):
    return C.CompositeError(f"{venue} sent an answer that could not be read for {what}.", kind="upstream")


def _row(venue, contract, *, mark=None, index=None, rate=None, hours=None, size=None, ts=None):
    """size: open interest in dollars (inverse) or in coins. lost: what the venue did not send, named for the reader."""
    coin, name, margin, inverse = contract
    mark, index, size, rate, hours, ts = (C.num(v) for v in (mark, index, size, rate, hours, ts))
    mark, index = (v if v and v > 0 else None for v in (mark, index))
    size = None if size is None or size < 0 else size
    usd = size if inverse or size is None else size * mark if mark else None
    yearly = annualized(rate, hours)
    lost = [what for what, v in (("mark price", mark), ("index price", index), ("funding", yearly), ("open interest", size)) if v is None]
    return {"coin": coin, "venue": venue, "contract": name, "margin": margin, "mark": mark,
            "basis_bp": (mark - index) / index * 1e4 if mark and index else None,
            "rate": rate, "hours": hours, "funding_ann": yearly, "oi_usd": usd, "ts": ts, "empty": len(lost) == 4,
            "lost": f"{venue} {name}" + (f" ({', '.join(lost)})" if len(lost) < 4 else "") if lost else ""}


def _rows(rows):
    """A venue's contracts as its reader returns them: held only briefly when something is missing. Which part, the view says for the coins it shows."""
    if all(r["empty"] for r in rows):
        raise _bad(rows[0]["venue"], "any contract")
    return C.Partial(rows) if any(r["lost"] for r in rows) else rows


def _all(asks, ask):
    """{key: answer} of the requests that answered, asked at once. Raises when none did."""
    def one(a):
        try:
            return ask(a)
        except C.CompositeError as e:
            return e
    with C.cf.ThreadPoolExecutor(max_workers=8) as ex:
        got = list(ex.map(one, asks.values()))
    if all(isinstance(g, C.CompositeError) for g in got):
        raise got[0]
    return {k: g for k, g in zip(asks, got) if not isinstance(g, C.CompositeError)}


def read_okx():
    asks = {"mark": ("public/mark-price?instType=SWAP", None), "oi": ("public/open-interest?instType=SWAP", None)}
    for _, name, _, _ in CONTRACTS["OKX"]:
        asks[name] = (f"public/funding-rate?instId={name}", name)
        asks[name[:-5]] = (f"market/index-tickers?instId={name[:-5]}", name[:-5])       # the index of BTC-USDT-SWAP is BTC-USDT

    def ask(a):
        got = C.fetch(OKX + a[0], parse="json")
        rows = got.get("data") if isinstance(got, dict) and str(got.get("code")) == "0" else None
        rows = {r.get("instId"): r for r in rows if isinstance(r, dict)} if isinstance(rows, list) else {}
        if not rows or (a[1] and a[1] not in rows):
            raise _bad("OKX", a[0])
        return rows
    got, out = _all(asks, ask), []
    for c in CONTRACTS["OKX"]:
        name = c[1]
        mark, size, rate, index = (got.get(k, {}).get(who) or {} for k, who in (("mark", name), ("oi", name), (name, name), (name[:-5], name[:-5])))
        begin, end, after = (C.num(rate.get(k)) for k in ("prevFundingTime", "fundingTime", "nextFundingTime"))
        # the period the rate covers ends at fundingTime; when its start is not given, the next period is as long
        ms = end - begin if end and begin else after - end if end and after else None
        out.append(_row("OKX", c, mark=mark.get("markPx"), index=index.get("idxPx"), rate=rate.get("fundingRate"), hours=ms / 3.6e6 if ms else None,
                        size=size.get("oiUsd" if c[3] else "oiCcy"), ts=max(C.num(x.get("ts")) or 0 for x in (mark, size, index))))
    return _rows(out)


def read_bybit():
    def ask(c):
        got = C.fetch(f"{BYBIT}?category={'inverse' if c[3] else 'linear'}&symbol={c[1]}", parse="json")
        if isinstance(got, dict) and got.get("retCode") == 10006:
            raise C.CompositeError("Bybit is limiting requests.", kind="rate_limited")
        rows = got.get("result") if isinstance(got, dict) and got.get("retCode") == 0 else None
        rows = rows.get("list") if isinstance(rows, dict) else None
        r = next((r for r in rows if isinstance(r, dict) and r.get("symbol") == c[1]), None) if isinstance(rows, list) else None
        if r is None:
            raise _bad("Bybit", c[1])
        return _row("Bybit", c, mark=r.get("markPrice"), index=r.get("indexPrice"), rate=r.get("fundingRate"), hours=r.get("fundingIntervalHour"),
                    size=r.get("singleOpenInterest"), ts=got.get("time"))
    got = _all({c[1]: c for c in CONTRACTS["Bybit"]}, ask)
    return _rows([got.get(c[1]) or _row("Bybit", c) for c in CONTRACTS["Bybit"]])


def read_deribit():
    def ask(ccy):
        got = C.fetch(f"{DERIBIT}?currency={ccy}&kind=future", parse="json")
        rows = got.get("result") if isinstance(got, dict) else None
        if not isinstance(rows, list):
            raise _bad("Deribit", f"{ccy} contracts")
        return {r.get("instrument_name"): r for r in rows if isinstance(r, dict)}
    got, out = _all({c[2]: c[2] for c in CONTRACTS["Deribit"]}, ask), []
    for c in CONTRACTS["Deribit"]:
        r = got.get(c[2], {}).get(c[1]) or {}
        out.append(_row("Deribit", c, mark=r.get("mark_price"), index=r.get("estimated_delivery_price"), rate=r.get("funding_8h"), hours=8, size=r.get("open_interest"),
                        ts=r.get("creation_timestamp")))
    return _rows(out)


READERS = {"OKX": read_okx, "Bybit": read_bybit, "Deribit": read_deribit}


def _mean(rows, key):
    """The average of a figure over the contracts the total counts, by open interest; None when one of them lacks it."""
    got = [(r[key], r["oi_usd"]) for r in rows if r["oi_usd"]]
    return sum(v * w for v, w in got) / sum(w for _, w in got) if got and all(v is not None for v, _ in got) else None


def summary(coin, rows):
    """The row of a coin over all venues; it says how many of the contracts asked for its open interest adds up."""
    counted = [r for r in rows if r["oi_usd"] is not None]
    asked = sum(c[0] == coin for v in CONTRACTS.values() for c in v)
    return {"coin": coin, "venue": "All", "margin": "", "contract": f"{asked} contracts" if len(counted) == asked else f"{len(counted)} of {asked} contracts",
            "mark": None, "rate": None, "hours": None, "basis_bp": _mean(rows, "basis_bp"), "funding_ann": _mean(rows, "funding_ann"),
            "oi_usd": sum(r["oi_usd"] for r in counted) if counted else None}


def crypto_perps(currency="ALL", **_):
    """Per coin, the total of the three venues, then the contracts by open interest."""
    pick = str(currency or "ALL").strip().upper()
    if pick != "ALL" and pick not in COINS:
        raise C.CompositeError(f"Choose a coin: {', '.join(COINS)}, or ALL.", kind="input")

    def venue(v):
        try:
            return C.cached(("crypto_perps", v), TTL, READERS[v])
        except C.CompositeError as e:
            C.note_partial([v])         # whatever the reason (a 404 too): these contracts exist and are missing
            return e
    with C.cf.ThreadPoolExecutor(max_workers=len(READERS)) as ex:
        got = dict(zip(READERS, ex.map(venue, READERS)))
    failed = {v: g for v, g in got.items() if isinstance(g, C.CompositeError)}
    if len(failed) == len(got):
        raise next(iter(failed.values()))
    refused = [v for v, e in failed.items() if "HTTP 403" in str(e)]
    out, times = [], []
    for coin in COINS if pick == "ALL" else [pick]:
        rows = [r for v, g in got.items() if v not in failed for r in g if r["coin"] == coin]
        C.note_partial([r["lost"] for r in rows if r["lost"]])
        rows = sorted((r for r in rows if not r["empty"]), key=lambda r: -(r["oi_usd"] or 0))
        if not rows:
            continue
        total = summary(coin, rows)
        times += [r["ts"] for r in rows if r["ts"]]
        for r in (total, *rows):
            out.append({"coin": coin, "venue": r["venue"], "contract": r["contract"], "margin": r["margin"], "mark": r["mark"],
                        "funding_ann": _round(r["funding_ann"], 2), "funding_pct": _round(r["rate"], 5, 100), "hours": r["hours"],
                        "basis_bp": _round(r["basis_bp"], 1), "oi_bn": _round(r["oi_usd"], 4, 1e-9),
                        "share_pct": _round(r["oi_usd"] / total["oi_usd"], 1, 100) if r["oi_usd"] is not None and total["oi_usd"] else None})
    if not times:
        raise C.CompositeError("The venues sent no dated prices just now.", kind="upstream")
    notes = ["OKX and Bybit: the rate expected for the funding period under way. Deribit charges funding continuously: what the last 8 hours came to.",
             "Open interest counts one side of each contract, USDT and USDC at one dollar. Deribit reports it 8 hours late. Other venues, Binance among them, "
             "are not included, so the totals are not the whole market."]
    notes += [f"{v} refused the request (HTTP 403), as it does from some countries or after too many requests: its contracts are missing from the totals." for v in refused]
    return {"results": out, "sources": [s for s in SOURCES if s["name"] not in failed], "notes": notes,
            "as_of": dt.datetime.fromtimestamp(max(times) / 1000, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "convention": "Funding a year = rate x 24 / hours covered x 365, not compounded; positive when longs pay shorts. Basis = (mark - index) / index. "
                          "The row of a coin over all venues averages its contracts by open interest"}


def _round(v, digits, scale=1):
    return None if v is None else round(v * scale, digits) + 0.0
