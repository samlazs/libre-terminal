"""Comparable companies selection, EV components, and peer table view."""

from __future__ import annotations

import datetime as dt
import json
import math
import re
import threading
import time
from collections import OrderedDict
from itertools import zip_longest
import urllib.parse

import composite as C

from ..core import contract
from ..core.cache import REFRESH_SINCE
from . import peer_selection
from .peer_selection import is_bank, normalized_name as _norm_name  # noqa: F401

# ---------------------------------------------------------------- comparable companies
def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", str(s or "").lower()).strip("-")


BANK_NA = "n/m for banks"
# for a bank, interest is revenue and debt is raw material: gross margin, EBITDA and EV multiples carry no meaning
BANK_BLANK = ("ev_usd", "ev_ebitda", "ev_sales", "nd_ebitda", "gross_margin", "ebitda_margin")


_METRICS_LOCK = threading.Lock()
_PROFILES: OrderedDict = OrderedDict()                # symbol -> (time fetched, profile), so overlapping pools share requests


def _profiles(symbols, labelled=()):
    """Yahoo business, issuer identity and financial profile by symbol. Cache complete batches for a week, pools for a day.

    When its company module fails, Yahoo still answers with a name and a cap but no industry. Such a row is not kept, and
    counts as missing for `labelled` symbols, known to have an industry, and for a symbol asked for alone. Yahoo never
    has that module for a few companies (EBCRY) and does not know some SEC filers (TVCN): when a second request for a
    pool of `labelled` candidates answers in full for another company but still not for them, there is no more to wait for."""
    symbols = sorted(set(symbols))
    if not symbols:
        return {}

    def run():
        now = time.time()
        with _METRICS_LOCK:                               # a throttled batch is asked again only for what it still lacks
            out = {s: hit[1] for s in symbols
                   if REFRESH_SINCE.get() is None and (hit := _PROFILES.get(s)) and now - hit[0] < 86400}
        need = [s for s in symbols if s not in out]
        chunks = [need[i:i + 30] for i in range(0, len(need), 30)]

        def one(ch, timeout=7):
            try:
                return C.api(C.V5, "equity/profile", _timeout=timeout, symbol=",".join(ch), provider="yfinance") or []
            except C.CompositeError as e:
                C.partial_from(e, "Yahoo Finance company profiles")
                return []

        def keep(answers):
            for rows in answers:
                for r in rows:
                    if r.get("symbol"):
                        out[r["symbol"]] = {
                            "name": r.get("name") or "", "sector": r.get("sector") or "",
                            "industry": r.get("industry_category") or r.get("industry") or "",
                            "market_cap": r.get("market_cap"), "currency": r.get("currency"),
                            "type": str(r.get("issue_type") or "").upper(),
                            "long_description": r.get("long_description") or "", "company_url": r.get("company_url"),
                            "exchange": r.get("stock_exchange") or r.get("exchange"),
                            "country": r.get("hq_country") or r.get("country"), "cik": r.get("cik"),
                        }

        def lacking():
            bare = {s for s, p in out.items() if p["market_cap"] and p["type"] in ("", "EQUITY") and not p["industry"]}
            return set(symbols) - out.keys() | (bare & set(labelled) if len(symbols) > 1 else bare)
        with C.cf.ThreadPoolExecutor(max_workers=3) as ex:
            keep(ex.map(one, chunks))
        gaps, control = lacking(), next((s for s in symbols if s in out and out[s]["industry"]), None)
        if labelled and control and 0 < len(gaps) <= 8 and C.time_left(25) > 4:
            again = one([*sorted(gaps), control], 4)
            keep([[r for r in again if r.get("symbol") in gaps]])
            works = any(r.get("symbol") == control and (r.get("industry_category") or r.get("industry")) for r in again)
            gaps = set() if works else lacking()
        with _METRICS_LOCK:
            _PROFILES.update({s: (now, out[s]) for s in need if s in out and out[s]["industry"]})
            while len(_PROFILES) > 2048:
                _PROFILES.popitem(last=False)
        if not out:
            raise C.CompositeError("Yahoo Finance returned no company profiles.")
        if gaps:
            C.note_partial(["Yahoo Finance company profiles"])
        return out
    # One reply that works for another company can still have lost a candidate: a candidate pool is kept for a day only.
    return C.cached_disk(C.disk_name("prof_v3_", ",".join(symbols) + ("|pool" if labelled else "")), (1 if labelled else 7) * 86400, run)


def _yahoo_recs(sym):
    """Yahoo Finance co-watch edges. The score is affinity, not evidence of a shared business."""
    def run():
        url = "https://query2.finance.yahoo.com/v6/finance/recommendationsbysymbol/" + urllib.parse.quote(sym, safe="")
        try:
            j = json.loads(C._download(url, timeout=4))
        except (ValueError, UnicodeError) as e:
            raise C.CompositeError("Invalid Yahoo Finance recommendations.") from e
        res = ((j.get("finance") or {}).get("result") or [{}])[0] or {}
        rows = [{"symbol": r["symbol"], "score": C.num(r.get("score"))}
                for r in res.get("recommendedSymbols") or [] if r.get("symbol") and r["symbol"] != sym]
        if not rows:
            C.note_partial(["Yahoo Finance recommendations"])
        return rows[:8]
    return C.cached_disk(C.disk_name("recs_v2_", sym), 7 * 86400, run)


class _Incomplete(Exception):
    """Carry an uncached selection out of cached_disk, including its source notes."""


def _complete_day(key, fn):
    # Even the normal short in-memory Partial hold would let a tight request
    # suppress optional evidence for a subsequent request with a full budget.
    def run():
        value = C._collect(fn)
        if isinstance(value, C.Partial):
            raise _Incomplete(value)
        return value

    try:
        return C.cached_disk(key, 86400, run)
    except _Incomplete as exc:
        return C._serve(exc.args[0])


def _optional(label, reserve, fn, *args):
    """Set a shorter deadline for the whole stage, including retries and worker threads."""
    budget = min(5.0, C.time_left(25) - reserve)
    if budget < 1:
        C.note_partial([label])
        return {}
    token = contract.set_deadline(budget + contract.DEADLINE_RESERVE_S)
    try:
        return fn(*args)
    except (C.CompositeError, TimeoutError):
        C.note_partial([label])
        return {}
    finally:
        contract._DEADLINE.reset(token)


def _stage(reserve, fn, *args):
    """Run a required stage under the request's deadline less `reserve` seconds for what follows (at most 55% of what is left)."""
    left = C.time_left()
    if left is None:
        return fn(*args)
    token = contract.set_deadline(left - min(reserve, .55 * left) + contract.DEADLINE_RESERVE_S)
    try:
        return fn(*args)
    finally:
        contract._DEADLINE.reset(token)


def _filings(sym, subject):
    """One bounded page of full-text hits. One vote per other listed filer, regardless of exhibit count."""
    from . import sec_events

    name = peer_selection.search_name(subject.get("name"))
    if not name:
        return {}

    def run():
        tickers = sec_events._tickers()
        if not tickers:
            raise C.CompositeError("SEC issuer map unavailable.")
        own = {str(c).lstrip("0") for c in (subject.get("cik"), tickers.get(sym), tickers.get(sym.replace(".", "-"))) if c}
        listed = {}
        for ticker, cik in tickers.items():
            key = str(cik).lstrip("0")
            if ticker and key.isdigit() and key not in own:
                listed.setdefault(key, ticker)

        end = C._today()
        query = urllib.parse.urlencode(dict(q=f'"{name}"', forms="10-K,20-F,S-1", dateRange="custom",
                                           startdt=C.minus_months(end, 18), enddt=end))
        data = C.fetch("https://efts.sec.gov/LATEST/search-index?" + query,
                       provider="sec_efts", parse="json", ua=sec_events.SEC_UA, timeout=4)
        page = data.get("hits") if isinstance(data, dict) else None
        if not isinstance(page, dict) or not isinstance(page.get("hits"), list):
            raise C.CompositeError("Invalid SEC filing search response.")
        hits = page["hits"][:100]
        total = page.get("total")
        count = total.get("value") if isinstance(total, dict) else total
        shards = data.get("_shards") or {}
        if (data.get("timed_out") or not isinstance(shards, dict) or shards.get("failed")
                or (isinstance(count, int) and len(hits) < min(count, 100))):
            C.note_partial(["SEC filing search"])
        filings = {}
        for hit in hits:
            source = hit.get("_source") if isinstance(hit, dict) else None
            if not isinstance(source, dict) or not isinstance(source.get("ciks"), list) or not source["ciks"]:
                C.note_partial(["SEC filing search"])
                continue
            if source.get("form") and source["form"] not in ("10-K", "20-F", "S-1"):
                continue
            for cik in source["ciks"]:
                ticker = listed.get(str(cik).lstrip("0"))
                if ticker and ticker != sym:
                    filings[ticker] = 1
                    if len(filings) == 12:
                        return filings
        return filings

    key = C.disk_name("peer_efts_", f"{sym}|{name}|{subject.get('cik')}")
    return _complete_day(key, lambda: _optional("SEC filing search", 0, run))


def _us_close(symbol, profile):
    # The trading venue matters here, not the issuer's headquarters (e.g. ADRs).
    venue = (profile.get("exchange") or "").strip().upper()
    if venue:
        return venue.startswith(("NASDAQ", "NYSE")) or venue in {
            "NMS", "NGM", "NCM", "NYQ", "ASE", "PCX", "BTS", "AMEX", "TOR", "VAN", "PNK", "OQX", "OQB"}
    return "." not in symbol or symbol.endswith((".TO", ".V"))


def _last_trade(symbol):
    """Date of the last trade Yahoo knows, also for a delisted symbol whose history is gone. None when it does not say."""
    try:
        data = C.fetch("https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(symbol, safe="") + "?range=5d&interval=1d",
                       parse="json", timeout=3)
        stamp = C.num(data["chart"]["result"][0]["meta"].get("regularMarketTime"))
        return dt.datetime.fromtimestamp(stamp, dt.timezone.utc).date().isoformat() if stamp else None
    except (C.CompositeError, KeyError, IndexError, TypeError, AttributeError, ValueError, OSError):
        C.note_partial(["Yahoo Finance peer price history"])
        return None


def _residuals(sym, shortlist, profiles, quiet=None):
    """Residual return similarity by peer. `quiet` collects peers that no longer trade: {symbol: last trade date}."""
    symbols = list(dict.fromkeys([sym, "SPY", *shortlist]))
    history = C.history(symbols, C._today() - dt.timedelta(days=400)) or {}
    # A complete price bundle can be marked partial while it refreshes in the background.
    # Yahoo keeps the profile of a delisted company but drops its prices. That is not an outage, and must not keep the
    # selection partial (and uncached) forever, but only its last trade date tells the two apart.
    spy = history.get("SPY")                             # an old saved bundle must not make every peer look delisted
    cutoff = ((dt.date.fromisoformat(spy[-1][0]) if spy else C._today()) - dt.timedelta(days=14)).isoformat()
    old = [s for s in shortlist if not (rows := history.get(s)) or rows[-1][0] < cutoff]      # none, or a saved bundle not refreshed
    ended = {}
    if 0 < len(old) <= 8:
        with C.cf.ThreadPoolExecutor(max_workers=4) as ex:
            ended = {s: day for s, day in zip(old, ex.map(_last_trade, old)) if day and day < cutoff}
    if quiet is not None:
        quiet.update(ended)
    if (getattr(history, "missing", None) or getattr(history, "stale_ts", None) or len(ended) < len(old)
            or not history.get(sym) or not history.get("SPY")):
        C.note_partial(["Yahoo Finance peer price history"])
    scores = {}
    for s in shortlist:
        # SPY closes in New York, so an overseas pair also needs weekly alignment.
        weekly = not (_us_close(sym, profiles[sym]) and _us_close(s, profiles[s]))
        signal = peer_selection.residual_signal(history.get(sym) or [], history.get(s) or [],
                                                history.get("SPY") or [], weekly=weekly)
        if signal is not None:
            scores[s] = signal
    return scores


SOFTWARE = ("Software - Application", "Software - Infrastructure")


def _cap_usd(cap, ccy, fx):
    """Yahoo reports cap in the major unit even for a price quoted in pence."""
    cap, rate = C.num(cap), fx.get(ccy)
    return cap * rate / C.MINOR_UNITS.get(ccy, (ccy, 1))[1] if cap and rate else None


def _rates(currencies):
    """USD rates. A listing without its rate has no size and would drop out, so a missing rate makes the answer partial."""
    wanted = {c for c in currencies if c}
    fx = C._usd_rates(wanted)
    if wanted - fx.keys():
        C.note_partial(["FX rates (Yahoo Finance)"])
    return fx


def _screen(industry, region, expected=True):
    """Every line of one Yahoo industry in one market, largest first. Yahoo spells the industry with an em dash here.

    An empty answer is an error where companies are `expected`: the subject's own industry at home, and any in the U.S."""
    def run():
        config = {"type": "equity", "sort_field": "intradaymarketcap", "sort_type": "DESC", "filters": [
            {"field": "industry", "operator": "eq", "value": industry.replace(" - ", "\u2014")},
            {"field": "region", "operator": "eq", "value": region}]}
        rows = C.api(C.V5, "equity/screener", provider="yfinance", _timeout=5, config=json.dumps(config), limit=250) or []
        rows = [{k: r.get(k) for k in ("symbol", "name", "market_cap", "currency", "exchange", "price", "volume")} | {"industry": industry}
                for r in rows if r.get("symbol")]
        if not rows and expected:
            raise C.CompositeError(f"Yahoo Finance returned no {industry} companies.")
        return rows
    return C.cached_disk(C.disk_name("peer_screen_", f"{industry}|{region}" + ("" if expected else "|any")), 86400, run)


def _screened(sym, subject):
    """(same-industry issuers, the subject's U.S. line) from its home market and the U.S. lines, which include most foreign ADRs."""
    industry = subject.get("industry")
    if not industry:
        return {}, None
    # Yahoo splits direct software rivals between its two labels: SAP and Oracle, Shopify and Block.
    labels = SOFTWARE if industry in SOFTWARE else (industry,)
    asks = [(label, g) for g in dict.fromkeys([peer_selection.home_region(sym), "us"]) for label in labels]
    with C.cf.ThreadPoolExecutor(max_workers=4) as ex:
        found = list(ex.map(lambda a: C._safe(_screen, *a, a[0] == industry or a[1] == "us", missing="Yahoo Finance industry screen") or [], asks))
    fx = _rates({r.get("currency") for part in found for r in part} | {subject.get("currency")})
    rows = []
    for r in (r for part in found for r in part):
        price, volume, rate = C.num(r.get("price")), C.num(r.get("volume")), fx.get(r.get("currency"))
        rows.append(dict(r, cap_usd=_cap_usd(r.get("market_cap"), r.get("currency"), fx),
                         traded_usd=price * volume * rate if price and volume and rate else None))
    size = _cap_usd(subject.get("market_cap"), subject.get("currency"), fx)
    return peer_selection.screened(sym, subject, rows, size), peer_selection.twin(sym, subject, rows)


def _candidate_pool(sym):
    """(subject profile, candidate edges, profiles of the screened candidates)."""
    def recs(s):
        return C._safe(C._yahoo_recs, s, missing="Yahoo Finance recommendations") or []

    def listing(path, **params):
        rows = C._safe(lambda: C.api(C.V5, path, provider="yfinance", _timeout=5, **params),
                       missing="Yahoo Finance sector lists") or []
        if not rows:
            C.note_partial(["Yahoo Finance sector lists"])
        return [r["symbol"] for r in rows if r.get("symbol")][:20]

    with C.cf.ThreadPoolExecutor(max_workers=8) as ex:
        first = ex.submit(recs, sym)
        subj = C._profiles([sym]).get(sym)
        if not subj:
            raise C.CompositeError(f"No profile for {sym}. Press Peers on the card to type them.")
        # Run alongside the Yahoo requests, leaving time for candidate profiles and the table.
        filing_task = ex.submit(_filings, sym, subj)
        screen_task = ex.submit(_screened, sym, subj)
        sector, industry = C._slug(subj.get("sector")), C._slug(subj.get("industry"))
        lists = []
        if sector and industry:
            for path in ("yfinance/industry/top_performing", "yfinance/industry/top_growth"):
                lists.append(ex.submit(listing, path, sector=sector, industry=industry))
        if sector:
            lists.append(ex.submit(listing, "yfinance/sectors/top_companies", sector=sector))
        # Only a listing abroad waits for the screen here: it names the U.S. line whose co-watch list is read too.
        twin = screen_task.result()[1] if peer_selection.home_region(sym) != "us" else None
        both = zip_longest(first.result(), recs(twin) if twin else ())
        direct = list({r["symbol"]: r for pair in both for r in pair if r and r["symbol"] not in (sym, twin)}.values())[:10]
        via = [row["symbol"] for row in direct[:4]]
        second = dict(zip(via, ex.map(recs, via)))
        screen = screen_task.result()[0]
    pool = peer_selection.candidate_pool(sym, direct, second, [f.result() for f in lists], filing_task.result(), screen)
    return subj, pool, screen


def _peer_reasons(sym):
    """Ranked, JSON-safe evidence. Only complete selections persist for a day."""
    def run():
        subj, pool, screen = _stage(14, _candidate_pool, sym)
        # The screen already names the industry, cap and currency, so a throttled profile costs only the description.
        described = (C._safe(lambda: _stage(8, C._profiles, pool, tuple(screen)), missing="Yahoo Finance company profiles") if screen
                     else _stage(8, C._profiles, pool))
        profiles = {**{s: p for s, p in (described or {}).items() if s not in screen or p.get("industry")}, sym: subj}
        profiles = {**{s: p for s, p in screen.items() if s in pool}, **profiles}
        fx = _optional("FX rates (Yahoo Finance)", 8, _rates,
                       {p.get("currency") for p in profiles.values() if p.get("market_cap")}) or {"USD": 1.0}
        caps = {s: cap for s, p in profiles.items() if (cap := _cap_usd(p.get("market_cap"), p.get("currency"), fx))}
        shortlist = peer_selection.select(sym, profiles, pool, caps=caps, limit=24)
        reasons = {}
        if shortlist:
            quiet = {}
            residuals = _optional("Yahoo Finance peer price history", 8, _residuals, sym, shortlist, profiles, quiet)
            reasons = peer_selection.select(sym, profiles, pool, caps=caps, residuals=residuals)
            for s, last in quiet.items():
                if s in reasons:
                    reasons[s]["reason"] += f"; last traded {last}, figures from then"
        if not reasons:
            if missing := C._PARTIAL_NOTES.get():         # an outage, not a company without peers
                raise C.CompositeError(f"No peers for {sym} yet: no answer from {', '.join(missing)}. Try again, or press Peers "
                                       "on the card to type them.")
            raise C.CompositeError(f"{NO_PEERS} {sym}. Press Peers on the card to type them.")
        return reasons
    return _complete_day(C.disk_name("peer_reasons_v3_", sym), run)


PEERS_MAX = 25          # of one company, automatic or chosen; the page says so before it takes more


def _peers(sym):
    """Ticker list used by risk and other callers."""
    return list(_peer_reasons(sym))


COMP_FIELDS = ["mcap_usd", "ev_usd", "pe", "fwd_pe", "peg", "ev_ebitda", "ev_sales", "pb", "gross_margin", "ebitda_margin", "op_margin", "net_margin",
               "rev_growth", "eps_growth", "roe", "nd_ebitda", "div_yield", "beta", "ret_1y"]

_METRICS: OrderedDict = OrderedDict()                 # symbol -> (time fetched, Yahoo key metrics); bounded in comps()
_METRICS_MAX = 512


# The one plausibility rule for every multiple (audit E8): a real value is kept; only a figure that cannot be right is
# blanked, with a note naming the symbol: not a finite number, a zero or negative denominator, or, for a multiple with a
# registered band (core/num.py BANDS: EV/EBITDA and P/B above 200x, EV/sales above 100x), a value only a source error gives
# (pence read as pounds on London listings). P/E and forward P/E have no ceiling: a tiny profit gives a real 900x.
MULTIPLES = {"pe": ("P/E", "earnings"), "fwd_pe": ("Forward P/E", "forward earnings"), "ev_ebitda": ("EV/EBITDA", "EBITDA"),
             "ev_sales": ("EV/sales", "revenue"), "pb": ("P/B", "book value"), "peg": ("PEG", "EPS growth")}


def _source_error(raw) -> bool:
    return isinstance(raw, (int, float)) and not isinstance(raw, bool) and (not math.isfinite(raw) or raw <= 0)


def peg(fwd_pe, eps_growth, what=None):
    """PEG = forward P/E / EPS growth in percent (18 / 12 = 1.50), with the growth the comps row shows (latest quarter
    against a year earlier, a fraction), through multiple(). Growth zero or negative: blank with a note. No forward
    P/E (missing, or blank for negative forward earnings): no PEG, silently (that blank is noted already)."""
    f, g = C.num(fwd_pe), C.num(eps_growth)
    if f is None or g is None:
        return None
    if g <= 0:
        C.note_blank(f"PEG{f' for {what}' if what else ''} left blank: EPS growth zero or negative ({g * 100:+.1f}%)")
        return None
    return multiple("peg", f / (g * 100), what)


def multiple(field, raw, what=None):
    """raw as a float when it can be the multiple MULTIPLES[field] names; None for a missing figure (silently) and for a
    source error (non-finite, zero or negative denominator, outside the field's band), with a note on the answer."""
    label, den = MULTIPLES[field]
    who = f" for {what}" if what else ""
    if isinstance(raw, (int, float)) and not isinstance(raw, bool) and not math.isfinite(raw):
        C.note_blank(f"{label}{who} left blank: not a finite number")
        return None
    v = C.num(raw)
    if v is None:
        return None
    if v <= 0:
        C.note_blank(f"{label}{who} left blank: {den} zero or negative ({v:,.4g}x)")
        return None
    return C.banded(field, v, what) if field in C.BANDS else v


def _financial_data(sym):
    """OpenBB key metrics omit the separate operands of Yahoo's mixed-currency EV."""
    def run():
        try:
            import yfinance as yf
            raw = yf.Ticker(sym)._data.get_raw_json(
                f"https://query2.finance.yahoo.com/v10/finance/quoteSummary/{urllib.parse.quote(sym, safe='')}",
                params={"modules": "financialData"}, timeout=6)
            data = raw["quoteSummary"]["result"][0]["financialData"]
            fields = {"total_debt": "totalDebt", "total_cash": "totalCash", "ebitda": "ebitda", "total_revenue": "totalRevenue"}
            return dict(currency=data["financialCurrency"], **{k: C.num((data.get(v) or {}).get("raw")) for k, v in fields.items()})
        except Exception:  # optional Yahoo module, including unavailable session or throttling
            return C.Partial({})
    return C.cached(("ev_inputs", sym), 900, run, partial_ttl=60)


def _share_mismatch(m, ccy):
    """Compare shares implied by cap / price with trailing sales / sales per share.

    Allow for buybacks and issuance since the weighted average. Neither implied
    count is a replacement for shares outstanding or a class conversion factor.
    """
    cap, ev, multiple, sales, book, pb = (C.num(m.get(k)) for k in (
        "market_cap", "enterprise_value", "enterprise_to_revenue", "revenue_per_share", "book_value", "price_to_book"))
    if not cap or cap <= 0 or ev is None:
        return False
    price = C.num(m.get("current_price"))
    if price:
        price *= C.MINOR_UNITS.get(ccy, (ccy, 1))[1]
    elif book and pb:
        price = book * pb
    if price and price > 0 and sales and sales > 0 and multiple and ev / multiple > 0:
        return not math.isclose(cap / price, (ev / multiple) / sales, rel_tol=.20)
    # Without sales per share, a large implied net cash position needs
    # independent balances before accepting a per-share book comparison.
    return bool(book and pb and ev < cap / 2)


def _class_values(m, sym, major):
    """Resolve conflicting share counts using company totals in one currency."""
    from .financials import yahoo_currencies
    parts = _financial_data(sym)
    if parts.get("currency") != major:
        parts = {}
    cap = C.num(m.get("market_cap"))
    debt, cash = C.num(parts.get("total_debt")), C.num(parts.get("total_cash"))
    revenue, margin, pe = (C.num(v) for v in (parts.get("total_revenue"), m.get("profit_margin"), m.get("pe_ratio")))
    # Validate the quoted cap independently of book, EV and shares outstanding.
    # Trailing P/E uses diluted EPS, so this is a check, never an estimated cap.
    if revenue and margin and pe and min(revenue, margin, pe) > 0:
        verified = math.isclose(cap, pe * margin * revenue, rel_tol=.10)
    else:
        ev = C.num(m["enterprise_value"])
        # With only a net-cash flag (no conflicting share counts), keep the
        # reported cap for a cash-rich issuer and rebuild EV from its balances.
        verified = debt is not None and cash is not None and min(debt, cash) >= 0 and (
            math.isclose(ev - debt + cash, cap, rel_tol=.10)
            or (ev < 0 and not m.get("revenue_per_share") and cash > debt))
    if not verified:
        return dict(m, market_cap=None, price_to_book=None, enterprise_value=None, enterprise_to_ebitda=None,
                    enterprise_to_revenue=None)
    row = C._first("equity/fundamental/balance", sym, period="quarter", limit=1, provider="yfinance")
    end = row.get("period_ending")
    unit = row.get("currency")
    if end and not unit:
        named = C._safe(yahoo_currencies, sym, missing="Yahoo statement currency") or {}
        unit = named.get(str(end)[:10])
    equity = C.num(row.get("common_stock_equity"))
    pb = cap / equity if end and unit == major and equity and equity > 0 else None
    shares, book = C.num(row.get("ordinary_shares_number")), C.num(m.get("book_value"))
    if pb and shares and book and not math.isclose(equity, shares * book, rel_tol=.02):
        pb = None  # A stale balance sheet cannot validate the current book figure.
    ev = None
    if debt is not None and cash is not None and min(debt, cash) >= 0:
        ev = cap + debt - cash

    def ratio(key):
        v = C.num(parts.get(key))
        return ev / v if ev and ev > 0 and v and v > 0 else None
    return dict(m, price_to_book=pb, enterprise_value=ev, enterprise_to_ebitda=ratio("ebitda"),
                enterprise_to_revenue=ratio("total_revenue"))


def bank_or_broker(industry):
    return is_bank(industry) or str(industry or "").strip().lower() == "capital markets"


def _forward_pe(m, ccy, sym):
    raw = C.num(m.get("forward_pe"))
    if raw is None:
        return None, None
    if raw <= 0:
        return None, "Forward P/E not meaningful: expected earnings zero or negative"
    major, scale = C.MINOR_UNITS.get(ccy, (ccy, 1))
    reporting = m.get("currency")
    if major and major == C.MINOR_UNITS.get(reporting, (reporting,))[0]:
        return multiple("fwd_pe", raw, sym), None
    # An ADR estimate may already be per receipt in the trading currency. Confirm
    # that directly with the next fiscal year's estimate for this exact listing.
    price = C.num(m.get("current_price"))
    if sym and price and price > 0 and major:
        def estimates():
            return C.api(C.V5, "yfinance/estimates/earnings", provider="yfinance", symbol=sym)
        rows = C._safe(lambda: C.cached(("forward_eps", sym), 900, estimates), missing="Yahoo forward EPS")
        for r in rows or []:
            if r.get("period") == "+1y" and r.get("currency") == major and (C.num(r.get("mean")) or 0) > 0:
                return multiple("fwd_pe", price * scale / r["mean"], sym), None
    return None, "Forward P/E left blank: expected earnings in the trading currency unverified"


def _ev_parts(m, ccy, fx, what=None, *, bank=False):
    """_ev_figures with every multiple through the one rule (multiple()): a figure Yahoo sent as zero, negative,
    non-finite or outside its band is blank with a note naming `what` (the symbol)."""
    major = C.MINOR_UNITS.get(ccy, (ccy,))[0]
    class_mix = what and major and major == m.get("currency") and not bank and _share_mismatch(m, ccy)
    if class_mix:
        m = _class_values(m, what, major)
    if bank:
        m = dict(m, enterprise_value=None, enterprise_to_ebitda=None, enterprise_to_revenue=None)
    elif (what and m.get("symbol") == what and major and m.get("currency") and major != m["currency"]
          and (m.get("total_debt") is None or m.get("total_cash") is None)):
        extra = _financial_data(what)
        if extra.get("currency") == m["currency"]:
            m = dict(m, **extra)
    out = C._ev_figures(m, ccy, fx, bank=bank)
    if class_mix:
        out["pb"] = m["price_to_book"]
        reasons = ["Possible share class mismatch. Valuations use company totals"]
        if not m["market_cap"]:
            reasons.append("Market cap, P/B, EV and leverage left blank: company market cap unverified")
        else:
            if out["pb"] is None:
                reasons.append("P/B left blank: no matching consolidated book equity")
            if out["ev_q"] is None:
                reasons.append("EV and leverage left blank: debt or cash unverified")
        out["note"] = ". ".join(reasons)
    out["market_cap"] = m.get("market_cap")
    out["fwd_pe"], why = _forward_pe(m, ccy, what)
    if why:
        out["note"] = ". ".join(filter(None, (out["note"], why)))
    book, pb, roe = (C.num(m.get(k)) for k in ("book_value", "price_to_book", "return_on_equity"))
    out["roe"] = roe
    reason = None
    if (book is not None and book <= 0) or (pb is not None and pb <= 0):
        out["pb"] = out["roe"] = None
        reason = "P/B and ROE left blank: book equity zero or negative"
    elif roe is not None and book is None and pb is None:
        out["roe"] = None
        reason = "ROE left blank: book equity unverified"
    elif roe is not None and abs(roe) > 2:
        reason = "ROE can be large when equity is small after buybacks"
    if reason:
        out["note"] = ". ".join(filter(None, (out["note"], reason)))
    if out["note"]:
        C.note_blank(f"{what}: {out['note']}" if what else out["note"])
    ev = C.num(m.get("enterprise_value"))
    checks = (("pb", "price_to_book"),) if bank else (("ev_ebitda", "enterprise_to_ebitda"), ("ev_sales", "enterprise_to_revenue"), ("pb", "price_to_book"))
    for f, key in checks:
        if out[f] is not None:
            out[f] = multiple(f, out[f], what)
        elif _source_error(m.get(key)):
            raw = m.get(key)
            if f in ("ev_ebitda", "ev_sales") and ev is not None and ev <= 0 and C.num(raw) is not None and raw <= 0:
                label = MULTIPLES[f][0]
                who = f" for {what}" if what else ""
                C.note_blank(f"{label}{who} left blank: enterprise value zero or negative ({raw:,.4g}x)")
            else:
                multiple(f, raw, what)            # blank already: say why
    return out


def _ev_figures(m, ccy, fx, *, bank=False):
    """Enterprise-value figures for one company, currency-consistent.

    Yahoo can supply a mixed or a reporting-currency EV. Both can look plausible.
    Only combine a foreign balance sheet with a quote using independent debt and cash.
    fx: USD per unit, keyed by currency code as quoted (minor units such as GBp included). Amounts returned in USD billions.
    """
    def pos(v):
        v = C.num(v)
        return v if v is not None and v > 0 else None
    q = C.MINOR_UNITS.get(ccy, (ccy,))[0]
    rq = fx.get(ccy)
    if rq and ccy in C.MINOR_UNITS:
        rq = rq / C.MINOR_UNITS[ccy][1]               # market cap and EV are in the major unit (GBP, not pence)
    f = m.get("currency")
    f = C.MINOR_UNITS.get(f, (f,))[0] if f else None
    mc, ev = pos(m.get("market_cap")), m.get("enterprise_value")
    ev = C.num(ev)
    eve, evs, pb = pos(m.get("enterprise_to_ebitda")), pos(m.get("enterprise_to_revenue")), pos(m.get("price_to_book"))
    out = {"mcap_usd": mc * rq / 1e9 if mc and rq else None, "ev_usd": None, "ev_ebitda": None, "ev_sales": None, "pb": None,
           "nd_ebitda": None, "note": None, "ev_q": None}
    if not f or not q:
        out.update(nd_ebitda=None, note="EV and P/B left out: missing trading or reporting currency")
        return out
    if f == q:
        if mc and ev and ev > 0 and eve:
            out["nd_ebitda"] = (ev - mc) / (ev / eve)
        if ccy in C.MINOR_UNITS:
            # bookValue is per ordinary share in major units. Never scale a vendor ratio:
            # it may already have been corrected. Require a price from this same observation.
            price, book = pos(m.get("current_price")), pos(m.get("book_value"))
            pb = price * C.MINOR_UNITS[ccy][1] / book if price and book else None
            if pb is None:
                out["note"] = f"P/B left blank: minor-unit quote ({ccy}) could not be verified against major-unit book equity"
        if ev is not None and ev <= 0:
            eve = evs = None
            out["note"] = ". ".join(filter(None, (out["note"], "EV multiples not meaningful: enterprise value zero or negative")))
        out.update(ev_usd=ev * rq / 1e9 if ev is not None and rq else None, ev_ebitda=eve, ev_sales=evs, pb=pb, ev_q=ev)
        return out
    if bank:
        out["note"] = f"P/B left out: book value is reported in {f}"
        return out
    rf = pos(fx.get(f))
    if not (mc and pos(rq) and rf):
        out["note"] = f"EV and P/B left out: reported in {f}, missing market cap or exchange rate"
        return out
    debt, cash = C.num(m.get("total_debt")), C.num(m.get("total_cash"))
    if debt is None or cash is None or min(debt, cash) < 0:
        out["note"] = f"EV left out: cross-currency listing ({q}/{f}) without separate debt and cash. P/B left out: book value is reported in {f}"
        return out
    nd = debt - cash
    ev_usd = mc * rq + nd * rf
    ebitda, revenue = pos(m.get("ebitda")), pos(m.get("total_revenue"))
    out.update(ev_usd=ev_usd / 1e9, ev_q=ev_usd / rq, nd_ebitda=nd / ebitda if ebitda else None,
               ev_ebitda=ev_usd / rf / ebitda if ev_usd > 0 and ebitda else None,
               ev_sales=ev_usd / rf / revenue if ev_usd > 0 and revenue else None,
               note=f"P/B left out: book value is reported in {f}")
    if ev_usd <= 0:
        out["note"] += ". EV multiples not meaningful: enterprise value zero or negative"
    if not ebitda or not revenue:
        out["note"] += ". Multiples require positive reported EBITDA or sales"
    return out


def comps(symbol="AAPL", peers=None, exclude=None, **_):
    """Manual peers are used as given. Auto peers require business overlap or corroborated industry
    evidence. Being in the same sector alone is insufficient. Exclusions precede metrics and statistics."""
    sym = (C._syms(symbol, 1) or ["AAPL"])[0]
    custom = C._syms(peers, PEERS_MAX)
    reasons = {} if custom else _peer_reasons(sym)
    plist = [s for s in custom if s != sym] if custom else list(reasons)
    drop = set(C._syms(exclude, PEERS_MAX)) - {sym}
    excluded = [p for p in plist if p in drop]
    plist = [p for p in plist if p not in drop]
    syms = [sym] + plist

    # Kept per symbol, and only for symbols Yahoo actually answered: a throttled, partial answer used to be cached whole
    # for an hour, leaving peers on "no data". Missing symbols get one retry now and another on the next view.
    now = time.time()
    met = {}
    with _METRICS_LOCK:
        for s in syms:
            hit = _METRICS.get(s)
            if hit and now - hit[0] < 3600:
                _METRICS.move_to_end(s)
                met[s] = hit[1]
    for attempt in range(2):
        need = [s for s in syms if s not in met]
        if not need:
            break
        try:
            rows = C.api(C.V5, "equity/fundamental/metrics", symbol=",".join(need), provider="yfinance") or []
        except C.CompositeError as e:
            if attempt and not met:
                raise
            if attempt:
                C.partial_from(e, "Yahoo Finance key metrics")
            rows = []
        with _METRICS_LOCK:
            for r in rows:
                if r.get("symbol"):
                    sym_r = r["symbol"]
                    met[sym_r] = r
                    _METRICS[sym_r] = (now, r)
                    _METRICS.move_to_end(sym_r)
                    while len(_METRICS) > _METRICS_MAX:
                        _METRICS.popitem(last=False)
        if not attempt and len(met) < len(syms):
            time.sleep(1.5)                   # Yahoo's client sometimes drops symbols when several requests run at once
    from ..core.series import year_price_returns
    yearly = year_price_returns([s for s in syms if met.get(s, {}).get("price_return_1y") is not None])
    meta = C._meta(syms)
    try:
        prof = C._profiles(syms)
    except C.CompositeError as e:
        C.partial_from(e, "Yahoo Finance company profiles")
        prof = {}
    fx = C._usd_rates({(meta.get(s) or {}).get("currency") for s in syms} | {(met.get(s) or {}).get("currency") for s in syms} - {None})

    def pos(v):
        v = C.num(v)
        return v if v is not None and v > 0 else None
    rows = []
    for s in syms:
        m, q = met.get(s), meta.get(s) or {}
        name = q.get("name") or s
        if not m:
            rows.append({"name": name, "symbol": s, "note": "no data on Yahoo Finance", "_hl": s == sym})
            continue
        bank = bank_or_broker((prof.get(s) or {}).get("industry"))
        ccy = q.get("currency")
        major = C.MINOR_UNITS.get(ccy, (ccy,))[0]
        need_book = ccy in C.MINOR_UNITS and (C.num(m.get("book_value")) or 0) > 0
        need_eps = major != m.get("currency") and (C.num(m.get("forward_pe")) or 0) > 0
        if ccy and (need_book or need_eps) and not m.get("current_price"):
            quote = C._first("equity/price/quote", s, provider="yfinance")
            if quote.get("currency") == ccy:
                m = dict(m, current_price=quote.get("last_price"))
        e = C._ev_parts(m, ccy, fx, s, bank=bank)         # EV rebuilt in one currency (ADRs, dollar reporters listed abroad)
        reporting = m.get("currency")
        if not ccy or not reporting:
            e.update(ev_usd=None, ev_ebitda=None, ev_sales=None, pb=None, nd_ebitda=None,
                     note="EV, leverage and P/B omitted: missing trading or reporting currency")
        nd = e["nd_ebitda"]
        dy = C.num(m.get("dividend_yield"))
        rows.append({
            "name": name, "symbol": s, "currency": ccy, "report_currency": reporting,
            "mcap_usd": e["mcap_usd"], "ev_usd": e["ev_usd"],
            "pe": multiple("pe", m.get("pe_ratio"), s), "fwd_pe": (fpe := e["fwd_pe"]),
            "peg": peg(fpe, m.get("earnings_growth"), s),
            "ev_ebitda": e["ev_ebitda"], "ev_sales": e["ev_sales"], "pb": e["pb"],
            "gross_margin": m.get("gross_margin"), "ebitda_margin": m.get("ebitda_margin"), "op_margin": m.get("operating_margin"), "net_margin": m.get("profit_margin"),
            "rev_growth": m.get("revenue_growth"), "eps_growth": m.get("earnings_growth"), "roe": e["roe"], "nd_ebitda": nd,
            "div_yield": dy / 100 if dy is not None else None,                  # Yahoo now reports the dividend yield in percent
            "beta": m.get("beta"), "ret_1y": yearly.get(s), "_hl": s == sym,
            "note": e["note"],
        })
        if bank:
            rows[-1].update({f: None for f in BANK_BLANK})
            rows[-1]["note"] = "; ".join(x for x in (e["note"], "bank: EV, EBITDA and gross margin " + BANK_NA if is_bank((prof.get(s) or {}).get("industry")) else "broker: EV and EBITDA not meaningful") if x)
    out = {"convention": "Trailing 12-month P/E, EV/sales and EV/EBITDA. Forward P/E is consensus. Amounts in USD billions.",
           "results": rows + peer_stats(rows[1:]), "peers": plist, "auto": not custom,
           "peer_sectors": {s: {"sector": p.get("sector") or "", "industry": p.get("industry") or ""}
                            for s in syms if isinstance(p := prof.get(s), dict) and p}}
    out["peer_reasons"] = {s: reasons[s] for s in plist if s in reasons}
    if custom:
        out["convention"] += " Your own peers."
    else:
        out["convention"] += " Auto peers require business overlap or corroborated industry similarity."
        signals = [reason["signals"] for reason in reasons.values()]
        out["sources"] = [C.src("Yahoo Finance", "company profiles, recommendations, prices and valuation", C.YAHOO_URL)]
        if any("residual" in s for s in signals):
            out["convention"] += " Return similarity uses positive SPY-residual correlation, weekly for different closes."
        if any("filing" in s for s in signals):
            out["sources"].append(C.src("SEC EDGAR", "10-K, 20-F and S-1 mentions", "https://www.sec.gov/edgar/search/"))
            out["convention"] += " A filing mention can indicate a relationship without establishing that the filer is a competitor."
        for row in rows[1:]:
            reason = reasons[row["symbol"]]["reason"]
            row["note"] = "; ".join(filter(None, (row.get("note"), reason)))
    if excluded:
        out["excluded"] = excluded
    return out


NO_PEERS = "No peers found for"
PEER_STATS = (("median", "Peer median"), ("trimmed", "Peer trimmed mean (20%)"), ("mean", "Peer mean"), ("high", "Peer high"),
              ("low", "Peer low"))
TRIM = 0.2                                            # share of the values left out at each end for the trimmed mean


def trimmed_mean(vals, share=TRIM):
    """Mean of sorted vals without floor(share x n) values at each end (the plain mean below five values at 20%)."""
    k = int(len(vals) * share)
    kept = vals[k:len(vals) - k] or vals
    return sum(kept) / len(kept)


def peer_stats(peers):
    """Pinned summary rows over the peers only (never the subject): median, 20% trimmed mean, mean, high and low of
    each COMP_FIELDS column, from its finite values; a column no peer has a value for stays blank. _stat names the
    statistic, so the page can recompute the row when a peer is left out."""
    out = [{"name": label, "symbol": "", "_pin": True, "_stat": stat} for stat, label in PEER_STATS]
    for f in COMP_FIELDS:
        vals = sorted(v for r in peers if (v := C.num(r.get(f))) is not None)
        if not vals:
            continue
        k = len(vals) // 2
        got = {"median": vals[k] if len(vals) % 2 else (vals[k - 1] + vals[k]) / 2, "trimmed": trimmed_mean(vals), "mean": sum(vals) / len(vals),
               "high": vals[-1], "low": vals[0]}
        for row in out:
            row[f] = got[row["_stat"]]
    return out
