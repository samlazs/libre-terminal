"""Options analytics from the Yahoo chain (Stage 3 10a).

/x/gex_strike: net gamma exposure by strike. Stated dealer convention: dealers long the calls and short the puts open
(call gamma counts +, put gamma -). Gamma from Black-Scholes with Yahoo's implied volatility per contract, no rates or
dividends, actual time from quote to AM or PM settlement / 365 days. GEX per strike = (call OI x gamma - put OI x
gamma) x 100 shares x spot^2 x 1%: the dollar change in dealer delta for a 1% move, in $ millions. Strikes within 25% of
spot; contracts with an implied volatility outside 1%-300% are left out. Expiry: the nearest monthly (third Friday) by
default, or every expiry within 60 days. Max Pain (the nearest expiry shown): the strike where options open would pay
their holders least at expiry.
/x/vol_cone: realised-volatility cone, close-to-close log returns annualised x sqrt(252), windows of 10/21/42/63/126
trading days; for each window the min, 25th, median, 75th percentile and max over the last year of daily rolling values,
and today's value; the ATM implied-volatility term structure (average of call and put IV at the strike nearest spot,
per expiry, days to expiry converted to trading days x 252/365) on top.
"""

import datetime as dt
import math
import re
from collections import Counter
from zoneinfo import ZoneInfo

from columns import UNITS
import composite as C
from composite.core.comparison import as_percent

EXPIRY_OPTIONS = [{"label": "Nearest monthly", "value": "monthly"}, {"label": "All expiries within 60 days", "value": "60d"}]
WINDOWS = [10, 21, 42, 63, 126]
YAHOO = C.src("Yahoo Finance", "option chain (open interest, implied volatility per contract) and daily closes", "https://finance.yahoo.com/")
CBOE = C.src("Cboe", "option chain (open interest, implied volatility per contract)", "https://www.cboe.com/")
NASDAQ = C.src("Nasdaq", "option chain open interest", "https://www.nasdaq.com/")
_INDEX_ROOTS = {"SPX", "SPXW", "GSPC", "NDX", "NDXP", "RUT", "RUTW", "VIX", "VIXW", "XSP", "OEX", "DJX"}


def _unpack_chain(res):
    if isinstance(res, tuple):
        return res if len(res) == 3 else (*res, "")
    return res, "yahoo", ""


def _session_note(headers):
    note = str(headers.get("x-terminal-fallback") or "")
    if " - Spot AH." in note:
        return note.split(". ", 1)[0].replace(" - Spot AH", " · Spot AH")
    return ""


def _chain(sym):
    def _yf():
        hdrs = {}
        rows = C.api(C.V5, "derivatives/options/chains", provider="yfinance", symbol=sym, _timeout=60, _headers_out=hdrs) or []
        if not rows:
            raise C.CompositeError(f"Yahoo Finance has no option chain for {sym}.")
        return rows, "yahoo", _session_note(hdrs)

    def run():
        hdrs = {}
        try:
            rows = C.api(C.V5, "derivatives/options/chains", provider="cboe", symbol=sym, _timeout=60, _headers_out=hdrs) or []
            if rows:
                prov = "yahoo_sub" if "yahoo" in str(hdrs.get("x-terminal-source") or "").lower() else "cboe"
                # The substitute feed reports its spot quote time in the fallback header.
                if prov == "yahoo_sub":
                    match = re.search(r"Yahoo (\d{4}-\d\d-\d\d \d\d:\d\d) ET", hdrs.get("x-terminal-fallback") or "")
                    if match:
                        rows = [dict(r, quoted_at=r.get("quoted_at") or match[1]) for r in rows]
                return rows, prov, _session_note(hdrs)
            return _yf()
        except C.CompositeError:
            return _yf()
    return C.cached(("options_chain", sym), 900, run)


def _occ_root(symbol):
    return symbol.upper().lstrip("^").replace("-", "").replace(".", "")


def _standard_root(row, sym, exp, k, side):
    """Require a standard deliverable and an OCC series consistent with the advertised contract."""
    root = _occ_root(sym)
    if root == "GSPC":
        root = "SPX"
    underlying = _occ_root(str(row.get("underlying_symbol") or sym))
    if root not in _INDEX_ROOTS and underlying != root:
        return None
    for size in (row.get("contract_size"), row.get("multiplier")):
        if size is not None and str(size).upper() not in ("REGULAR", "STANDARD") and C.num(size) != 100:
            return None
    code = str(row.get("contract_symbol") or "").strip().upper()
    if not code:
        return root
    suffix = exp[2:].replace("-", "") + side[0].upper() + f"{round(k * 1000):08d}"
    actual = _occ_root(code[:-15].strip())
    if not code.endswith(suffix):
        return None
    if actual == root or (root, actual) in {("SPX", "SPXW"), ("NDX", "NDXP"), ("RUT", "RUTW"), ("VIX", "VIXW")}:
        return actual
    return None


def _oi_key(r):
    return r["expiration"], r["strike"], r["type"]


def _nasdaq_oi(sym):
    def run():
        rows = C.api(C.V5, "derivatives/options/chains", provider="nasdaq", symbol=sym, _timeout=45) or []
        out = {}
        for r in _rows(rows, "nasdaq", sym):
            key = _oi_key(r)
            value = (r["oi"], r["oi_date"]) if r["oi_date"] else r["oi"]
            # Conflicting duplicates are ambiguous regardless of their order in the response.
            out[key] = value if key not in out or out[key] == value else None
        return out
    return C.cached(("nasdaq_oi", sym), 900, run)


def _fill_oi(rows, oi_map):
    filled = 0
    for r in rows:
        if r["oi"] > 0:
            continue
        value = oi_map.get(_oi_key(r))
        if isinstance(value, tuple):
            value, vintage = value
            if r["oi_date"] and vintage != r["oi_date"]:
                continue
        if value and value > 0 and math.isfinite(value):
            r["oi"] = value
            filled += 1
    return filled


def pick_expiries(expiries, mode, today):
    """Sorted ISO expiries -> those used: the nearest monthly (third Friday; Thursday when that Friday is a holiday) or all within 60 days."""
    future = sorted(e for e in set(expiries) if e >= today.isoformat())
    if mode == "60d":
        return [e for e in future if (dt.date.fromisoformat(e) - today).days <= 60]
    listed = set(future)
    months = [e for e in future if third_friday_week(e, listed)]
    return months[:1] or future[:1]


def third_friday_week(iso, listed=None):
    """A third-Friday expiry, or the Thursday before it when that Friday is a holiday (not among `listed`)."""
    d = dt.date.fromisoformat(iso)
    fri = d + dt.timedelta(days=(4 - d.weekday()) % 7) if d.weekday() <= 4 else None
    if not fri or not 15 <= fri.day <= 21 or d.weekday() not in (3, 4):
        return False
    if d.weekday() == 4:
        return True
    return (fri - d).days == 1 and (listed is None or fri.isoformat() not in listed)


def bs_gamma(spot, strike, years, sigma):
    if spot <= 0 or strike <= 0 or years <= 0 or sigma <= 0:
        return 0.0
    st = sigma * math.sqrt(years)
    d1 = (math.log(spot / strike) + 0.5 * sigma * sigma * years) / st
    return math.exp(-0.5 * d1 * d1) / math.sqrt(2 * math.pi) / (spot * st)


def max_pain(rows):
    """Strike (among those listed) where calls and puts open would pay their holders least at expiry."""
    strikes = sorted({r["strike"] for r in rows})
    best = None
    for k in strikes:
        pay = sum(r["oi"] * (max(0.0, k - r["strike"]) if r["type"] == "call" else max(0.0, r["strike"] - k)) for r in rows)
        if best is None or pay < best[1]:
            best = (k, pay)
    return best[0] if best else None


def _latest_time(rows, field):
    from option_math import quote_time_et

    latest, stamp = None, None
    for value in dict.fromkeys(r[field] for r in rows if r[field]):
        if not C.newest_date([value]) or len(value) < 10:
            continue
        try:
            instant = quote_time_et(value)
        except (ValueError, OverflowError):
            continue
        if latest is None or instant > latest:
            latest, stamp = instant, value
    return stamp


def _live_rows(rows, quoted_at):
    """Price each series once and remove settled contracts before computing any chain statistics."""
    from option_math import years_to_expiry

    # A historical date without a clock denotes that session's close.
    if isinstance(quoted_at, str):
        quoted_at = quoted_at.strip()
        if len(quoted_at) == 10:
            quoted_at = dt.date.fromisoformat(quoted_at)
    if isinstance(quoted_at, dt.date) and not isinstance(quoted_at, dt.datetime):
        quoted_at = dt.datetime.combine(quoted_at, dt.time(16))
    years = {}
    for r in rows:
        key = r["expiration"], r.get("root", "")
        if key not in years:
            years[key] = years_to_expiry(dt.date.fromisoformat(key[0]), key[1], quoted_at)
        if years[key] > 0:
            yield dict(r, years=years[key])


def gex_by_strike(rows, spot, today=None):
    """Net $ millions per 1% move. Pass a quote instant or rows timed by _live_rows."""
    out = {}
    if today is not None:
        rows = _live_rows(rows, today)
    for r in rows:
        if not r["oi"] or not (0.01 <= (r["iv"] or 0) <= 3.0) or abs(r["strike"] / spot - 1) > 0.25:
            continue
        g = bs_gamma(spot, r["strike"], r["years"], r["iv"])
        sign = 1 if r["type"] == "call" else -1
        out[r["strike"]] = out.get(r["strike"], 0.0) + sign * r["oi"] * g * 100 * spot * spot * 0.01 / 1e6
    return dict(sorted(out.items()))


def _oi_date(value):
    import pandas as pd
    from option_math import quote_time_et

    try:
        if not value:
            return None
        ts = quote_time_et(value)
        return None if pd.isna(ts) else ts.date().isoformat()
    except (TypeError, ValueError, OverflowError):
        return None


def _rows(raw, provider, sym=None):
    vintages = {None: None}
    source = {"yahoo": "yfinance", "yahoo_sub": "yfinance"}.get(provider, provider)
    iv_unit = UNITS.get(f"derivatives_options_chains_{source}_obb", {}).get("implied_volatility")
    out = []
    # An unidentified contract cannot safely be assigned to the standard series if another
    # series (including an adjusted one) shares its expiry, strike and side.
    counts = Counter()
    if sym and any(not r.get("contract_symbol") for r in raw):
        counts.update((str(r.get("expiration"))[:10], C.num(r.get("strike")), str(r.get("option_type")).lower()) for r in raw)
    for r in raw:
        k, t = C.num(r.get("strike")), str(r.get("option_type") or "").lower()
        if k and k > 0 and t in ("call", "put") and r.get("expiration"):
            iv_pct = as_percent(r.get("implied_volatility"), iv_unit)
            exp = str(r["expiration"])[:10]
            if not r.get("contract_symbol") and counts[exp, k, t] > 1:
                continue
            root = _standard_root(r, sym, exp, k, t) if sym else ""
            if root is None:
                continue
            quote = r.get("quoted_at") or r.get("quote_time") or r.get("as_of")
            vintage = r.get("open_interest_date") or r.get("oi_as_of") or r.get("as_of")
            if vintage not in vintages:
                vintages[vintage] = _oi_date(vintage)
            oi = C.num(r.get("open_interest"))
            out.append({"strike": k, "type": t, "oi": max(oi or 0, 0), "missing_oi": oi is None,
                        "root": root, "quote": quote, "oi_date": vintages[vintage],
                        "vol": C.num(r.get("volume")) or 0, "iv": None if iv_pct is None else iv_pct / 100,
                        "expiration": exp, "traded": r.get("last_trade_time")})
    return out


def gex(symbol="SPY", expiry="monthly", today=None, **_):
    sym = (C._syms(symbol, 1) or ["SPY"])[0]
    C.us_only(sym, "The U.S. option chain")
    fallback = today or dt.datetime.now(ZoneInfo("America/New_York"))
    today = fallback.date() if isinstance(fallback, dt.datetime) else fallback
    raw, prov, session = _unpack_chain(_chain(sym))
    if session:
        raise C.CompositeError(f"{session}. Live gamma exposure unavailable.", kind="unavailable")
    chain_src = CBOE if prov == "cboe" else YAHOO
    spot = next((r.get("underlying_price") for r in raw if isinstance(r.get("underlying_price"), (int, float))), None)
    if not C.num(spot) or spot <= 0:
        raise C.CompositeError(f"The {sym} chain carries no underlying price.")
    rows = _rows(raw, prov, sym)
    mode = expiry if expiry in ("monthly", "60d") else "monthly"
    remaining = {r["expiration"] for r in rows}
    # A trade in a later expiry can settle a quiet front month.
    quote = _latest_time(rows, "quote")
    quoted_at = quote or _latest_time(rows, "traded") or fallback
    while True:
        exps = pick_expiries(remaining, mode, today)
        if not exps:
            raise C.CompositeError(f"No unsettled {sym} expiry in the {chain_src['name']} chain.")
        selected = [r for r in rows if r["expiration"] in exps]
        use = list(_live_rows(selected, quoted_at))
        if use:
            exps = sorted({r["expiration"] for r in use})
            break
        remaining.difference_update(exps)  # roll a settled monthly to the next eligible expiry
    sources = [chain_src]
    oi_rows = sum(1 for r in use if r["oi"] > 0)
    traded = [r for r in use if r["vol"] > 0]
    vol_zero = sum(1 for r in traded if r["oi"] == 0)
    near = [r for r in use if abs(r["strike"] / spot - 1) <= 0.25]
    near_oi = sum(1 for r in near if r["oi"] > 0)
    filled = 0
    severe_zero = oi_rows == 0 or (len(use) >= 20 and oi_rows * 10 < len(use))
    partial_zero = prov != "cboe" and (
        any(r["missing_oi"] for r in near)
        or (vol_zero > 0 and vol_zero * 5 >= len(traded))
        or (len(traded) < 10 and len(near) >= 20 and near_oi * 10 < len(near) * 7)
    )
    if sym.lstrip("^") not in _INDEX_ROOTS and (severe_zero or partial_zero):
        try:
            oi_map = _nasdaq_oi(sym) or {}
        except C.CompositeError as e:
            if severe_zero:
                C.partial_from(e, "Nasdaq open interest")
            oi_map = {}
        filled = _fill_oi(use, oi_map)
        if filled:
            why = "omitted off-hours open interest" if severe_zero else "omitted partial open interest"
            C.note_fallback("Nasdaq open interest", f"{chain_src['name']} {why}")
            sources = [chain_src, NASDAQ]
    coverage = round(100 * (oi_rows + filled) / len(use), 1)
    counts = {chain_src["name"]: oi_rows}
    if filled:
        counts["Nasdaq"] = filled
    g = gex_by_strike(use, spot)
    if not g:
        raise C.CompositeError(f"No open interest with a usable implied volatility near the money for {sym}.")
    mp = max_pain([r for r in use if r["expiration"] == exps[0] and r["oi"]])
    total = sum(g.values())
    xs, ys = list(g), [round(v, 3) for v in g.values()]
    traces = [{"type": "bar", "x": xs, "y": ys, "name": f"Net GEX  {total:+,.0f} $mn per 1%", "marker": {"color": [C.PALETTE[2] if v >= 0 else C.PALETTE[1] for v in ys]},
               "hovertemplate": "strike %{x}: %{y:+,.1f} $mn per 1% move<extra></extra>"}]
    lay = C._layout(False)
    lay["yaxis"]["title"] = {"text": "$mn per 1% move", "font": {"size": 10}}
    lay["xaxis"]["title"] = {"text": "strike", "font": {"size": 10}}
    lay["shapes"] = [{"type": "line", "x0": spot, "x1": spot, "yref": "paper", "y0": 0, "y1": 1, "line": {"color": C.INK["text2"], "width": 1, "dash": "dot"}}]
    if mp is not None:
        lay["shapes"].append({"type": "line", "x0": mp, "x1": mp, "yref": "paper", "y0": 0, "y1": 1, "line": {"color": C.PALETTE[3], "width": 1.5, "dash": "dash"}})
    which = f"expiry {exps[0]}" if len(exps) == 1 else f"{len(exps)} expiries {exps[0]} to {exps[-1]}"
    iv_label = "Cboe IV" if prov == "cboe" else ("calculated IV" if prov == "yahoo_sub" else "Yahoo IV")
    conv = f"{sym} spot {spot:,.2f} (dotted) · " + (f"Max Pain {mp:,.2f} for {exps[0]} (dashed)" if mp is not None else f"Max Pain n/a for {exps[0]} (no open interest)") + f" · {which} · dealer direction assumed: long calls, short puts · Black-Scholes gamma from {iv_label}"
    breakdown = ", ".join(f"{name} {count}" for name, count in counts.items())
    oi_note = f"OI coverage {coverage:.1f}% ({oi_rows + filled}/{len(use)} standard contracts with positive OI, {breakdown})"
    lay["annotations"] = [C._note(f"{conv}<br>{oi_note}")]
    conv += f" · {oi_note}"
    results = [{"strike": k, "gex_mn": v, "spot": spot, "max_pain": mp} for k, v in zip(xs, ys)]
    out = {"data": traces, "layout": lay, "sources": sources, "results": results, "convention": conv,
           "summary": {"spot": spot, "max_pain": mp, "net_gex_mn": round(total, 1), "expiries": exps,
                       "oi_coverage_pct": coverage, "oi_sources": counts}}
    as_of = quote or C.newest_date(r["traded"] for r in use) or C.newest_date(r["traded"] for r in rows)
    if as_of:
        out["as_of"] = as_of
    else:
        out["as_of_na"] = f"The {chain_src['name']} chain for {sym} gives no trade time for any contract, and its underlying price is undated."
    return out


def rolling_vol(closes, window):
    """[(iso, close)] -> [(iso, annualised % vol of the last `window` log returns)]."""
    rets = [(closes[i][0], math.log(closes[i][1] / closes[i - 1][1])) for i in range(1, len(closes)) if closes[i - 1][1] > 0 and closes[i][1] > 0]
    out = []
    for i in range(window, len(rets) + 1):
        w = [x for _, x in rets[i - window:i]]
        m = sum(w) / window
        out.append((rets[i - 1][0], math.sqrt(sum((x - m) ** 2 for x in w) / (window - 1)) * math.sqrt(252) * 100))
    return out


def cone(closes, windows=WINDOWS, lookback=252):
    """{window: (min, p25, median, p75, max, current)} over the last `lookback` rolling values."""
    from valuation import quantile
    out = {}
    for w in windows:
        vals = [v for _, v in rolling_vol(closes, w)][-lookback:]
        if vals:
            s = sorted(vals)
            out[w] = (s[0], quantile(s, 0.25), quantile(s, 0.5), quantile(s, 0.75), s[-1], vals[-1])
    return out


IV_TERM_MAX = 50                   # nearest expiries listed in iv_term (small enough for an MCP answer's extras)


def atm_term(rows, spot, today):
    """[(trading days to expiry, ATM IV %)] per expiry 5 to 260 calendar days out."""
    by = {}
    for r in rows:
        if 0.01 <= (r["iv"] or 0) <= 3.0:
            by.setdefault(r["expiration"], []).append(r)
    out = []
    for e, rs in sorted(by.items()):
        days = (dt.date.fromisoformat(e) - today).days
        if not 5 <= days <= 260:
            continue
        k = min({r["strike"] for r in rs}, key=lambda s: abs(s - spot))
        ivs = [r["iv"] for r in rs if r["strike"] == k]
        if ivs:
            out.append((round(days * 252 / 365, 1), sum(ivs) / len(ivs) * 100, e))
    return out


def vol_cone(symbol="SPY", today=None, **_):
    sym = (C._syms(symbol, 1) or ["SPY"])[0]
    today = today or dt.date.today()
    # complete sessions only: today's bar is a live price until the close
    closes = [x for x in (C.history([sym], today - dt.timedelta(days=560)) or {}).get(sym) or [] if x[0] < today.isoformat()]
    c = cone(closes)
    if not c:
        raise C.CompositeError(f"Too few daily closes for {sym} to build a volatility cone.")
    xs = list(c)
    lab = {0: "Min", 1: "25th", 2: "Median", 3: "75th", 4: "Max"}
    traces = []
    for i, dash in ((4, "dot"), (3, "dash"), (2, "solid"), (1, "dash"), (0, "dot")):
        traces.append({"type": "scatter", "mode": "lines", "name": f"{lab[i]} realised", "x": xs, "y": [round(c[w][i], 2) for w in xs],
                       "line": {"width": 1.5 if i != 2 else 2, "dash": dash, "color": C.INK["text2"] if i != 2 else C.PALETTE[0]}, "hovertemplate": "%{y:.1f}%<extra>" + lab[i] + "</extra>"})
    traces.append({"type": "scatter", "mode": "lines+markers", "name": f"Today realised  {c[21][5]:.1f}% (21d)" if 21 in c else "Today realised", "x": xs,
                   "y": [round(c[w][5], 2) for w in xs], "line": {"width": 2, "color": C.PALETTE[1]}, "hovertemplate": "%{y:.1f}%<extra>today</extra>"})
    note_iv = ""
    chain_prov = "yahoo"
    try:
        raw, chain_prov, session = _unpack_chain(_chain(sym))
        if session:
            note_iv = f" · {session} · regular-session IV"
        spot = next((r.get("underlying_price") for r in raw if isinstance(r.get("underlying_price"), (int, float))), None)
        if not spot:
            spot = closes[-1][1]
            C.note_fallback("the last daily close", "the options chain has no underlying price for the ATM implied volatility")
        term = atm_term(_rows(raw, chain_prov), spot, today)
    except C.CompositeError as e:
        term, note_iv = [], f" · no implied volatility ({e})"
    if term:
        traces.append({"type": "scatter", "mode": "lines+markers", "name": f"ATM implied (by expiry)  {term[0][1]:.1f}% front", "x": [t[0] for t in term],
                       "y": [round(t[1], 2) for t in term], "text": [t[2] for t in term], "line": {"width": 2, "color": C.PALETTE[3]},
                       "hovertemplate": "%{y:.1f}% · expiry %{text}<extra>ATM implied</extra>"})
    lay = C._layout(True)
    lay["yaxis"]["ticksuffix"] = "%"
    lay["xaxis"]["title"] = {"text": "window / time to expiry, trading days", "font": {"size": 10}}
    conv = f"{sym} · realised = close-to-close, annualised x sqrt(252); range of daily rolling values over the last year · complete sessions to {closes[-1][0]}{note_iv}"
    lay["annotations"] = [C._note(conv)]
    results = [{"window_days": w, "min": round(c[w][0], 2), "p25": round(c[w][1], 2), "median": round(c[w][2], 2),
                "p75": round(c[w][3], 2), "max": round(c[w][4], 2), "today_realised": round(c[w][5], 2)} for w in xs]
    sources = [YAHOO, CBOE] if term and chain_prov == "cboe" else [YAHOO]
    # the last complete session of the price history the cone is built from (the implied-volatility curve is the chain as of now)
    out = {"data": traces, "layout": lay, "sources": sources, "results": results, "convention": conv, "as_of": closes[-1][0]}
    if term:      # the ATM implied term structure as numbers too (percent; trading days = calendar days x 252 / 365)
        out["iv_term"] = [{"expiry": str(t[2]), "trading_days": t[0], "atm_iv_pct": round(t[1], 2)} for t in term[:IV_TERM_MAX]]
    return out


def static_sources(name, p):
    return [YAHOO]
