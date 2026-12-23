"""Market heatmap (/x/heatmap): a treemap of U.S. large caps grouped by GICS sector, tile size = market value, colour =
return over the chosen horizon.

Universes: "leaders" = 5 large S&P 500 members from each of the 11 GICS sectors (55 stocks, a curated list, not the
index); "megacaps" = the 20 largest of those by current market value; "sectors" = the 11 SPDR Select Sector ETFs, tiles
equal in size (an ETF's assets are not a sector's weight). Returns follow the market boards (boards.py perf_bars): Yahoo
Finance daily closes, 1D from the previous close, longer horizons from the close on or before the horizon date, total
return (distributions reinvested) for a set of stocks and funds. Market value = Yahoo Finance company profile market
cap (refreshed weekly), converted to U.S. dollars at the latest rate. A sector tile is the cap-weighted return of its
members (sum of cap x return / sum of cap; equal-weighted mean for equal tiles); the top tile is the same over all.
A stock without a return or a market cap is left out and named, never sized by a guess.
"""

import datetime as dt

import composite as C

SECTORS_LEADERS = (
    ("Information Technology", ("AAPL", "MSFT", "NVDA", "AVGO", "ORCL")),
    ("Financials", ("BRK-B", "JPM", "V", "MA", "BAC")),
    ("Health Care", ("LLY", "UNH", "JNJ", "ABBV", "MRK")),
    ("Consumer Discretionary", ("AMZN", "TSLA", "HD", "MCD", "BKNG")),
    ("Communication Services", ("GOOGL", "META", "NFLX", "TMUS", "DIS")),
    ("Industrials", ("GE", "CAT", "RTX", "UBER", "UNP")),
    ("Consumer Staples", ("WMT", "COST", "PG", "KO", "PEP")),
    ("Energy", ("XOM", "CVX", "COP", "EOG", "SLB")),
    ("Utilities", ("NEE", "SO", "DUK", "CEG", "SRE")),
    ("Real Estate", ("PLD", "AMT", "EQIX", "WELL", "SPG")),
    ("Materials", ("LIN", "SHW", "ECL", "FCX", "NEM")),
)
SECTOR_ETFS = (("XLK", "Information Technology"), ("XLF", "Financials"), ("XLV", "Health Care"), ("XLY", "Consumer Discretionary"),
               ("XLC", "Communication Services"), ("XLI", "Industrials"), ("XLP", "Consumer Staples"), ("XLE", "Energy"),
               ("XLU", "Utilities"), ("XLRE", "Real Estate"), ("XLB", "Materials"))
LEADERS = [s for _, syms in SECTORS_LEADERS for s in syms]
SECTOR_OF = {s: sec for sec, syms in SECTORS_LEADERS for s in syms}
MEGACAPS_N = 20
UNIVERSES = {"leaders": "S&P 500 sector leaders (5 per GICS sector)", "megacaps": f"S&P 500 megacaps ({MEGACAPS_N} largest sector leaders)",
             "sectors": "SPDR Select Sector ETFs"}
UNIVERSE_OPTIONS = [{"label": "Sector leaders", "value": "leaders"}, {"label": "Megacaps", "value": "megacaps"}, {"label": "Sector ETFs", "value": "sectors"}]
PERIODS = ("1D", "1W", "1M", "3M", "YTD", "1Y")
CLIP = {"1D": 3.0, "1W": 5.0, "1M": 10.0, "3M": 15.0, "YTD": 20.0, "1Y": 30.0}     # colour saturates at +/- this many percent
COLORSCALE = [[0.0, "#b71c1c"], [0.5, "#2a2a2d"], [1.0, "#16803c"]]
ROOT_ID = "root"
TTL_S = 300


def static_sources(name=None, p=None):
    u = str((p or {}).get("universe") or "leaders").strip().lower()
    syms = [s for s, _ in SECTOR_ETFS] if u == "sectors" else LEADERS
    return [C.yahoo_source(syms, "delayed daily closes" if u == "sectors" else "delayed daily closes and company profile market cap")]


def _w_mean(pairs):
    """sum(w x r) / sum(w) over (weight, return) pairs with a positive total weight, else None."""
    tw = sum(w for w, _ in pairs)
    return sum(w * r for w, r in pairs) / tw if pairs and tw > 0 else None


def build_treemap(items, period, size_mode="mcap", universe_label="S&P 500 sector leaders", as_of=None):
    """Plotly treemap of items [{symbol, name, sector, ret (fraction), mcap_usd (USD bn)}]: root -> sector -> stock.

    size_mode "mcap": tile = market cap, sector and top returns cap-weighted; "equal": every tile the same, plain means.
    A row without a return, or (mcap mode) without a positive market cap, is left out (listed in "dropped").
    Values are whole USD millions (mcap) or tile counts (equal), so every parent is exactly the sum of its children."""
    period = str(period or "1D").upper()
    equal = size_mode == "equal"
    kept, dropped = [], []
    for it in items or []:
        r, m = C.num(it.get("ret")), C.num(it.get("mcap_usd"))
        if r is None or (not equal and (m is None or m <= 0)):
            dropped.append(it.get("symbol") or "?")
            continue
        kept.append(dict(it, ret=r, mcap_usd=m))
    if not kept:
        raise C.CompositeError("No returns and market values to draw right now.")

    def weight(it):
        return 1.0 if equal else it["mcap_usd"]

    def size(it):
        return 1 if equal else max(1, int(round(it["mcap_usd"] * 1000)))

    groups = {}
    for it in kept:
        groups.setdefault(it.get("sector") or "", []).append(it)
    ids, labels, parents, values, colors, text, hover, custom = [], [], [], [], [], [], [], []

    def add(id_, label, parent, value, ret_pct, txt, hov, cd):
        for lst, v in ((ids, id_), (labels, label), (parents, parent), (values, value), (colors, round(ret_pct, 4)),
                       (text, txt), (hover, hov), (custom, cd)):
            lst.append(v)

    def cap_txt(v_bn):
        return "" if equal else f"<br>Market cap ${v_bn:,.0f} bn" if v_bn >= 10 else f"<br>Market cap ${v_bn:,.1f} bn"

    total_ret = _w_mean([(weight(it), it["ret"]) for it in kept]) * 100
    total_val = sum(size(it) for it in kept)
    total_bn = 0.0 if equal else sum(it["mcap_usd"] for it in kept)
    add(ROOT_ID, universe_label, "", total_val, total_ret, f"{total_ret:+.2f}%",
        f"<b>{universe_label}</b><br>{period}: {total_ret:+.2f}% ({'equal-weighted' if equal else 'cap-weighted'}){cap_txt(total_bn)}", "")
    for sector, members in groups.items():
        parent = ROOT_ID
        if sector:
            sec_ret = _w_mean([(weight(it), it["ret"]) for it in members]) * 100
            sec_bn = 0.0 if equal else sum(it["mcap_usd"] for it in members)
            parent = "sector:" + sector
            add(parent, sector, ROOT_ID, sum(size(it) for it in members), sec_ret, f"{sec_ret:+.2f}%",
                f"<b>{sector}</b><br>{period}: {sec_ret:+.2f}% ({'equal-weighted' if equal else 'cap-weighted'}){cap_txt(sec_bn)}", "")
        for it in members:
            pct = it["ret"] * 100
            name = it.get("name") or it["symbol"]
            add(it["symbol"], it["symbol"], parent, size(it), pct, f"{pct:+.2f}%",
                f"<b>{it['symbol']}</b> {name}<br>{period}: {pct:+.2f}%{'' if equal else cap_txt(it['mcap_usd'])}", it["symbol"])
    clip = CLIP.get(period, 10.0)
    trace = {
        "type": "treemap", "branchvalues": "total", "ids": ids, "labels": labels, "parents": parents, "values": values,
        "customdata": custom, "text": text, "hovertext": hover, "hovertemplate": "%{hovertext}<extra></extra>",
        "texttemplate": "<b>%{label}</b><br>%{text}", "textposition": "middle center",
        "textfont": {"color": C.INK["text"]}, "pathbar": {"visible": True, "textfont": {"size": 11}}, "tiling": {"pad": 2},
        "marker": {"colors": colors, "colorscale": COLORSCALE, "cmin": -clip, "cmax": clip, "cmid": 0, "showscale": False,
                   "line": {"color": C.INK["surface"], "width": 1}},
    }
    lay = C._layout(False, hovermode="closest")
    lay["margin"] = {"l": 2, "r": 2, "t": 2, "b": 20}
    lay["meta"] = {"clickParam": "__open"}                          # a click on a stock opens it (widgets.js)
    note = f"{universe_label} · {'equal tiles' if equal else 'size = market cap (USD)'} · colour = {period} return, ±{clip:g}% scale"
    if as_of:
        note += f" · as of {str(as_of)[:10]}"
    lay["annotations"] = [{"text": note, "xref": "paper", "yref": "paper", "x": 0, "y": 0, "xanchor": "left", "yanchor": "top",
                           "yshift": -2, "showarrow": False, "font": {"color": C.INK["muted"], "size": 10}}]
    return {"data": [trace], "layout": lay, "results": kept, "dropped": dropped}


def _returns(syms, period):
    """{symbol: (ret fraction or None, last close, last bar date)} as the market boards compute them (perf_bars)."""
    hist = C.history(syms, dt.date.today() - dt.timedelta(days=410))
    basis, divs, pcs = C.returns_basis(syms), getattr(hist, "divs", {}), getattr(hist, "prev_close", {})
    out = {}
    for s in syms:
        ser = hist.get(s) or []
        if len(ser) < 2:
            out[s] = (None, None, ser[-1][0] if ser else None)
            continue
        if period == "1D" and pcs.get(s):
            r = C.day_return(ser, pcs[s])          # None when the session before has no known close
        else:
            r = C._ret(C.total_return(ser, divs.get(s)) if basis == "total" else ser, period)
        out[s] = (r, C.num(ser[-1][1]), ser[-1][0])
    return out, basis


def _caps(syms):
    """({symbol: market cap in USD bn}, {symbol: name}) from Yahoo company profiles (minor-unit currencies handled)."""
    prof = C._profiles(syms)
    fx = C._usd_rates({(prof.get(s) or {}).get("currency") for s in syms} - {None})
    caps, names = {}, {}
    for s in syms:
        p = prof.get(s) or {}
        names[s] = p.get("name") or s
        mc, ccy = C.num(p.get("market_cap")), p.get("currency")
        rate = fx.get(ccy) if ccy else None
        if rate and ccy in C.MINOR_UNITS:          # Yahoo reports market cap in the major unit even when prices are in pence
            rate = rate / C.MINOR_UNITS[ccy][1]
        caps[s] = mc * rate / 1e9 if mc and mc > 0 and rate else None
    return caps, names


def heatmap(universe="leaders", period="1D", **_):
    """Treemap of U.S. large caps by sector: size = market cap, colour = return over the period."""
    u = str(universe or "leaders").strip().lower()
    per = str(period or "1D").strip().upper()
    if u not in UNIVERSES:
        raise C.CompositeError(f"Choose a universe: {', '.join(UNIVERSES)} (got '{universe}').", kind="input")
    if per not in PERIODS:
        raise C.CompositeError(f"Choose a period: {', '.join(PERIODS)} (got '{period}').", kind="input")

    def run():
        if u == "sectors":
            syms = [s for s, _ in SECTOR_ETFS]
            caps, names = {}, {s: f"{sec} Select Sector SPDR" for s, sec in SECTOR_ETFS}
            sector = {s: "" for s in syms}
            label = {s: sec for s, sec in SECTOR_ETFS}
        else:
            caps, names = _caps(LEADERS)
            syms = LEADERS
            if u == "megacaps":
                syms = sorted((s for s in LEADERS if caps.get(s)), key=lambda s: -caps[s])[:MEGACAPS_N]
                if not syms:
                    raise C.CompositeError("Yahoo Finance returned no market caps for S&P 500 leaders right now.", kind="upstream")
            sector, label = SECTOR_OF, {}
        rets, basis = _returns(syms, per)
        items = [{"symbol": s, "name": label.get(s) or names.get(s) or s, "sector": sector.get(s) or "", "price": rets[s][1],
                  "mcap_usd": caps.get(s), "ret": rets[s][0], "as_of": rets[s][2]} for s in syms]
        as_of = C.newest_date([it["as_of"] for it in items if it["ret"] is not None])
        fig = build_treemap(items, per, "equal" if u == "sectors" else "mcap",
                            UNIVERSES[u] + (" (equal-weighted)" if u == "sectors" else ""), as_of)
        out = {"data": fig["data"], "layout": fig["layout"],
               "results": [{k: it.get(k) for k in ("symbol", "name", "sector", "price", "mcap_usd", "ret", "as_of")} for it in fig["results"]],
               "sources": static_sources(None, {"universe": u}),
               "convention": C.CONVENTION_SHORT[basis] + (" · tiles equal in size (equal-weighted)" if u == "sectors"
                                                          else " · tile size = market cap in USD bn (Yahoo profile), sector = cap-weighted return"),
               "controls": {"period": per, "universe": u}}
        if fig["dropped"]:
            unsure = [s for s in fig["dropped"] if per == "1D" and rets[s][1] is not None and rets[s][0] is None]
            other = [s for s in fig["dropped"] if s not in unsure]
            out["notes"] = [f"Left out ({why}): {', '.join(names_)}" for why, names_ in
                            (("the close of the session before could not be confirmed", unsure), ("no return or market cap right now", other)) if names_]
        if as_of:
            out["as_of"] = as_of
        else:
            out["as_of_na"] = "No dated price bars for these symbols right now."
        return out
    return C.cached(("heatmap", u, per), TTL_S, run)
