"""Cross-asset correlation and risk statistics, and the FX rate differential (Stage 3 3a, 14a).

/x/correlation, /x/risk_stats: Yahoo Finance closes (split-adjusted). basis=price (default): price return; basis=total:
stocks and funds with their cash distributions reinvested (core/series.total_return), indices, futures, currencies and
coins stay on prices (they pay none); the answer's `basis` and convention say which. Frequency "auto": daily returns on
common dates when every symbol closes in the same market; Friday (week-end) closes when the set mixes time zones, FX or
24/7 crypto, because daily closes taken hours apart are not simultaneous. Simple returns. Annualised with 252 trading
days (365 for a crypto-only daily set), 52 weeks or 12 months. Sharpe = (mean excess return per period x periods) /
annualised volatility, risk-free = average 3-month Treasury bill (FRED DGS3MO) over the window. Max drawdown and the
1-year return from each symbol's own daily closes. Beta = cov(asset, benchmark) / var(benchmark) on the same returns.

/x/fx_rate_diff: spot (Yahoo daily close) against the 2-year yield differential, base-currency 2Y minus quote-currency
2Y in basis points, so the two lines rise together when carry drives the pair. U.S. 2Y = H.15 constant maturity (par,
FRED DGS2); others are the central banks' own daily curves (zero-coupon except Japan, MoF bond yields), interpolated
at 2 years; the euro leg is Germany (Bundesbank). About one year of daily history (what the curve stores keep).
Rolling 60-day correlation of daily changes (spot log return vs differential change), stated in the note.

/x/factor_exposures, /x/factor_history: regression of a stock's, fund's or index's monthly excess return on the five
Fama-French factors plus momentum (Kenneth French's data library through the backend's famafrench/factors, percent a month):
R - RF = alpha + b1 MKT-RF + b2 SMB + b3 HML + b4 RMW + b5 CMA + b6 MOM + e, ordinary least squares over the last 24, 36 or
60 months. All of the library's factors are U.S.-dollar returns, so a listing in another currency is converted at the
month's last exchange rate and set against the factors of its own region. Alpha = 12 x the monthly intercept.
"""

import datetime as dt
import math

import composite as C

DEFAULT = "SPY,TLT,GLD,UUP,HYG,BTC-USD"
RANGES = {"6M": 6, "1Y": 12, "2Y": 24, "3Y": 36, "5Y": 60}
FREQS = {"auto": "Auto", "daily": "Daily", "weekly": "Weekly (Friday closes)", "monthly": "Monthly"}
FREQ_OPTIONS = [{"label": v, "value": k} for k, v in FREQS.items()]
PERIODS = {"daily": 252, "weekly": 52, "monthly": 12}
US_INDICES = {"^GSPC", "^NDX", "^DJI", "^RUT", "^IXIC", "^VIX", "^SPX"}
YAHOO = C.src("Yahoo Finance", "daily closes (split-adjusted; price return)", "https://finance.yahoo.com/")
YAHOO_TOTAL = C.src("Yahoo Finance", "daily closes (split-adjusted) with cash distributions reinvested (total return)",
                    "https://finance.yahoo.com/")
BASES = ("price", "total")
TBILL = C.src("FRED", "DGS3MO: 3-month Treasury bill, constant maturity (risk-free rate for the Sharpe ratio)", "https://fred.stlouisfed.org/series/DGS3MO")


def market_of(sym):
    """Which closing time a Yahoo symbol keeps: us, a listing suffix, fx, crypto, futures or other."""
    s = str(sym).upper()
    if s.endswith("=X"):
        return "fx"
    if s.endswith("=F"):
        return "futures"
    if s.endswith(("-USD", "-USDT", "-EUR")):
        return "crypto"
    if s.startswith("^"):
        return "us" if s in US_INDICES else "other:" + s
    return s.rsplit(".", 1)[1] if "." in s else "us"


def auto_freq(symbols):
    """("daily" | "weekly", reason)."""
    mk = {market_of(s) for s in symbols}
    if len(mk) == 1 and next(iter(mk)) not in ("fx", "futures") and not next(iter(mk)).startswith("other:"):
        return "daily", "daily: all close in the same market"
    why = "crypto trades 24/7" if "crypto" in mk else "FX closes at a different time" if "fx" in mk else "the set mixes closing times"
    return "weekly", f"weekly (Friday closes): {why}"


def resample(closes, freq):
    """[(iso, close)] -> the last close of each week (Friday or earlier) or month; daily unchanged."""
    if freq == "daily":
        return list(closes)
    out = {}
    for d, v in closes:
        day = dt.date.fromisoformat(d)
        if freq == "weekly":
            if day.weekday() > 4:                      # crypto weekends: the week is taken at Friday's close
                continue
            key = day.isocalendar()[:2]
        else:
            key = (day.year, day.month)
        out[key] = (d, v)
    return [out[k] for k in sorted(out)]


def returns(closes):
    """{date: simple return} from consecutive closes."""
    return {closes[i][0]: closes[i][1] / closes[i - 1][1] - 1 for i in range(1, len(closes)) if closes[i - 1][1] and closes[i][1]}


def spans(closes):
    """{date: the date its return starts from}: a return over a missing session is not comparable with another symbol's one-day return."""
    return {b[0]: a[0] for a, b in zip(closes, closes[1:], strict=False)}


def _mean(x):
    if not x:
        return None
    return sum(x) / len(x)


def corr(a, b):
    if len(a) < 3 or len(b) < 3:
        return None
    ma, mb = _mean(a), _mean(b)
    sa = math.sqrt(sum((x - ma) ** 2 for x in a))
    sb = math.sqrt(sum((y - mb) ** 2 for y in b))
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb) if sa and sb else None


def stdev(x):
    if not x or len(x) < 2:
        return None
    m = _mean(x)
    return math.sqrt(sum((v - m) ** 2 for v in x) / (len(x) - 1))


def max_drawdown(values):
    """Largest fall from a running high, in percent (negative), from closes."""
    worst = 0.0
    peak = None
    for v in values:
        peak = v if peak is None or v > peak else peak
        worst = min(worst, (v / peak - 1) * 100)
    return worst


def beta(r, rb):
    if not r or not rb:
        return None
    mb = _mean(rb)
    var = sum((y - mb) ** 2 for y in rb)
    if not var:
        return None
    ma = _mean(r)
    return sum((x - ma) * (y - mb) for x, y in zip(r, rb)) / var


def _symbols(symbols, symbol=None, peers=None):
    if symbol:
        lst = C._syms(symbol, 1) + [p for p in C._syms(peers, C.PEERS_MAX) if p not in C._syms(symbol, 1)]          # the group of the comparison beside it, all of it
        if len(lst) == 1:
            try:
                lst += [p for p in C._peers(lst[0]) if p != lst[0]]
            except C.CompositeError as e:
                C.partial_from(e, "peers")
        return lst
    return C._syms(symbols or DEFAULT, 20) or C._syms(DEFAULT, 20)


def _basis(basis):
    b = str(basis or "price").strip().lower()
    if b not in BASES:
        raise C.CompositeError(f"Unknown basis {basis!r}: price or total.", kind="input")
    return b


def _load(syms, rng, today, basis="price"):
    """(range, start, {symbol: [(date, close)]}, price-only symbols): on the total basis a stock's or fund's closes carry
    its distributions reinvested from the first close kept; the rest stay on prices (listed)."""
    rng = rng if rng in RANGES else "1Y"
    start = C.minus_months(today, RANGES[rng])
    hist = C.history(syms, start - dt.timedelta(days=10)) or {}
    series = {s: [(d, v) for d, v in (hist.get(s) or []) if v and d >= (start - dt.timedelta(days=7)).isoformat()] for s in syms}
    price_only = []
    if basis == "total":
        divs = getattr(hist, "divs", {}) or {}
        for s in syms:
            if C.is_security(s):
                series[s] = C.total_return(series[s], divs.get(s))
            else:
                price_only.append(s)
    return rng, start, series, price_only


def _basis_text(basis, price_only):
    if basis == "price":
        return "price change (distributions not included)"
    return "total return (distributions reinvested)" + (f"; price only (no distributions): {', '.join(price_only)}" if price_only else "")


def _freq(freq, syms):
    if freq in PERIODS:
        return freq, freq + (" (Friday closes)" if freq == "weekly" else "")
    return auto_freq(syms)


def _aligned(series, freq):
    """{sym: {date: return}} on the dates every symbol has."""
    rets = {s: returns(resample(v, freq)) for s, v in series.items() if len(v) > 2}
    common = sorted(set.intersection(*(set(r) for r in rets.values()))) if rets else []
    if freq == "daily":
        starts = [spans(series[s]) for s in rets]
        common = [d for d in common if len({s[d] for s in starts}) == 1]
    return {s: [r[d] for d in common] for s, r in rets.items()}, common


def correlation(symbols=DEFAULT, range="1Y", freq="auto", today=None, basis="price", **_):
    today = today or dt.date.today()
    basis = _basis(basis)
    syms = _symbols(symbols)
    if len(syms) < 2:
        raise C.CompositeError("Give at least two symbols.")
    rng, start, series, price_only = _load(syms, range, today, basis)
    f, why = _freq(freq, syms)
    al, dates = _aligned(series, f)
    names = [s for s in syms if s in al]
    if len(names) < 2 or len(dates) < 10:
        raise C.CompositeError("Fewer than 10 common return dates for these symbols at this frequency.")
    m = [[1.0 if a == b else corr(al[a], al[b]) for b in names] for a in names]
    z = [[None if v is None else round(v, 3) for v in row] for row in m]
    txt = [["" if v is None else f"{v:.2f}" for v in row] for row in m]
    trace = {"type": "heatmap", "z": z, "x": names, "y": names, "zmin": -1, "zmax": 1, "text": txt, "texttemplate": "%{text}",
             "colorscale": [[0, "#3987e5"], [0.5, "#2c2c2a"], [1, "#d95926"]], "hovertemplate": "%{y} / %{x}: %{z:.2f}<extra></extra>",
             "colorbar": {"thickness": 10, "tickvals": [-1, -0.5, 0, 0.5, 1]}}
    lay = C._layout(False)
    lay["yaxis"] = {"autorange": "reversed", "automargin": True}
    lay["xaxis"] = {"side": "bottom", "automargin": True}
    missing = [s for s in syms if s not in al]
    lay["annotations"] = [C._note(f"Correlation of {why.split(':')[0]} returns, {len(dates)} periods {dates[0]} to {dates[-1]} · {why}"
                                  + f" · {_basis_text(basis, price_only)}" + (f" · no prices: {', '.join(missing)}" if missing else ""))]
    return {"data": [trace], "layout": lay, "sources": [YAHOO_TOTAL if basis == "total" else YAHOO], "basis": basis,
            "controls": {"ranges": list(RANGES), "range": rng},
            "as_of": dates[-1]}                  # the last return date every symbol shares


def risk_stats(symbols=DEFAULT, benchmark="SPY", range="1Y", freq="auto", symbol=None, peers=None, today=None, basis="price", **_):
    today = today or dt.date.today()
    basis = _basis(basis)
    syms = _symbols(symbols, symbol, peers)
    bench = (C._syms(benchmark, 1) or ["SPY"])[0]
    allsyms = list(dict.fromkeys(syms + [bench]))
    rng, start, series, price_only = _load(allsyms, range, today, basis)
    f, why = _freq(freq, allsyms)
    per = PERIODS[f]
    if f == "daily" and all(market_of(s) == "crypto" for s in allsyms):
        per = 365
    # each symbol on its own return dates (a short history does not shorten the others); beta on dates shared with the benchmark
    rets = {s: returns(resample(v, f)) for s, v in series.items() if len(v) > 2}
    try:
        tb, _ = C._fred(["DGS3MO"], start.isoformat())
        bills = [v for d, v in tb.get("DGS3MO", []) if v is not None and d >= start.isoformat()]
    except C.CompositeError as e:
        C.partial_from(e, "3-month T-bill rate (FRED)")
        bills = []
    rf_pct = _mean(bills)
    rf = rf_pct / 100 if rf_pct is not None else None
    rows = []
    rb = rets.get(bench) or {}
    for s in syms:
        px = [v for d, v in series.get(s, []) if d >= start.isoformat()]
        rd = rets.get(s) or {}
        r = list(rd.values())
        row = {"symbol": s, "vol": None, "sharpe": None, "max_dd": None, "beta": None, "ret_1y": None, "periods": len(r)}
        if len(r) > 2:
            sd = stdev(r)
            row["vol"] = round(sd * math.sqrt(per) * 100, 2) if sd else None
            if sd and rf is not None:
                row["sharpe"] = round((_mean(r) - rf / per) * per / (sd * math.sqrt(per)), 2)
            shared = sorted(set(rd) & set(rb))
            if f == "daily":
                mine, theirs = spans(series[s]), spans(series[bench])
                shared = [d for d in shared if mine[d] == theirs[d]]
            if s == bench:
                row["beta"] = 1.0
            elif len(shared) > 2:
                b = beta([rd[d] for d in shared], [rb[d] for d in shared])
                row["beta"] = None if b is None else round(b, 2)
        if len(px) > 1:
            row["max_dd"] = round(max_drawdown(px), 2)
            p0, p1 = C.num(px[0]), C.num(px[-1])
            if rng == "1Y" and basis == "price":
                from composite.core.series import year_price_return
                value = year_price_return(series.get(s, []), today)
                row["ret_1y"] = round(value * 100, 2) if value is not None else None
            else:
                row["ret_1y"] = round((p1 / p0 - 1) * 100, 2) if (p0 and p0 > 0 and p1 is not None) else None
        rows.append(row)
    if not any(r["vol"] is not None for r in rows):
        raise C.CompositeError("Too few common prices to compute risk statistics.")
    n = max((r["periods"] for r in rows), default=0)
    conv = (f"{why}; up to {n} periods; Sharpe vs average 3M T-bill {rf * 100:.2f}%" if rf is not None else f"{why}; Sharpe not computed (3M T-bill not answered)") + \
        f"; beta vs {bench}; return = {_basis_text(basis, price_only)} over the window ({rng})"
    # the newest close among the price series the statistics were computed from
    own = {"peers": syms[1:], "auto": not C._syms(peers, C.PEERS_MAX)} if symbol else {}          # what the peer editor starts from
    return {"results": rows, **own, "sources": [YAHOO_TOTAL if basis == "total" else YAHOO, TBILL], "convention": conv, "basis": basis,
            "as_of": C.newest_date(series[s][-1][0] for s in rets if series.get(s))}


# ---------------------------------------------------------------- FX: spot vs 2-year yield differential
PAIRS = {  # pair: (Yahoo symbol, base country, quote country)
    "EURUSD": ("EURUSD=X", "germany", "united_states"), "GBPUSD": ("GBPUSD=X", "united_kingdom", "united_states"),
    "USDJPY": ("JPY=X", "united_states", "japan"), "USDCAD": ("CAD=X", "united_states", "canada"), "USDSEK": ("SEK=X", "united_states", "sweden"),
    "EURGBP": ("EURGBP=X", "germany", "united_kingdom"), "USDBRL": ("BRL=X", "united_states", "brazil"),
}
PAIR_OPTIONS = [{"label": k[:3] + "/" + k[3:], "value": k} for k in PAIRS]
CORR_WINDOW = 60


def two_year(country):
    """[(iso, 2Y yield %)] daily: FRED DGS2 for the U.S., else the country's own daily curve interpolated at 2 years."""
    if country == "united_states":
        ser, _ = C._fred(["DGS2"], C._curve_since().isoformat())
        return sorted((d, v) for d, v in ser.get("DGS2", []) if v is not None)
    src = C.COUNTRIES[country][1]
    curve = C.HIST_SOURCES[src]()
    return sorted((d, y) for d, pts in curve.items() for y in [C._interp(sorted(tuple(p) for p in pts), 2.0)] if y is not None)


def differential(base, quote):
    """Base 2Y minus quote 2Y in basis points on the dates both have."""
    q = dict(quote)
    return [(d, round((v - q[d]) * 100, 2)) for d, v in base if d in q]


def rolling_corr(spot, diff, window=CORR_WINDOW):
    """Correlation of daily spot log returns with daily differential changes over the last `window` shared dates."""
    s, d = dict(spot), dict(diff)
    days = sorted(set(s) & set(d))
    ch = [(days[i], math.log(s[days[i]] / s[days[i - 1]]), d[days[i]] - d[days[i - 1]])
          for i in range(1, len(days)) if s[days[i - 1]] and s[days[i - 1]] > 0 and s[days[i]] and s[days[i]] > 0]
    out = []
    for i in range(window, len(ch) + 1):
        w = ch[i - window:i]
        c = corr([x[1] for x in w], [x[2] for x in w])
        if c is not None:
            out.append((w[-1][0], c))
    return out


def fx_rate_diff(pair="EURUSD", range="1Y", today=None, **_):
    pair = str(pair or "EURUSD").strip().upper().replace("/", "")
    if pair not in PAIRS:                       # never another pair's figures under this name
        raise C.CompositeError("Pick one of: " + ", ".join(PAIRS), kind="input")
    ysym, base_c, quote_c = PAIRS[pair]
    today = today or dt.date.today()
    with C.cf.ThreadPoolExecutor(max_workers=3) as ex:
        fb, fq = ex.submit(two_year, base_c), ex.submit(two_year, quote_c)
        spot = (C.history([ysym], C.minus_months(today, 13)) or {}).get(ysym) or []
        b, q = fb.result(), fq.result()
    diff = differential(b, q)
    if not diff or not spot:
        raise C.CompositeError(f"{pair}: no {'2-year yields on common dates' if not diff else 'spot prices'} just now.")
    start = max(diff[0][0], spot[0][0], C.minus_months(today, 12).isoformat())
    spot = [(d, v) for d, v in spot if d >= start]
    diff = [(d, v) for d, v in diff if d >= start]
    rc = rolling_corr(spot, diff)
    name = pair[:3] + "/" + pair[3:]
    lb, lq = (C.COUNTRIES[c][0] for c in (base_c, quote_c))
    traces = [{"type": "scatter", "mode": "lines", "name": f"{name} spot  {spot[-1][1]:.4f}", "x": [d for d, _ in spot], "y": [v for _, v in spot],
               "line": {"width": 2, "color": C.PALETTE[0]}, "hovertemplate": "%{y:.4f}<extra>" + name + "</extra>"},
              {"type": "scatter", "mode": "lines", "name": f"2Y differential  {diff[-1][1]:+.0f} bp", "x": [d for d, _ in diff], "y": [v for _, v in diff], "yaxis": "y2",
               "line": {"width": 2, "color": C.PALETTE[1]}, "hovertemplate": "%{y:+.0f} bp<extra>" + f"{lb} 2Y - {lq} 2Y" + "</extra>"}]
    lay = C._layout(True)
    lay["yaxis"]["title"] = {"text": name, "font": {"size": 10}}
    lay["yaxis2"] = {"overlaying": "y", "side": "right", "showgrid": False, "zeroline": False, "automargin": True, "ticksuffix": " bp",
                     "title": {"text": f"{lb} 2Y - {lq} 2Y", "font": {"size": 10}}}
    kinds = {c: ("par, H.15" if c == "united_states" else C.CURVE_KIND.get(C.COUNTRIES[c][1], "")) for c in (base_c, quote_c)}
    corr_txt = f"60-day correlation of daily changes {rc[-1][1]:+.2f}" if rc else "too few shared days for a 60-day correlation"
    short = f" · 2Y history only from {diff[0][0]} (the keyless daily file holds no more)" if diff[0][0] > (dt.date.fromisoformat(start) + dt.timedelta(days=30)).isoformat() or         diff[0][0] > C.minus_months(today, 11).isoformat() else ""
    lay["annotations"] = [C._note(f"{lb} 2Y ({kinds[base_c]}) minus {lq} 2Y ({kinds[quote_c]}), bp · {corr_txt} · to {min(spot[-1][0], diff[-1][0])}{short}")]
    return {"data": traces, "layout": lay, "sources": fx_sources(pair), "controls": {"ranges": ["6M", "1Y"], "range": "1Y"}}


def fx_sources(pair):
    _, base_c, quote_c = PAIRS.get(pair, PAIRS["EURUSD"])
    out = [YAHOO]
    for c in (base_c, quote_c):
        if c == "united_states":
            out.append(C.src("FRED", "DGS2: 2-year Treasury, constant maturity (H.15)", "https://fred.stlouisfed.org/series/DGS2"))
        else:
            code = C.COUNTRIES[c][1]
            out.append(C.src(C.CURVE_SHORT.get(code, code), C.CURVE_SOURCES.get(code, "") + ", 2-year point", C.CURVE_URLS.get(code, "")))
    return out


# ---------------------------------------------------------------- Fama-French: exposure to five factors and momentum
FACTORS = {"mkt": "Market", "smb": "Size", "hml": "Value", "rmw": "Profitability", "cma": "Investment", "mom": "Momentum"}
FACTOR_COLUMNS = {"mkt": "mkt_rf", "smb": "smb", "hml": "hml", "rmw": "rmw", "cma": "cma"}      # the backend's names in the five-factor file
FACTOR_DEFAULT = "QQQ,BRK-B,SPY,IWM,MTUM,VLUE,QUAL,USMV"
WINDOWS = {"24M": 24, "36M": 36, "60M": 60}
REGIONS = {"america": "U.S.", "north_america": "North America", "europe": "Europe", "japan": "Japan", "asia_pacific_ex_japan": "Asia Pacific ex Japan",
           "developed": "Developed markets", "developed_ex_us": "Developed ex U.S.", "emerging": "Emerging markets"}
REGION_OPTIONS = [{"label": "By listing", "value": "auto"}] + [{"label": v, "value": k} for k, v in REGIONS.items()]
# exchange suffix -> region, after the country lists of the library's developed and emerging files (Greece is in both: Europe here)
REGION_OF = {**dict.fromkeys(("TO", "V", "CN", "NE"), "north_america"), "T": "japan", **dict.fromkeys(("AX", "HK", "NZ", "SI"), "asia_pacific_ex_japan"),
             **dict.fromkeys(("L", "IL", "DE", "F", "BE", "DU", "HM", "MU", "SG", "PA", "AS", "BR", "MI", "MC", "LS", "SW", "ST", "OL", "CO", "HE", "IR", "VI", "AT"), "europe"),
             **dict.fromkeys(("SA", "SN", "SS", "SZ", "PR", "BD", "NS", "BO", "JK", "KL", "MX", "WA", "QA", "SR", "JO", "KS", "KQ", "TW", "TWO", "BK", "IS", "AE", "CA"), "emerging")}
INDEX_REGION = {**dict.fromkeys((*US_INDICES, "^SP500TR", "^OEX", "^MID", "^SP600", "^RUI", "^RUA"), "america"), "^GSPTSE": "north_america", "^N225": "japan",
                **dict.fromkeys(("^STOXX50E", "^STOXX", "^GDAXI", "^FTSE", "^FCHI", "^IBEX", "^SSMI", "^AEX", "^OMX", "^OMXC25", "^OMXH25"), "europe"),
                **dict.fromkeys(("^HSI", "^AXJO", "^STI"), "asia_pacific_ex_japan"), **dict.fromkeys(("^BVSP", "^MXX", "^KS11", "^TWII", "^BSESN", "^NSEI"), "emerging")}
QUOTED_IN_USD = ("EUR", "GBP", "AUD", "NZD")       # Yahoo quotes these as XXXUSD=X; the others per dollar, as XXX=X
MONTH_END_DAYS = 12                                # a month's last close this far before the month's end or more is no month-end price (Lunar New Year: 10)
FUND_TYPES = ("etf", "mutualfund")
FRENCH_URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html"


def factor_source(region):
    where = f", {REGIONS[region]}" if region in REGIONS else ""
    return C.src("Fama-French", f"five factors and momentum, monthly{where} (Kenneth R. French data library)", FRENCH_URL)


def ols(y, columns):
    """Least squares of y on an intercept and the columns: {"coef": [alpha, b1, ...], "t": [...], "r2", "n"}, or None when
    there are too few points or the columns are collinear. Standard errors are the classical ones (n - k - 1 degrees of freedom)."""
    n, k = len(y), len(columns)
    if n <= k + 1 or any(len(c) != n for c in columns):
        return None
    my, mx = _mean(y), [_mean(c) for c in columns]
    yd, xd = [v - my for v in y], [[v - m for v in c] for c, m in zip(columns, mx)]
    gram = [[math.fsum(a * b for a, b in zip(ci, cj)) for cj in xd] for ci in xd]
    size = [gram[i][i] for i in range(k)]
    m = [gram[i] + [1.0 if i == j else 0.0 for j in range(k)] for i in range(k)]      # Gauss-Jordan: [X'X | I] -> [I | inverse]
    for i in range(k):
        p = max(range(i, k), key=lambda r: abs(m[r][i]))
        if not size[i] or abs(m[p][i]) <= 1e-9 * size[i]:
            return None
        m[i], m[p] = m[p], m[i]
        m[i] = [v / m[i][i] for v in m[i]]
        for r in range(k):
            if r != i:
                m[r] = [a - m[r][i] * b for a, b in zip(m[r], m[i])]
    inv = [row[k:] for row in m]
    xy = [math.fsum(a * b for a, b in zip(c, yd)) for c in xd]
    b = [math.fsum(inv[i][j] * xy[j] for j in range(k)) for i in range(k)]
    alpha = my - math.fsum(bi * mi for bi, mi in zip(b, mx))
    sse = math.fsum((v - math.fsum(bi * c[t] for bi, c in zip(b, xd))) ** 2 for t, v in enumerate(yd))
    sst = math.fsum(v * v for v in yd)
    s2 = sse / (n - k - 1)
    var = [s2 * (1 / n + math.fsum(mx[i] * inv[i][j] * mx[j] for i in range(k) for j in range(k)))] + [s2 * inv[i][i] for i in range(k)]
    coef = [alpha] + b
    exact = sst and sse <= 1e-18 * sst                                                 # nothing left over: no error to divide by
    return {"coef": coef, "t": [None if exact or v <= 0 else c / math.sqrt(v) for c, v in zip(coef, var)], "r2": 1 - sse / sst if sst else None, "n": n}


def _month_shift(ym, n):
    y, m = divmod(int(ym[:4]) * 12 + int(ym[5:7]) - 1 + n, 12)
    return f"{y:04d}-{m + 1:02d}"


def _month_end(ym):
    return dt.date.fromisoformat(_month_shift(ym, 1) + "-01") - dt.timedelta(days=1)


def monthly_returns(closes):
    """{"YYYY-MM": percent} between the last closes of two neighbouring months. A month without a close near its end (a
    listing's last days, a long halt) has none, so no return spans two months."""
    ends = {}
    for d, v in closes:
        if v and v > 0:
            ends[d[:7]] = (d, v)
    ends = {ym: v for ym, (d, v) in ends.items() if (_month_end(ym) - dt.date.fromisoformat(d[:10])).days < MONTH_END_DAYS}
    return {ym: (v / ends[_month_shift(ym, -1)] - 1) * 100 for ym, v in ends.items() if _month_shift(ym, -1) in ends}


def _factor_rows(region, factor):
    rows = C.api(C.V5, "famafrench/factors", provider="famafrench", region=region, factor=factor, frequency="monthly") or []
    if not rows:
        raise C.CompositeError("The Fama-French data library answered without data just now.", kind="upstream")
    return rows


def factor_table(region):
    """{"YYYY-MM": {mkt, smb, hml, rmw, cma, mom, rf}} in percent a month, only the months that have all of them."""
    def run():
        with C.cf.ThreadPoolExecutor(max_workers=2) as ex:
            five, mom = ex.submit(_factor_rows, region, "5_factors"), ex.submit(_factor_rows, region, "momentum")
            five, mom = five.result(), mom.result()
        name = "mom" if region == "america" else "wml"         # winners minus losers is the library's name for momentum elsewhere
        momentum = {str(r.get("date") or "")[:7]: C.num(r.get(name)) for r in mom}
        out = {}
        for r in five:
            ym = str(r.get("date") or "")[:7]
            row = {**{k: C.num(r.get(c)) for k, c in FACTOR_COLUMNS.items()}, "mom": momentum.get(ym), "rf": C.num(r.get("rf"))}
            if len(ym) == 7 and all(v is not None and v > -99 for v in row.values()):      # -99.99 and -999 are the library's blanks
                out[ym] = row
        if not out:
            raise C.CompositeError("The Fama-French files hold no month with all six factors.", kind="upstream")
        return out
    return C.cached(("ff_factors", region), 6 * 3600, run)


def region_of(sym):
    """The factor region of a listing, or None where the library has none (Israel, Iceland, Argentina...)."""
    s = str(sym).upper()
    if s.startswith("^"):
        return INDEX_REGION.get(s)
    return REGION_OF.get(s.rsplit(".", 1)[1]) if C.non_us_listing(s) else "america"


def _by_listing(syms):
    """({symbol: factor region of its listing, or None}, funds listed outside the U.S.). Such a fund's listing says nothing about
    what it holds (London and Frankfurt list S&P 500 funds), so it has no region until one is chosen."""
    meta = C._meta(syms) if any(C.non_us_listing(s) for s in syms) else {}
    funds = [s for s in syms if C.non_us_listing(s) and (meta.get(s) or {}).get("type") in FUND_TYPES]
    return {s: None if s in funds else region_of(s) for s in syms}, funds


def _regressable(sym):
    return C.is_security(sym) or (str(sym).startswith("^") and not C.is_yield(sym) and sym != "^VIX") or sym in C.PRICE_ONLY


def _window(window):
    w = str(window or "36M").strip().upper()
    w = w if w.endswith("M") else w + "M"
    if w not in WINDOWS:
        raise C.CompositeError(f"Choose a window: {', '.join(WINDOWS)}.", kind="input")
    return WINDOWS[w]


def _region(region):
    r = str(region or "auto").strip().lower()
    if r != "auto" and r not in REGIONS:
        raise C.CompositeError(f"Choose a region: auto, {', '.join(REGIONS)}.", kind="input")
    return r


def _usd_returns(syms, first):
    """({symbol: monthly total return in dollars, percent}, {symbol: currency}, symbols left out for want of a currency or its
    exchange rate, symbols without any price) from the month `first` on."""
    start = dt.date.fromisoformat(_month_shift(first, -1) + "-01")
    meta = C._meta(syms)
    major = {}
    for s in syms:
        ccy = (meta.get(s) or {}).get("currency") or (None if C.non_us_listing(s) or s.startswith("^") and region_of(s) != "america" else "USD")
        major[s] = C.MINOR_UNITS.get(ccy, (ccy, 1.0))[0]                               # pence move as pounds do
    pair = {c: f"{c}USD=X" if c in QUOTED_IN_USD else f"{c}=X" for c in set(major.values()) if c and c != "USD"}
    hist = C.history(syms + sorted(pair.values()), start) or {}
    divs = getattr(hist, "divs", {}) or {}
    out, blind, empty = {}, [], []
    for s in syms:
        closes = [(d[:10], v) for d, v in hist.get(s) or [] if v and v > 0]
        if not closes:
            empty.append(s)
            continue
        if C.is_security(s):
            closes = C.total_return(closes, divs.get(s))
        c = major[s]
        if c is None or (c != "USD" and not hist.get(pair[c])):
            blind.append(s)
            continue
        if c != "USD":
            rate = [(d[:10], v if c in QUOTED_IN_USD else 1 / v) for d, v in hist[pair[c]] if v and v > 0]
            by_month = {}
            for d, v in rate:
                by_month[d[:7]] = (d, v)
            last = {}
            for d, v in closes:
                last[d[:7]] = (d, v)
            # only the last close of a month counts: the month's last rate, itself near the month's end
            closes = [(d, v * by_month[ym][1]) for ym, (d, v) in sorted(last.items())
                      if ym in by_month and (_month_end(ym) - dt.date.fromisoformat(by_month[ym][0])).days < MONTH_END_DAYS]
        out[s] = monthly_returns(closes)
    return out, major, blind, empty


def exposure(returns_pct, factors, end, n):
    """The regression over the n months ending with `end`, or None when a month is missing."""
    months = [_month_shift(end, -i) for i in range(n - 1, -1, -1)]
    if any(m not in returns_pct or m not in factors for m in months):
        return None
    return ols([returns_pct[m] - factors[m]["rf"] for m in months], [[factors[m][k] for m in months] for k in FACTORS])


def _figures(fit):
    """A regression's figures as the table and the chart's summary show them (never a negative zero)."""
    show = lambda v, places: None if v is None else round(v, places) + 0.0  # noqa: E731
    return {**{k: show(v, 2) for k, v in zip(FACTORS, fit["coef"][1:])}, "alpha": show(fit["coef"][0] * 12, 1), "alpha_t": show(fit["t"][0], 1),
            "r2": show(fit["r2"], 2), "months": fit["n"]}


def _factor_convention(n):
    return (f"Least squares over {n} months: return in U.S. dollars minus the 1-month Treasury bill, on the five Fama-French factors and momentum. "
            "Alpha = 12 x monthly intercept, percent a year. t = estimate / standard error; beyond about 2 it is unlikely to be chance")


def _lag_note(end):
    return f"Factors run to {_month_end(end):%B %Y}: the library publishes each month several weeks after it ends."


MAX_ROWS = 20
CHOOSE_HOLDINGS = "Choose the region of the stocks it holds."
NO_DIVIDENDS = "price index, dividends not included, which lowers its alpha"


def factor_exposures(symbols=FACTOR_DEFAULT, window="36M", region="auto", **_):
    """One row per symbol: its loading on each factor over the latest window, alpha, its t-statistic, R2 and the months used."""
    n, reg = _window(window), _region(region)
    syms = C._syms(symbols or FACTOR_DEFAULT, 500) or C._syms(FACTOR_DEFAULT)
    syms, beyond = syms[:MAX_ROWS], syms[MAX_ROWS:]
    good = [s for s in syms if _regressable(s)]
    if not good:
        raise C.CompositeError("Give stocks, funds or stock indices: currencies, futures, coins and yields are not set against stock factors.", kind="input")
    regions, funds = _by_listing(good) if reg == "auto" else (dict.fromkeys(good, reg), [])
    wanted = list(dict.fromkeys(r for r in regions.values() if r))
    if not wanted and funds:
        raise C.CompositeError(f"{', '.join(funds)}: a fund listed outside the U.S. is not matched to factors by its listing. {CHOOSE_HOLDINGS}", kind="input")
    if not wanted:
        raise C.CompositeError(f"The Fama-French library has no regional factors for {', '.join(good)}: choose a region.", kind="input")
    tables, failed = {}, None
    with C.cf.ThreadPoolExecutor(max_workers=4) as ex:
        for r, fut in [(r, ex.submit(factor_table, r)) for r in wanted]:
            try:
                tables[r] = fut.result()
            except C.CompositeError as e:
                C.partial_from(e, f"Fama-French factors, {REGIONS[r]}")
                failed = e
    if not tables:
        raise failed
    first = min(_month_shift(max(t), 1 - n) for t in tables.values())
    asked = [s for s in good if regions[s] in tables]
    rets, currency, blind, empty = _usd_returns(asked, first)
    rows, short, ends = [], [], []
    for s in syms:
        row = {"symbol": s, "region": REGIONS.get(regions.get(s), ""), **dict.fromkeys(FACTORS), "alpha": None, "alpha_t": None, "r2": None, "months": None, "to": None}
        rows.append(row)
        table = tables.get(regions.get(s))
        if s not in rets or not table:
            continue
        end = max(table)
        fit = exposure(rets[s], table, end, n)
        if fit is None:
            have = sum(_month_shift(end, -i) in rets[s] for i in range(n))
            short.append(f"{s} ({have})")
            continue
        ends.append(end)
        row.update(_figures(fit), to=_month_end(end).isoformat())
    if not ends and len(empty) == len(asked):
        raise C.CompositeError(f"Yahoo Finance returned no prices for {', '.join(empty)}.", kind="not_covered")
    if not ends:
        raise C.CompositeError(f"None of these has {n} months of returns up to {_month_end(max(max(t) for t in tables.values())):%B %Y}, the latest month of the factors.", kind="not_covered")
    notes = [_lag_note(max(ends))]
    foreign = sorted({currency[s] for s in rets if currency.get(s) not in (None, "USD")})
    if foreign:
        notes.append(f"Returns in {', '.join(foreign)} are converted to U.S. dollars at each month's last rate, because every factor file is in dollars.")
    if short:
        notes.append(f"Left blank, months of returns out of the {n} needed: {', '.join(short)}.")
    if empty:
        notes.append(f"Left blank, Yahoo Finance returned no prices: {', '.join(empty)}.")
    price = [s for s in rets if not C.is_security(s) and C.INDEX_BASIS.get(s) == "price"]
    if price:
        notes.append(f"{', '.join(price)}: {NO_DIVIDENDS}.")
    if blind:
        notes.append(f"Left blank, no currency or exchange rate just now: {', '.join(blind)}.")
    if funds:
        notes.append(f"Left blank, funds listed outside the U.S., whose listing does not say what they hold (choose the region of their stocks): {', '.join(funds)}.")
    no_region = [s for s in good if not regions[s] and s not in funds]
    if no_region:
        notes.append(f"Left blank, no regional factors for this listing (choose a region): {', '.join(no_region)}.")
    other = [s for s in syms if s not in good]
    if other:
        notes.append(f"Left blank, not a stock, fund or stock index: {', '.join(other)}.")
    if beyond:
        notes.append(f"Only the first {MAX_ROWS} symbols are shown. Left out: {', '.join(beyond[:10])}{f' and {len(beyond) - 10} more' if len(beyond) > 10 else ''}.")
    if reg == "auto":
        notes.append("The region follows the listing: a U.S.-listed fund of foreign stocks is set against U.S. factors unless you choose its region.")
    return {"results": rows, "as_of": _month_end(max(ends)).isoformat(), "sources": [*(factor_source(r) for r in tables), YAHOO_TOTAL], "notes": notes,
            "convention": _factor_convention(n)}


def factor_history(symbol="QQQ", window="36M", region="auto", range="10Y", **_):
    """One symbol's loadings, alpha and R2, estimated again each month over the window ending there."""
    n, reg = _window(window), _region(region)
    sym = (C._syms(symbol, 1) or ["QQQ"])[0]
    rng = str(range or "10Y").strip().upper()
    if rng not in C.MONTHLY_RANGES:
        raise C.CompositeError(f"Choose a range: {', '.join(C.MONTHLY_RANGES)}.", kind="input")
    if not _regressable(sym):
        raise C.CompositeError("Give a stock, a fund or a stock index: currencies, futures, coins and yields are not set against stock factors.", kind="input")
    by_listing = reg == "auto"
    if by_listing:
        regions, funds = _by_listing([sym])
        if funds:
            raise C.CompositeError(f"{sym} is a fund listed outside the U.S., and its listing does not say what it holds. {CHOOSE_HOLDINGS}", kind="input")
        reg = regions[sym]
    if not reg:
        raise C.CompositeError(f"The Fama-French library has no regional factors for {sym}: choose a region.", kind="input")
    table = factor_table(reg)
    end = max(table)
    show = min(table) if rng == "MAX" else max(min(table), _month_shift(end, 1 - 12 * C.RANGE_YEARS[rng]))
    rets, currency, blind, empty = _usd_returns([sym], _month_shift(show, 1 - n))
    if empty:
        raise C.CompositeError(f"Yahoo Finance returned no prices for {sym}.", kind="not_covered")
    if blind:
        raise C.CompositeError(f"{sym}: no currency or exchange rate just now, so its returns cannot be put in dollars.", kind="upstream")
    months, m = [], show
    while m <= end:
        months.append(m)
        m = _month_shift(m, 1)
    fits = [exposure(rets[sym], table, m, n) for m in months]
    have = [i for i, f in enumerate(fits) if f]
    if not have:
        raise C.CompositeError(f"{sym} has no {n} months of returns in a row up to {_month_end(end):%B %Y}, the latest month of the factors.", kind="not_covered")
    last, day = fits[have[-1]], _month_end(months[have[-1]])
    months, fits = months[have[0]:], fits[have[0]:]
    x = [_month_end(m).isoformat() for m in months]

    def line(label, values, color, axis, fmt, extra, width=1.6):
        return {"type": "scatter", "mode": "lines", "name": label, "x": x, "y": values, "yaxis": axis, "connectgaps": False, "line": {"color": color, "width": width},
                "hovertemplate": "%{y:" + fmt + "}<extra>" + extra + "</extra>"}
    colors = [C.PALETTE[i] for i in (0, 1, 2, 3, 4, 6)]
    now = _figures(last)
    traces = [line(f"{name} {now[k]:+.2f}", [None if f is None else round(f["coef"][i + 1], 3) for f in fits], colors[i], "y", "+.2f", name, 2.2 if i == 0 else 1.6)
              for i, (k, name) in enumerate(FACTORS.items())]
    traces.append(line(f"Alpha {now['alpha']:+.1f}%/yr", [None if f is None else round(f["coef"][0] * 12, 2) for f in fits], C.INK["text2"], "y2", "+.1f", "Alpha (%/yr)"))
    traces.append(line("R²" + ("" if now["r2"] is None else f" {now['r2']:.2f}"), [None if f is None or f["r2"] is None else round(f["r2"], 3) for f in fits],
                       C.INK["muted"], "y3", ".2f", "R²"))
    lay = C._layout(True)
    base = dict(lay["yaxis"])
    title = lambda t: {"text": t, "font": {"size": 10}}  # noqa: E731
    lay["yaxis"].update(domain=[0.42, 1], title=title("Loading"))
    lay["yaxis2"] = dict(base, domain=[0.2, 0.36], title=title("Alpha"), ticksuffix="%", nticks=4)
    lay["yaxis3"] = dict(base, domain=[0, 0.14], title=title("R²"), range=[0, 1.02], nticks=3)
    lay["xaxis"].update(anchor="y3")
    note = f"{sym} · {REGIONS[reg]} factors · {n}M rolling · through {day:%b %Y}"
    lay["annotations"] = [dict(C._note(note), name="panel", y=0.415, yanchor="top")]
    notes = [_lag_note(end)]
    if currency[sym] != "USD":
        notes.append(f"Returns in {currency[sym]} are converted to U.S. dollars at each month's last rate, because every factor file is in dollars.")
    if by_listing and (C._meta([sym]).get(sym) or {}).get("type") in FUND_TYPES:
        notes.append(f"{sym} is set against the factors of its listing, {REGIONS[reg]}: for a fund of foreign stocks choose the region of what it holds.")
    if not C.is_security(sym) and C.INDEX_BASIS.get(sym) == "price":
        notes.append(f"{sym}: {NO_DIVIDENDS}.")
    if have[0]:
        notes.append(f"The line starts in {_month_end(months[0]):%B %Y}: before that there are not {n} months of returns in a row.")
    if any(f is None for f in fits):
        notes.append("The line breaks where a month of the window has no month-end price.")
    return {"data": traces, "layout": lay, "as_of": day.isoformat(), "sources": [factor_source(reg), YAHOO_TOTAL], "notes": notes, "convention": _factor_convention(n),
            "summary": {"symbol": sym, "region": REGIONS[reg], **now},
            "units": {**dict.fromkeys(FACTORS, "loading"), "alpha": "percent a year", "alpha_t": "ratio", "r2": "ratio", "months": "count"},
            "controls": {"freq": "monthly", "ranges": C.MONTHLY_RANGES, "range": rng}}


def static_sources(name, p):
    if name in ("factor_exposures", "factor_history"):
        p = p or {}
        reg = str(p.get("region") or "auto").lower()
        if reg == "auto":
            asked = C._syms(p.get("symbols") or FACTOR_DEFAULT, MAX_ROWS) if name == "factor_exposures" else C._syms(p.get("symbol") or "QQQ", 1)
            found = list(dict.fromkeys(r for r in map(region_of, asked) if r))
            return [*(factor_source(r) for r in found or [None]), YAHOO_TOTAL]
        return [factor_source(reg), YAHOO_TOTAL]
    if name == "fx_rate_diff":
        return fx_sources(str((p or {}).get("pair") or "EURUSD").upper())
    return [YAHOO, TBILL] if name == "risk_stats" else [YAHOO]
