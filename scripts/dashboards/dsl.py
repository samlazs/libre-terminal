"""Dashboard spec DSL helpers, shared group parameters, and sections."""

from __future__ import annotations

# ------------------------------------------------------------------ spec DSL
def W(ep, w=None, h=None, provider=None, chart=False, params=None, title=None, groups=None, compact=None, view=None, manual=None, sort=None, since=None, cols=None, plot=None, wid=None, only=None,
      tparam=None, mk=None, at=None):
    """at=(x, y) places a card in a row at absolute grid coordinates. Omit for automatic placement.
    sort="date:asc" opens the table sorted that way; since="today" (with sort on a date) hides rows before today.
    tparam: {"param": name, "labels": {VALUE: label}}: the title ends with the parameter's current value, e.g. "(E-mini S&P 500)"
    for ES and "(CL)" once the owner types CL (a fixed "(E-mini S&P 500)" was wrong after a change; review F3).
    cols: the columns this card shows first (overrides the endpoint preset in terminal/columns.py).
    plot: open the table as a chart, {"x": field, "ys": [fields], "split": field, "type": line|step|bar|area|scatter}.
    wid: pin a specific backend widgetId when multiple widgets share an endpoint.
    only: the providers the card's Source menu offers (a commodity curve is not on Cboe or Deribit).
    mk: the markets (static/widgets.js marketOf) the card has data for; for a ticker of another market the page folds it away and says so."""
    return {"ep": ep, "w": w, "h": h, "provider": provider, "chart": chart, "params": params or {}, "title": title, "groups": groups, "compact": compact,
            "view": "chart" if plot else view, "manual": manual, "sort": sort, "since": since, "cols": cols, "plot": plot, "wid": wid, "only": only, "tparam": tparam, "mk": mk,
            **({"at": at} if at is not None else {})}


def CURVE(symbol, title, w=20, h=16):
    """A futures curve drawn as a curve: price by expiry, nearest contract first."""
    return W("derivatives/futures/curve", w, h, provider="yfinance", params={"symbol": symbol}, title=title, plot={"x": "expiration", "ys": ["price"], "split": "", "type": "line"},
             only=["yfinance"])          # the endpoint's Cboe (VX) and Deribit (crypto) curves do not list commodities (review C3)

# The economic calendar people read: event names, consensus, previous, actual; upcoming events first, from today.
# Investing.com (terminal/econcal.py); Nasdaq, which lists each day's releases under the next day, stays in the Source menu.
# The card's Days chips choose the window (the view lists those days only), so no "from today" filter in the page.
ECON_CAL = dict(sort="date:asc")
# The earnings calendar the same way: Investing.com (terminal/earncal.py), Nasdaq in the Source menu; largest companies
# first within a day (as the view sends them).
EARN_CAL = dict(sort="report_date:asc")


def HIST(ep, w=20, h=16, start="2010-01-01", **params):
    """An official series of the dashboard's country as a line since `start` (the table stays one press away)."""
    return W(ep, w, h, params=dict(start_date=start, **params), plot={"x": "date", "ys": ["value"], "split": "country", "type": "line"})


def M(preset, w=20, h=16, **kw):
    """Curated economic chart (a named set of FRED series)."""
    return W("x:macro_chart", w, h, params=dict(preset=preset, **kw))

def C(group, fact, w=20, h=18, period=None, **kw):
    """One reported figure across a peer group, from SEC filings."""
    return W("x:compare", w, h, params=dict(group=group, fact=fact, **({"period": period} if period else {}), **kw))


def LIB(title, selectors, w=40, h=26, groups=None, first=None):
    """One card holding a whole family of datasets, with a picker (instead of pages of near-identical cards).

    A selector prefixed "rest:" ("rest:usda/*") only takes what this dashboard has not placed yet.
    `first` names the endpoint the card opens on (the most useful dataset of the family, not the alphabetical first)."""
    spec = W("lib:" + title, w, h, title=title, groups=groups)
    spec["library"] = selectors
    spec["first"] = first
    return spec


def METRICS(symbols, title, w=20, h=16):
    """Valuation, growth and margin comparison for a list of tickers."""
    return W("equity/fundamental/metrics", w, h, provider="yfinance", params={"symbol": symbols}, title=title, groups=[])


# analyst actions (upgrades, downgrades, target changes): newest first, the columns a desk reads
ANALYST_ACTIONS = dict(sort="published_date:desc", cols=["published_date", "analyst_firm", "rating_current", "rating_previous", "price_target",
                                                        "price_target_previous", "price_target_action"])


def MOVERS(h):
    """U.S. movers from Nasdaq (V5 has no Yahoo losers / most-active lists; its only gainers list is TMX's): gainers,
    losers and most active, each with the session (regular, pre-market, after-hours) on the card."""
    return [W("nasdaq/markets/movers", w, h, provider="nasdaq", params={"category": cat, "asset_class": "stocks", "session": "market", "limit": 25}, title=title)
            for w, cat, title in ((13, "most_advanced", "Top gainers (Nasdaq)"), (14, "most_declined", "Top losers (Nasdaq)"),
                                  (13, "most_active_share_volume", "Most active (Nasdaq, shares)"))]


def X(name, w=None, h=None, title=None, groups=None, cols=None, mk=None, **params):
    return W("x:" + name, w, h, params=params, title=title, groups=groups, cols=cols, mk=mk)


def NEWS(w=None, h=None, title=None, groups=None, compact=None, prefs=None, **params):
    """Ranked or monitor headlines (terminal/news.py): subject="symbol" follows the dashboard ticker, "country" its country,
    "market" the whole market; mode="monitor" lists newest first (the situation room), "themes" sorts the day under rates, macro, companies...
    prefs: how the card opens (static/news.js), {"list": True} on the reader's own list."""
    return dict(W("x:news", w, h, params=params, title=title, groups=groups, compact=compact), news=prefs)


def OVB(preset, h):
    """A Markets Summary > Overview board: five columns fit a third of the screen (14 of 17 clipped Symbol/Ccy; review F1).
    Yields keep Chg (basis points), currencies their quote convention."""
    cols = ["name", "pair_last", "chg_pct", "ytd"] if preset == "fx" else \
        ["name", "price", "chg", "chg_pct", "ytd"] if preset == "fixed_income" else ["name", "price", "chg_pct", "w1", "ytd"]
    return W("x:board", None, h, params={"preset": preset}, cols=cols)


def WATCH(w=None, h=None):
    """The user's own watchlist (lists are kept in the saved state, edited on the card)."""
    return X("watchlist", w, h, groups=[])


HYPERSCALERS = "MSFT,GOOGL,AMZN,META,ORCL"


def T(name, rows=None, auto=None, columns=None, cols=2, groups=None, h=None, whole=False):
    # whole: never split when long (a split renames the cards of a tab people already use)
    return {"name": name, "whole": whole, "rows": rows or [], "auto": auto or [], "columns": columns, "cols": cols, "groups": groups, "h": h}


def STACKS(top, *columns):
    """One row across the page and, under it, columns of cards: [(width, [specs])]. Returned as one row of cards with their places."""
    y0, x, out = max((s["h"] for s in top), default=0), 0, []
    for s in top:
        out.append(dict(s, at=(x, 0)))
        x += s["w"]
    x = 0
    for width, specs in columns:
        y = y0
        for s in specs:
            out.append(dict(s, w=width, at=(x, y)))
            y += s["h"]
        x += width
    return [out]


# The words of a page's description P(). A person picks TOPICS and REGIONS; WAYS come with the card that describes them (static/pages.js).
TOPICS = ("shares", "funds", "bonds", "fx", "commodities", "crypto", "options", "economy", "politics")
WAYS = ("trade", "news", "research", "income", "picture", "data")
REGIONS = ("us", "canada", "nordic", "euro", "world")


def P(who, line, where=""):
    """What a page is about, for the choice of pages (static/pages.js). Every tab of a dashboard has one, in about={"Tab name": P(...)}.
    who: "bonds 2, shares 3 research": shown to people who follow bonds and want to see more than the essentials (1 essentials, 2 more, 3 all details),
         and to people who follow shares, want all details and work by research. "all": whatever they follow.
    where: only for people who follow one of these markets ("" for everybody). line: what the page is for, in one plain sentence."""
    ways = []
    for one in who.split(","):
        topic, level, *how = one.split()
        if topic not in (*TOPICS, "all") or level not in ("1", "2", "3") or set(how) - set(WAYS):
            raise ValueError(f"no such description of a page: {one.strip()!r}")
        ways.append([topic, int(level), how])
    if set(where.split()) - set(REGIONS):
        raise ValueError(f"no such market: {where!r}")
    return {"for": ways, "where": where.split(), "line": line}


def D(did, name, section, desc, tabs, groups=None, more=None, about=None):
    return {"id": did, "name": name, "section": section, "desc": desc, "tabs": tabs, "groups": groups or [], "more": more or [], "about": about or {}}


SYMBOL = {"name": "Symbol", "paramName": "symbol", "value": "AAPL"}
# Company > Estimates: which earnings report the scorecard and the release show (latest unless picked); the choices are the
# company's own reports, and a new company starts again on its latest
REPORT = {"name": "Report", "paramName": "report", "value": "", "optionsEndpoint": "/x/earnings_reports", "optionsParams": {"symbol": "$symbol"},
          "resetWith": "Symbol"}
COUNTRY = {"name": "Country", "paramName": "country", "value": "united_states", "options": "countries"}
MACRO_COUNTRY = {"name": "Country", "paramName": "country", "value": "united_states", "options": "macro"}

SECTIONS = [
    ("overview", "Overview"), ("equities", "Equities"), ("funds", "Indices, ETFs & Funds"), ("rates", "Rates & Credit"), ("derivatives", "Derivatives"),
    ("fx", "Currencies"), ("commodities", "Commodities & Energy"), ("crypto", "Crypto"), ("macro", "Macro & Economy"), ("policy", "Government & Regulation"),
    ("research", "News & Research"),
]

PERF = lambda syms, period="YTD", **kw: X("performance", symbols=syms, period=period, **kw)  # noqa: E731
