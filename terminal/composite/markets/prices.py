"""Yahoo Finance price history, per-symbol SWR cache, FX pairs, and OHLC."""

from __future__ import annotations

import datetime as dt
import json
import re
import threading
import time
import urllib.parse

import composite as C
import day_close
from ..core.cache import REFRESH_SINCE
from ..core.http import FAILURES, note_failure
from ..core.series import UnitCloses, daily_move, unit_factor, verified_unit
from . import cboe

# ---------------------------------------------------------------- price history
class PriceHistory(dict):
    """{symbol: [(iso_date, close), ...]} (closes adjusted for splits only), plus .divs = {symbol: {iso_date: cash
    distribution}} on ex-dates as Yahoo reports them, and .prev_close = {symbol: (iso_date, prev_close)}: the close the last bar's
    change counts from where it is not the bar before; None when the session before has no known close (day_base)."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.divs = {}
        self.prev_close = {}
        self.fronts = {}             # moves(): {"NG=F": "Feb 2027"}, the contract a future's closes are of; None when Yahoo does not say
        self.stale_ts = None
        self.swr_ts = None

    def merge(self, part):
        self.update(part)
        self.divs.update(getattr(part, "divs", {}))
        self.prev_close.update(getattr(part, "prev_close", {}))
        self.fronts.update(getattr(part, "fronts", {}))


def futures_prev_from_chart(payload, last_close=None, last_date=None):
    """(bar_date_iso, prev_close) from Yahoo's single-day v8 chart payload when the live bar matches regularMarketTime.

    On a continuous =F contract roll day, daily history pairs today's rolled contract with yesterday's expiring one.
    When an active session is running, Yahoo's 1d chart meta carries the active contract's true previous settlement
    (`chartPreviousClose`) and its live bar timestamp equals `regularMarketTime`. Closed/holiday settled sessions stamp
    00:00 exchange midnight instead and set `chartPreviousClose` to that settled close, so those return None.
    """
    res = ((payload or {}).get("chart") or {}).get("result") or []
    if not res or not isinstance(res[0], dict):
        return None
    meta = res[0].get("meta") or {}
    ts = res[0].get("timestamp") or []
    bt = C.num(ts[-1]) if ts else None
    mkt_t = C.num(meta.get("regularMarketTime"))
    pc = C.num(meta.get("chartPreviousClose")) or C.num(meta.get("previousClose"))
    px = C.num(meta.get("regularMarketPrice"))
    if bt is None or mkt_t is None or abs(bt - mkt_t) > 120 or pc is None or pc <= 0 or px is None or px <= 0:
        return None
    tzoff = int(C.num(meta.get("gmtoffset")) or 0)
    bar_date = dt.datetime.fromtimestamp(int(bt) + tzoff, dt.timezone.utc).strftime("%Y-%m-%d")
    if last_close is not None and not day_close.same(px, last_close):
        return None
    if last_date is not None and last_date != bar_date:
        return None
    if dt.datetime.fromtimestamp(int(mkt_t) + tzoff, dt.timezone.utc).date().isoformat() != bar_date:
        return None
    return (bar_date, float(pc))


def _fetch_futures_prev(symbols):
    """{symbol: (bar_date_iso, prev_close)} for active futures (=F) so 1D changes survive front-month contract rolls."""
    futs = [s for s in symbols if str(s).upper().endswith("=F")]
    if not futs:
        return {}

    def one(sym):
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?range=1d&interval=1d"
        try:
            payload = C.fetch(url, provider="yahoo_chart", parse="json", timeout=8)
        except C.CompositeError as e:
            C.partial_from(e, f"Yahoo Finance futures settlement ({sym})")
            return sym, None
        day, last = symbols[sym]
        return sym, C.futures_prev_from_chart(payload, last, day)

    with C.cf.ThreadPoolExecutor(max_workers=min(6, len(futs))) as ex:
        return {sym: val for sym, val in ex.map(one, futs) if val is not None}


def missing_before_last(symbol, ser):
    """Whether a day the symbol should have traded lies between its last two bars: a holiday, or a session without a close."""
    if len(ser) < 2 or ser[-1][0] == ser[-2][0]:
        return False
    a, b = dt.date.fromisoformat(ser[-2][0]), dt.date.fromisoformat(ser[-1][0])
    between = [a + dt.timedelta(days=i) for i in range(1, (b - a).days)]
    if is_crypto(symbol):
        return bool(between)
    if C.fx_pair(symbol):                      # currencies stop on two days of the year only
        between = [d for d in between if (d.month, d.day) not in ((12, 25), (1, 1))]
    return any(d.weekday() < 5 for d in between)


_GAP_CHECKED = C.LRUSet()                  # (symbol, day before, last day) whose quote counts from that day before: a holiday lies between


def unknown_day_base(closes, divs=None):
    """{symbol: (last day, None)} for the symbols whose last change would run over a session without a close.

    The data service puts such a close back where it can (day_close). What still has a gap is a holiday when the quote counts from the
    close there is: one request for up to 20 symbols, once per gap. Otherwise, and without an answer, the day's change is not known."""
    gaps = [s for s, ser in closes.items() if missing_before_last(s, ser)]
    ask = [s for s in gaps if not is_crypto(s) and not C.fx_pair(s) and (s, closes[s][-2][0], closes[s][-1][0]) not in _GAP_CHECKED]
    quotes = {}
    for i in range(0, len(ask), 20):
        try:
            quotes.update(C.fetch("https://query1.finance.yahoo.com/v8/finance/spark?symbols=" + urllib.parse.quote(",".join(ask[i:i + 20])) + "&range=1d&interval=1d",
                                  provider="yahoo_chart", parse="json", timeout=8) or {})
        except C.CompositeError as e:
            C.partial_from(e, "Yahoo Finance quotes (previous close)")
    for s in ask:
        (before, base), (last, _) = closes[s][-2], closes[s][-1]
        if day_close.counts_from(s, quotes.get(s), last, closes[s][-1][1], base, ((divs or {}).get(s) or {}).get(last) or 0):
            _GAP_CHECKED.add((s, before, last))
    return {s: (closes[s][-1][0], None) for s in gaps if (s, closes[s][-2][0], closes[s][-1][0]) not in _GAP_CHECKED}


def day_base(ser, prev_close=None):
    """The close the last bar's one-day change counts from: the session before it, else None (never an older one)."""
    if len(ser) < 2:
        return None
    if isinstance(prev_close, (list, tuple)) and len(prev_close) == 2 and str(prev_close[0])[:10] == str(ser[-1][0])[:10]:
        return C.num(prev_close[1]) if (C.num(prev_close[1]) or 0) > 0 else None
    return ser[-2][1]


def day_return(ser, prev_close=None):
    """The last bar's one-day price change as a fraction, or None (day_base)."""
    base, last = day_base(ser, prev_close), C.num(ser[-1][1]) if ser else None
    return daily_move(ser, last, base) if base and last is not None else None


def _gaps_named(out, interval):
    if interval == "1d":
        out.prev_close.update(C.unknown_day_base({s: ser for s, ser in out.items() if s not in out.prev_close}, out.divs))
    return out


def no_day_change(hist, syms):
    """Why some of the symbols show no one-day change, in plain words; None when all have one."""
    pcs, lost, no_month = getattr(hist, "prev_close", {}), {}, no_contract(hist, syms)
    for s in syms:
        ser, pc = hist.get(s) or [], pcs.get(s)
        if len(ser) > 1 and pc and C.day_base(ser, pc) is None:
            lost.setdefault((ser[-1][0], ser[-2][0]), []).append(C.fx_pair_label(s) or s)
    text = [f"No 1D change for {', '.join(names[:6])}{f' and {len(names) - 6} more' if len(names) > 6 else ''}: the close before {last} could not be confirmed (Yahoo Finance's last one is of {before})"
            for (last, before), names in lost.items()] + ([no_month] if no_month else [])
    return "; ".join(text) or None


def _cash_scale(sym, bars):
    """Check Yahoo's unlabelled cash against its quoted annual yield. A forward
    yield can differ from trailing payments, but not by a factor of 100."""
    end, price, unit, _ = bars[-1]
    if not price or price < 0:
        return None
    start = (dt.date.fromisoformat(end) - dt.timedelta(days=365)).isoformat()
    cash = sum(C.num(r.get("dividend")) or 0 for d, _, u, r in bars if d > start and u == unit)
    if cash <= 0:
        return None
    metrics = C._first("equity/fundamental/metrics", sym, provider="yfinance")
    yld = C.num(metrics.get("dividend_yield"))
    if not yld or yld <= 0:
        return None
    # One quarterly payment may be all the requested history contains.
    return verified_unit(None, [k for k in (.01, 1, 100) if .15 <= cash * k / price * 100 / yld <= 3])


def _cboe_bars(symbol, start, interval):
    try:
        return cboe.bars(symbol, start, interval)
    except C.CompositeError as e:
        C.partial_from(e, f"Cboe {symbol.lstrip('^')}")
        return []


def _fetch_history(symbols, start, interval, _retry=True):
    own = [s for s in symbols if cboe.held(s)]
    if own:
        rest = [s for s in symbols if s not in own]
        out = C.PriceHistory({s: [(b[0], b[4]) for b in _cboe_bars(s, start, interval)] for s in own})
        if rest:
            out.merge(C._fetch_history(rest, start, interval, _retry))
        return out
    try:
        rows = C.api(C.V5, "equity/price/historical", _timeout=25, symbol=",".join(symbols), provider="yfinance", start_date=start, interval=interval)
    except C.CompositeError:
        rows = None
    if not rows and _retry:
        # Yahoo sometimes answers a multi-ticker request with nothing (throttling, or one bad ticker): go one by one.
        if len(symbols) == 1:
            time.sleep(0.8)
            return _gaps_named(C._fetch_history(symbols, start, interval, _retry=False), interval)
        out = C.PriceHistory()
        with C.cf.ThreadPoolExecutor(max_workers=4) as ex:
            for part in ex.map(lambda s: C._fetch_history([s], start, interval, _retry=False), symbols):
                out.merge(part)
        return _gaps_named(out, interval)
    out = C.PriceHistory({s: [] for s in symbols})
    single = symbols[0] if len(symbols) == 1 else None
    grouped = {s: [] for s in symbols}
    for r in rows or []:
        sym = r.get("symbol") or single
        c = C.num(r.get("close"))
        d = str(r.get("date") or "")[:10]
        if sym in grouped and c is not None and len(d) == 10:
            grouped[sym].append((d, c, r.get("quote_ccy") or r.get("currency"), r))
    for sym, bars in grouped.items():
        if not bars:
            continue
        bars.sort(key=lambda b: b[0])
        target = bars[-1][2]
        if target:
            out[sym] = UnitCloses()
        risky = target in C.MINOR_UNITS or sym.endswith((".L", ".JO", ".TA"))
        infer = risky and any(r.get("dividend") and not (r.get("div_ccy") or r.get("dividend_currency"))
                              for _, _, _, r in bars)
        implied = _cash_scale(sym, bars) if infer else None
        for d, c, unit, r in bars:
            scale = unit_factor(unit, target) if unit or target else 1
            if scale is None:
                C.note_blank(f"{sym}: unit unknown, price change cannot be computed")
                out[sym] = []
                out.divs.pop(sym, None)
                break
            out[sym].append((d, c * scale))
            div = C.num(r.get("dividend"))
            if div and div > 0:
                cash = r.get("div_ccy") or r.get("dividend_currency")
                factor = unit_factor(cash, target) if cash else implied if risky else scale
                if factor is None or (not cash and div * factor > c * scale * .25):
                    C.note_blank(f"{sym} {d}: total return unavailable, cash distribution unit unknown or mismatched")
                    out.divs.setdefault(sym, {})[d] = None
                else:
                    out.divs.setdefault(sym, {})[d] = div * factor
        prices = out[sym]
        # A single crash is not evidence of a unit change. Two reciprocal jumps
        # around the same close invalidate the unlabelled series, never rescale it.
        if not target and any(a > 0 and b > 0 and .8 < c/a < 1.2 and
                              (.008 < b/a < .012 or 80 < b/a < 120)
                              for (_, a), (_, b), (_, c) in zip(prices, prices[1:], prices[2:])):
            C.note_blank(f"{sym}: alternating 100-fold price jumps, unit unknown")
            out[sym] = []
            out.divs.pop(sym, None)
    missing = [s for s, v in out.items() if not v]
    if _retry and len(symbols) > 1 and missing and len(missing) < len(symbols):
        # a multi-symbol answer without some symbols: ask for those alone (otherwise they show "no data" for 5 minutes)
        with C.cf.ThreadPoolExecutor(max_workers=4) as ex:
            for part in ex.map(lambda s: C._fetch_history([s], start, interval, _retry=False), missing[:20]):
                out.update({k: v for k, v in part.items() if v})
                out.divs.update(getattr(part, "divs", {}))
                out.prev_close.update(getattr(part, "prev_close", {}))
    if interval == "1d":
        need_pc = [s for s in out if out[s] and s.upper().endswith("=F") and s not in out.prev_close]
        if need_pc:
            out.prev_close.update(C._fetch_futures_prev({s: out[s][-1] for s in need_pc}))
    return _gaps_named(out, interval) if _retry else out


HIST_CACHE_VERSION = 4
HIST_TTL = 300

HIST_STALE_TTL = 24 * 3600

PARTIAL_TTL = 30

_HIST_REVALIDATING = C.LRUSet()            # (symbol, interval) being refreshed in the background (bounded)


def _sym_hist_path(sym):
    prefix = "h1d-ny17" if C.fx_pair(sym) else "h1d"          # FX copies saved before 2026-11-22 hold opening rates as closes
    return C.CACHE_DIR / f"{C.disk_name(prefix, sym)}.json"


def _sym_hist_load(sym, interval):
    with C._guard:
        hit = C._cache.get(("hsym", sym, interval))
    if hit is not None:
        return hit[1] if hit[1].get("v") == HIST_CACHE_VERSION else None
    if interval != "1d":
        return None
    try:
        saved = json.loads(C._sym_hist_path(sym).read_text(encoding="utf-8"))
        if isinstance(saved, dict) and saved.get("v") == HIST_CACHE_VERSION and saved.get("rows") and saved.get("start") and saved.get("t"):
            with C._guard:
                C._cache[("hsym", sym, interval)] = (C._mono(saved["t"]), saved)
            return saved
    except (OSError, ValueError, TypeError):
        pass
    return None


def _sym_hist_pc(sym, interval):
    entry = C._sym_hist_load(sym, interval)
    pc = entry.get("pc") if isinstance(entry, dict) else None
    if isinstance(pc, (list, tuple)) and len(pc) == 2:
        return (str(pc[0])[:10], C.num(pc[1]))
    return None


_HIST_LOCKS: dict[str, threading.Lock] = {}


def _hist_lock(sym):
    with C._guard:
        lk = _HIST_LOCKS.get(sym)
        if lk is None:
            lk = _HIST_LOCKS[sym] = threading.Lock()
        return lk


def _sym_hist_save(sym, interval, start_iso, rows, divs, now=None, prev_close=None):
    """Only stitch a prefix when the overlap confirms the same split and price basis."""
    if not rows or None in (divs or {}).values():
        return
    ts = time.time() if now is None else float(now)
    with C._hist_lock(sym):
        old = C._sym_hist_load(sym, interval)
        if old and old.get("rows") and old.get("start") and old["start"] < start_iso:
            prior = dict(old["rows"])
            overlap = [(v, prior[d]) for d, v in rows if d in prior][:5]
            if not overlap or any(not prev or abs(v / prev - 1) > .0100000001 for v, prev in overlap):
                old = None
        if old and old["start"] < start_iso:
            merged_rows = [[p[0], float(p[1])] for p in old["rows"] if p[0] < start_iso] + [[d, float(v)] for d, v in rows]
            merged_divs = {d: float(v) for d, v in (old.get("divs") or {}).items() if d < start_iso}
            merged_divs.update({d: float(v) for d, v in (divs or {}).items()})
            merged_start = old["start"]
        else:
            merged_rows = [[d, float(v)] for d, v in rows]
            merged_divs = {d: float(v) for d, v in (divs or {}).items()}
            merged_start = start_iso
        pc_entry = None
        if isinstance(prev_close, (list, tuple)) and len(prev_close) == 2 and prev_close[0] == merged_rows[-1][0]:
            pc_entry = [str(prev_close[0])[:10], C.num(prev_close[1])]
        entry = {"v": HIST_CACHE_VERSION, "units_checked": isinstance(rows, UnitCloses), "t": ts, "start": merged_start, "rows": merged_rows, "divs": merged_divs}
        if pc_entry is not None:
            entry["pc"] = pc_entry
        with C._guard:
            C._cache[("hsym", sym, interval)] = (C._mono(ts), entry)
        if interval == "1d":
            C._write_json(C._sym_hist_path(sym), entry)


def _sym_hist_get(sym, start_iso, interval, now=None):
    """Returns (state, ts, rows, divs, cached_start) where state is fresh | stale | expired | miss."""
    entry = C._sym_hist_load(sym, interval)
    if not entry or not entry.get("rows") or not entry.get("start") or entry["start"] > start_iso:
        return "miss", None, None, None, None
    rows = [(p[0], float(p[1])) for p in entry["rows"] if p[0] >= start_iso]
    if not rows:
        return "miss", None, None, None, None
    if entry.get("units_checked"):
        rows = UnitCloses(rows)
    divs = {d: float(v) for d, v in (entry.get("divs") or {}).items() if d >= start_iso}
    ts = float(entry["t"])
    age = (time.time() if now is None else float(now)) - ts
    state = "fresh" if age <= C.HIST_TTL else "stale" if age <= C.HIST_STALE_TTL else "expired"
    return state, ts, rows, divs, entry["start"]


def _bg_refresh_history(syms, start_iso, interval):
    with C._guard:
        todo = [s for s in syms if (s, interval) not in C._HIST_REVALIDATING]
        for s in todo:
            C._HIST_REVALIDATING.add((s, interval))
    if not todo:
        return

    def worker():
        try:
            chunks = [todo[i:i + 20] for i in range(0, len(todo), 20)]
            with C.cf.ThreadPoolExecutor(max_workers=2) as ex:
                for part in ex.map(lambda ch: C._fetch_history(ch, start_iso, interval), chunks):
                    divs = getattr(part, "divs", {})
                    fpc = getattr(part, "prev_close", {})
                    for s, rows in (part or {}).items():
                        if rows:
                            C._sym_hist_save(s, interval, start_iso, rows, divs.get(s), prev_close=fpc.get(s))
        except Exception as e:  # noqa: BLE001
            import sys
            try:
                from redact import redact
                msg = redact(str(e))
            except Exception:  # noqa: BLE001
                msg = type(e).__name__
            print(f"[prices] bg refresh failed: {msg}", file=sys.stderr)
        finally:
            with C._guard:
                for s in todo:
                    C._HIST_REVALIDATING.discard((s, interval))

    C.background(worker)


def history(symbols, start: dt.date, interval="1d"):
    """{symbol: [(iso_date, close), ...]} for the given symbols since `start` (per-symbol cache + SWR, W4)."""
    symbols = list(dict.fromkeys(s.strip() for s in symbols if s and s.strip()))
    if not symbols:
        raise C.CompositeError("No symbols given.")
    start_iso = start.isoformat()
    key = ("hist", tuple(sorted(symbols)), start_iso, interval)

    def run():
        out = C.PriceHistory({s: [] for s in symbols})
        need, stale_syms, fallback = [], [], {}
        swr_times, fallback_times = [], []
        bg_start = start_iso
        for s in symbols:
            st, ts, rows, divs, cstart = C._sym_hist_get(s, start_iso, interval)
            if REFRESH_SINCE.get() is not None and st in ("fresh", "stale"):
                st = "expired"  # fetch synchronously, keeping the prior close as a labelled failure fallback
            if st == "fresh":
                out[s] = rows
                if divs:
                    out.divs[s] = divs
                pc = C._sym_hist_pc(s, interval)
                if pc and pc[0] == rows[-1][0]:
                    out.prev_close[s] = pc
            elif st == "stale":
                out[s] = rows
                if divs:
                    out.divs[s] = divs
                pc = C._sym_hist_pc(s, interval)
                if pc and pc[0] == rows[-1][0]:
                    out.prev_close[s] = pc
                stale_syms.append(s)
                swr_times.append(ts)
                if cstart and cstart < bg_start:
                    bg_start = cstart
            else:
                need.append(s)
                if st == "expired":
                    fallback[s] = (ts, rows, divs, C._sym_hist_pc(s, interval))
        if stale_syms:
            C._bg_refresh_history(stale_syms, bg_start, interval)
        if need:
            chunks = [need[i:i + 20] for i in range(0, len(need), 20)]
            fetched = C.PriceHistory()
            with C.cf.ThreadPoolExecutor(max_workers=3) as ex:
                for part in ex.map(lambda ch: C._fetch_history(ch, start_iso, interval), chunks):
                    fetched.merge(part)
            fdivs = getattr(fetched, "divs", {})
            fpc = getattr(fetched, "prev_close", {})
            for s in need:
                rows = fetched.get(s) or []
                if rows:
                    out[s] = rows
                    if fdivs.get(s):
                        out.divs[s] = fdivs[s]
                    C._sym_hist_save(s, interval, start_iso, rows, fdivs.get(s), prev_close=fpc.get(s))
                    pc = C._sym_hist_pc(s, interval) or fpc.get(s)
                    if pc and pc[0] == rows[-1][0]:
                        out.prev_close[s] = pc
                elif s in fallback:
                    ts, fb_rows, fb_divs, fb_pc = fallback[s]
                    out[s] = fb_rows
                    if fb_divs:
                        out.divs[s] = fb_divs
                    if fb_pc and fb_pc[0] == fb_rows[-1][0]:
                        out.prev_close[s] = fb_pc
                    fallback_times.append(ts)
        thin = sum(1 for s in symbols if out.get(s)) * 2 < len(symbols)
        unasked = "refused" in (FAILURES.get() or ()) and any(not out.get(s) for s in need)
        if thin and unasked:                 # our own data service took no question, as while it starts: Yahoo is not to blame
            raise note_failure(C.CompositeError("The data service did not answer, so these prices could not be asked for.", kind="upstream"), "refused")
        if not any(out.values()):            # not cached: Yahoo answering nothing is usually momentary
            raise C.CompositeError("Yahoo Finance returned no prices just now (it may be throttling or restarting). Press reload in a minute.")
        if fallback_times:
            out.stale_ts = min(fallback_times)
        if swr_times:
            out.swr_ts = min(swr_times)
        # stale-while-revalidate or >50% empty: re-check bundle after PARTIAL_TTL (30 s) so background refresh lands.
        # Only the throttled case is reported (missing names the symbols); the SWR one already says "refreshing".
        out.partial = bool(stale_syms) or thin or unasked or any(None in ds.values() for ds in out.divs.values())
        out.missing = [f"Yahoo Finance prices for {s}" for s in symbols if not out.get(s)] if thin else []
        return out

    # more than half the symbols empty (throttling) or SWR: kept 30 s, not 5 minutes, so a retry/refresh lands cleanly
    out = C.cached_complete(key, C.HIST_TTL, run, C.PARTIAL_TTL)
    if getattr(out, "stale_ts", None):
        C._note_stale_ts(out.stale_ts)
    if getattr(out, "swr_ts", None):
        C._note_swr_ts(out.swr_ts)
    return out


def _own_key(sym):
    return sym + "@contract"


def _own_save(sym, start_iso, front):
    """A future's own contract is kept apart from the continuous history, and never joined to an earlier copy: that can be another contract."""
    entry = {"v": HIST_CACHE_VERSION, "t": time.time(), "start": start_iso, "rows": [[d, float(v)] for d, v in front.closes if d >= start_iso], "divs": {},
             "contract": front.contract, "month": front.month}
    if entry["rows"]:
        with C._guard:
            C._cache[("hsym", _own_key(sym), "1d")] = (C._mono(entry["t"]), entry)
        C._write_json(C._sym_hist_path(_own_key(sym)), entry)
    return entry


def _own_contracts(syms, start_iso):
    """PriceHistory of futures, each by the closes of the contract at the front now (contracts.py). Kept and refreshed like history()."""
    from . import contracts
    out, need, late = C.PriceHistory({s: [] for s in syms}), [], []
    kept = {s: C._sym_hist_load(_own_key(s), "1d") or {} for s in syms}
    known = {s: k.get("contract") for s, k in kept.items()}

    def take(s, entry):
        out[s] = [(d, float(v)) for d, v in entry["rows"] if d >= start_iso]
        out.fronts[s] = entry.get("month")

    for s in syms:
        entry = kept[s]
        age = time.time() - entry["t"] if entry.get("rows") and entry.get("start", "9") <= start_iso else None
        if age is not None and age <= (C.HIST_TTL if REFRESH_SINCE.get() is None else 0):
            take(s, entry)
        elif age is not None and age <= C.HIST_STALE_TTL and REFRESH_SINCE.get() is None:
            take(s, entry)
            late.append(s)
            out.swr_ts = min(entry["t"], out.swr_ts or entry["t"])
        else:
            need.append(s)
    if late:
        with C._guard:
            todo = [s for s in late if (_own_key(s), "1d") not in C._HIST_REVALIDATING]
            for s in todo:
                C._HIST_REVALIDATING.add((_own_key(s), "1d"))

        def again():
            try:
                for s, f in contracts.read(todo, known=known).items():
                    _own_save(s, start_iso, f)
            except C.CompositeError:                # lt-allow: the kept copy stands and says its age; the next request asks again
                pass
            finally:
                with C._guard:
                    for s in todo:
                        C._HIST_REVALIDATING.discard((_own_key(s), "1d"))
        if todo:
            C.background(again)
    if need:
        try:
            got = contracts.read(need, known=known)
        except C.CompositeError as e:
            if not any(kept[s].get("rows") for s in need):
                raise
            C.partial_from(e, "Yahoo Finance futures")
            got = {}
        for s in need:
            if s in got:
                take(s, _own_save(s, start_iso, got[s]))
            elif kept[s].get("rows") and kept[s]["start"] <= start_iso:
                take(s, kept[s])
                out.stale_ts = min(kept[s]["t"], out.stale_ts or kept[s]["t"])
    if out.stale_ts:
        C._note_stale_ts(out.stale_ts)
    if out.swr_ts:
        C._note_swr_ts(out.swr_ts)
    out.partial = bool(late)
    return out


def moves(symbols, start: dt.date):
    """history() for figures of change: a future comes by the closes of one dated contract, the one at the front now, so that no change
    runs from one contract to the next. .fronts names the contract. Daily, two years at most; a longer picture of a future is a picture
    of the front month's price (history), not of a move."""
    from . import contracts
    symbols = list(dict.fromkeys(s.strip() for s in symbols if s and s.strip()))
    futures = [s for s in symbols if contracts.is_future(s)]
    if not futures:
        return C.history(symbols, start)
    rest, failed = [s for s in symbols if s not in futures], None
    out = C.PriceHistory({s: [] for s in symbols})
    out.partial, out.missing = False, []

    def own():
        try:
            return _own_contracts(futures, start.isoformat())
        except C.CompositeError as e:
            return e
    with C.cf.ThreadPoolExecutor(max_workers=1) as ex:
        job = ex.submit(own)
        if rest:
            try:
                got = C.history(rest, start)
                out.merge(got)
                out.partial, out.missing = bool(getattr(got, "partial", False)), list(getattr(got, "missing", []))
            except C.CompositeError as e:
                failed = e
        mine = job.result()
    if isinstance(mine, C.CompositeError):
        if failed or not rest:
            raise failed or mine
        C.partial_from(mine, "Yahoo Finance futures")
        out.partial = True
        out.fronts.update(dict.fromkeys(futures))
        return out
    if failed and not any(mine.values()):
        raise failed
    if failed:
        C.partial_from(failed, "Yahoo Finance prices")
    out.merge(mine)
    out.partial = out.partial or mine.partial or bool(failed)
    return out


def no_contract(hist, syms):
    """Why some futures show no change at all, in plain words; None when every one has its contract."""
    lost = [s for s in syms if hist.get(s) and s in getattr(hist, "fronts", {}) and not hist.fronts[s]]
    return f"No changes for {', '.join(lost)}: Yahoo Finance's price fits none of its delivery months, and a change from one contract to another is not a price move" if lost else None


PRICE_ONLY = {"000001.SS", "FTSEMIB.MI", "OBX.OL"}          # indices that Yahoo lists without a caret

# Gross total return indices already reinvest dividends in their published levels.
INDEX_BASIS = {
    "^GDAXI": "gross_tr", "^BVSP": "gross_tr", "OBX.OL": "gross_tr", "^TA125.TA": "gross_tr",
    "^NDX": "price", "^DJI": "price", "^IXIC": "price", "^RUT": "price", "^MID": "price",
    "^SP500TR": "gross_tr", "^SPX": "price", "^OEX": "price", "^SP600": "price", "^RUI": "price", "^RUA": "price",
    "^OMXC25": "price", "^OMXH25": "price",
    "^GSPC": "price", "^GSPTSE": "price", "^MXX": "price", "^STOXX50E": "price",
    "^FTSE": "price", "^FCHI": "price", "^IBEX": "price", "FTSEMIB.MI": "price",
    "^SSMI": "price", "^AEX": "price", "^OMX": "price", "^N225": "price", "^HSI": "price",
    "000001.SS": "price", "^KS11": "price", "^TWII": "price", "^BSESN": "price",
    "^AXJO": "price", "^STI": "price",
}


def is_crypto(symbol) -> bool:
    return str(symbol or "").upper().endswith(("-USD", "-USDT", "-EUR", "-GBP", "-BTC"))


def is_security(symbol) -> bool:
    """A stock or fund: holders receive cash distributions on top of its quoted level, so it has a total return.
    Indices (INDEX_BASIS says which levels reinvest dividends), futures (=F), currencies (=X), coins, the dollar
    index (DX-Y.NYB) and sovereign yields (YIELD:US10Y) have none."""
    s = str(symbol or "").upper()
    return bool(s) and not (s.startswith(("^", "YIELD:")) or s.endswith(("=F", "=X", ".NYB")) or is_crypto(s) or s in PRICE_ONLY)


def returns_basis(symbols) -> str:
    """Reinvest distributions only for all-security views. Otherwise compare published levels as supplied."""
    syms = [s.upper() for s in symbols if s]
    if syms and all(C.is_security(s) for s in syms):
        return "total"
    bases = {INDEX_BASIS.get(s, "price") for s in syms if not C.is_yield(s)}
    if "gross_tr" in bases:
        return "mixed" if "price" in bases else "gross_tr"
    return "price"


CONVENTION = {"total": "Total return", "price": "Price return", "gross_tr": "Gross total return", "mixed": "Mixed return bases"}

CONVENTION_SHORT = {
    "total": "Total return (distributions reinvested)", "price": "Price return (distributions not included)",
    "gross_tr": "Gross total return (dividends reinvested)",
    "mixed": "Mixed bases: Price return vs gross total return (dividends reinvested)",
}

# Yahoo symbols whose price is a yield in percent (CBOE Treasury yield indices): changes are shown in basis points.
YIELD_SYMBOLS = {"^IRX", "^FVX", "^TNX", "^TYX"}


def is_yield(symbol) -> bool:
    # Public FRED CSV carries no metadata. Only named percentage-rate families qualify.
    s = str(symbol or "").upper()
    return s in YIELD_SYMBOLS or s.startswith("YIELD:") or bool(re.fullmatch(
        r"FRED:(?:D?GS(?:[12346]MO|1|2|3|5|7|10|20|30)|DFII(?:5|7|10|20|30)|"
        r"IRLTLT01[A-Z]{2}M156N|DFF|FEDFUNDS|EFFR|SOFR|MORTGAGE(?:15|30)US|T10Y2Y|T10Y3M)", s))


# FX. Yahoo quotes "JPY=X" as USD/JPY (yen per dollar: up = yen weaker) and "EURUSD=X" as EUR/USD (up = euro stronger).
def fx_pair(symbol):
    """'JPY=X' -> ('USD', 'JPY'); 'EURUSD=X' -> ('EUR', 'USD'); anything else -> None."""
    s = str(symbol or "").upper()
    m = re.fullmatch(r"([A-Z]{3})=X", s)
    if m:
        return ("USD", m.group(1))
    m = re.fullmatch(r"([A-Z]{3})([A-Z]{3})=X", s)
    return (m.group(1), m.group(2)) if m else None


def fx_pair_label(symbol):
    p = C.fx_pair(symbol)
    return f"{p[0]}/{p[1]}" if p else None


def _opt_num(v):
    return C.num(v)


def _invert(series):
    """A USD/XXX series as the value of XXX in dollars (same dates), so that up = currency stronger."""
    return [(d, 1.0 / x) for d, c in series if (x := C.num(c)) is not None and x > 0]


def _usd_rates(currencies):
    """{currency: USD per unit} for the currencies given (minor units such as GBp handled)."""
    out, need = {"USD": 1.0}, {}
    for c in currencies:
        if not c or c in out:
            continue
        major, mult = C.MINOR_UNITS.get(c, (c.upper(), 1.0))
        if major == "USD":
            out[c] = mult
        else:
            need[c] = (major, mult)
    if need:
        from risk import QUOTED_IN_USD
        pairs = {m: m + ("USD=X" if m in QUOTED_IN_USD else "=X") for m, _ in need.values()}
        today = C._today()
        start = today - dt.timedelta(days=14)
        hist = C._safe(C.history, sorted(pairs.values()), start, missing="FX rates (Yahoo Finance)") or {}
        for c, (major, mult) in need.items():
            valid = [(d, v) for d, raw in hist.get(pairs[major]) or []
                     if start.isoformat() <= d <= today.isoformat() and (v := C.num(raw)) and v > 0]
            if valid:
                quote = max(valid)[1]
                out[c] = mult * (quote if major in QUOTED_IN_USD else 1 / quote)
            else:
                C.note_blank(f"No exchange rate for {c} in the last 14 days")
    return out


# ---------------------------------------------------------------- chart
def _ohlc(symbol, start, interval):
    """[[date, open, high, low, close, volume, distribution], ...] from Yahoo, kept 5 minutes (distribution: the cash
    distribution with that ex-date, None on other days)."""
    if cboe.held(symbol):
        return [[*b, None, None] for b in cboe.bars(symbol, start, interval)]

    def run():
        rows = None
        for attempt in range(2):
            try:
                rows = C.api(C.V5, "equity/price/historical", symbol=symbol, provider="yfinance", start_date=start, interval=interval)
            except C.CompositeError:
                rows = None
            if rows:
                break
            time.sleep(0.8)
        out = []
        for r in rows or []:
            d = str(r.get("date") or "")[:10]
            c = _opt_num(r.get("close"))
            if len(d) == 10 and c is not None:
                div = _opt_num(r.get("dividend"))
                out.append([d, _opt_num(r.get("open")), _opt_num(r.get("high")), _opt_num(r.get("low")), c, _opt_num(r.get("volume")),
                             div if div is not None and div > 0 else None])
        out.sort(key=lambda x: x[0])
        if not out:
            raise C.CompositeError(f"Yahoo Finance has no price history for {symbol}. Non-U.S. listings need their exchange suffix (7203.T, SHEL.L, RHM.DE).")
        return out
    return C.cached(("ohlc", symbol, start, interval), 300, run)
