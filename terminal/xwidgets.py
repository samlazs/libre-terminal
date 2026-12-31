"""Widget definitions for the Terminal's own composite views (same schema the OpenBB backends use)."""

import datetime

import cds
import columns
import cryptovol
import econcal
import heatmap
import keydev
import multpl
import news
import policy_path
from composite import MEASURE_OPTIONS, BOARD_OPTIONS, COUNTRY_OPTIONS, CURVE_SHORT, DAILY_10Y, FACT_OPTIONS, FX_MATRIX, GROUP_OPTIONS, MACRO_OPTIONS, PLAIN_COUNTRY_OPTIONS, POLICY_OPTIONS
from composite.equity import fundamental_chart, ratios, revisions, scatter, statement_fx, transcripts

PERIODS = [{"label": p, "value": p} for p in ("1D", "1W", "1M", "3M", "YTD", "1Y")]
LONG_PERIODS = [{"label": p, "value": p} for p in ("1M", "3M", "6M", "YTD", "1Y", "3Y", "5Y", "10Y")]
COMPARE = [{"label": p + " ago", "value": p} for p in ("1M", "3M", "6M", "1Y", "2Y", "5Y")]
YAHOO = ["Yahoo Finance"]
CURVE_SOURCE_NAMES = ["US Treasury", "Federal Reserve", "ECB", "Bundesbank", "Banque de France", "Banco de España", "Bank of England", "SNB", "Japan MoF",
                      "Bank of Canada", "RBA", "Riksbank", "Norges Bank", "ChinaBond", "MAS", "Tesouro Direto", "OECD", "CNBC"]
# Control strip chips (always visible on the card, remembered per card without editing the tab). "range" options come from
# the answer's controls (they depend on the frequency of the series shown); a param strip uses the parameter's options.
RANGE_STRIP = {"param": "range", "kind": "range"}
# text cells coloured by their value (table.js renderFn "textClass"): the economic calendar's importance
IMPORTANCE_CLASSES = {"High": "imp-high", "Medium": "imp-med", "Low": "imp-low", "Holiday": "imp-hol"}
YES_NO = [{"label": "Hide", "value": "no"}, {"label": "Show", "value": "yes"}]
BOND_PARAMS = [{"paramName": "company", "label": "Company / CUSIP", "value": "AAPL", "type": "text", "optional": True, "show": True,
                "description": "Ticker, company name or 9-character CUSIP; resolved to FINRA's issuer name through the SEC company name."},
               {"paramName": "issuer", "label": "FINRA issuer name", "value": None, "type": "text", "optional": True, "show": True,
                "description": "Exact part of FINRA's issuer name (for example FORD MTR CR CO); overrides the company."},
               {"paramName": "all_types", "label": "MTN, convertible, perpetual", "value": "no", "type": "text", "optional": True, "show": True,
                "description": "Medium-term-note programmes, convertibles and perpetuals are hidden by default.", "options": YES_NO},
               {"paramName": "include_old", "label": "Not traded in 45 days", "value": "no", "type": "text", "optional": True, "show": True,
                "description": "Bonds without a reported sale in the last 45 days are hidden by default.", "options": YES_NO}]
TRANSFORM_STRIP = {"param": "transform", "kind": "transform"}
PERIOD_STRIP = {"param": "period", "kind": "param"}
VIEW_STRIP = {"param": "view", "kind": "param"}
# one chip that switches a parameter between two values
SHADE_STRIP = {"param": "shade", "kind": "toggle", "on": "rec", "off": "none", "label": "Recessions",
               "tip": "Shade U.S. recessions as dated by the NBER (FRED series USREC, monthly)."}
SHADE_PARAM = {"paramName": "shade", "value": "none", "show": False}
RATE_SOURCES = {"param": "source", "options": [{"label": "OECD (FRED if OECD refuses)", "value": "auto"}, {"label": "OECD only", "value": "oecd"},
                                                {"label": "FRED (OECD series republished)", "value": "fred"}]}
RATE_HISTORY_SOURCES = {"param": "source", "options": [{"label": "10-year: daily national yields, OECD monthly elsewhere", "value": "auto"}, {"label": "OECD monthly only", "value": "oecd"},
                                                       {"label": "FRED (OECD monthly series republished)", "value": "fred"}],
                        "note": "Overnight and 3-month rates are always OECD's monthly averages."}
US_CURVE_SOURCES = {"param": "source", "options": [{"label": "Official curves + CNBC market yields", "value": "auto"}, {"label": "Official curves only", "value": "official"},
                                                   {"label": "Official only, U.S. from FRED (H.15)", "value": "fred"}],
                    "note": "The U.S. curve is the Treasury's (Federal Reserve, then FRED if it fails); other countries use their official source. "
                            "Market yields are shown apart and never enter a change."}
GLOBAL_YIELD_SOURCES = {"param": "source", "options": [{"label": "Official yields + CNBC 10Y market yield", "value": "auto"}, {"label": "Official yields only", "value": "official"}],
                        "note": "The market yield has its own columns and never enters an official change or slope."}
# offered only while the card draws a YIELD: symbol; every other symbol has one source
CHART_SOURCES = {"param": "source", "onlyFor": "YIELD:", "options": [{"label": "Yields: CNBC market, official where CNBC has gaps", "value": "auto"},
                                                                     {"label": "Yields: official closes only", "value": "official"}],
                 "note": "The line's name says which yield it draws. CNBC keeps about two years of daily bars; longer ranges and gaps use the official source."}
SRC_PARAM = {"paramName": "source", "value": "auto", "show": False}
CONSENSUS_SOURCES = {"param": "source", "options": [{"label": "Yahoo Finance (2Q + 2FY, EPS & revenue, global)", "value": "yahoo"},
                                                     {"label": "Nasdaq / Zacks (5Q + 4FY, EPS, U.S.)", "value": "nasdaq"}]}
TRANSCRIPT_SOURCES = {"param": "source", "options": transcripts.SOURCE_OPTIONS,
                      "note": "Yahoo Finance gives the newest call of any listing, with roles and times. The archive has U.S. tickers since 2005."}


def _col(field, name, kind="number", tip="", **kw):
    d = {"field": field, "headerName": name, "cellDataType": kind, "headerTooltip": tip or name, "formatterFn": None}
    d.update(kw)
    return d


def _pct(field, name, tip, heat=True):
    return _col(field, name, tip=tip, formatterFn="normalizedPercent", renderFn="heat" if heat else "greenRed")


def _lvl(field, name, tip):
    """A level in percent (a margin, a yield): no colour, green would only say it is above zero."""
    return _col(field, name, tip=tip, formatterFn="normalizedPercent")


def _bp(field, name, tip, tenths=False):
    return _col(field, name, tip=tip, suffix=" bp", renderFn="greenRed", **({"decimalPlaces": 1} if tenths else {"formatterFn": "int"}))


def _yld(field, name, tip):
    return _col(field, name, tip=tip, decimalPlaces=2, suffix="%")


def _policy(field, name, tip, us=("key", "united_states")):
    """A central bank's rate: the middle of a 25 bp target range has three decimals (4.125%), as policy.rate_text writes it.
    The Federal Reserve sets a range, so the figure of the row where us[0] is us[1] says that it is the midpoint."""
    return _col(field, name, tip=tip, decimalPlaces=2, maxDecimals=3, suffix="%", **({"word": {"field": us[0], "is": us[1], "text": "midpoint"}} if us else {}))


CLICK_SYMBOL = {"renderFn": "cellOnClick", "renderFnParams": {"actionType": "groupBy", "groupBy": {"paramName": "symbol", "valueField": "symbol"}}}
CLICK_TICKER = {"renderFn": "cellOnClick", "renderFnParams": {"actionType": "groupBy", "groupBy": {"paramName": "symbol", "valueField": "ticker"}}}
OPEN_SYMBOL = {"renderFn": "cellOnClick", "renderFnParams": {"actionType": "groupBy", "groupBy": {"paramName": "__open", "valueField": "symbol"}}}
OPEN_TICKER = {"renderFn": "cellOnClick", "renderFnParams": {"actionType": "groupBy", "groupBy": {"paramName": "__open", "valueField": "ticker"}}}
CLICK_COUNTRY ={"renderFn": "cellOnClick", "renderFnParams": {"actionType": "groupBy", "groupBy": {"paramName": "country", "valueField": "key"}}}
CLICK_DAY = {"renderFn": "cellOnClick", "renderFnParams": {"actionType": "groupBy", "groupBy": {"paramName": "day", "valueField": "pick"}}}
# a manager's other holdings (Screener > Lookup & Reference) and one insider's trades (the card of transactions on the same tab)
CLICK_MANAGER = {"renderFn": "cellOnClick", "renderFnParams": {"actionType": "groupBy", "groupBy": {"paramName": "manager_cik", "valueField": "cik"}}}
CLICK_INSIDER = {"renderFn": "cellOnClick", "renderFnParams": {"actionType": "groupBy", "groupBy": {"paramName": "insider", "valueField": "owner_cik"}}}
READ_FILING = {"renderFn": "cellOnClick", "renderFnParams": {"actionType": "groupBy", "groupBy": {"paramName": "url", "valueField": "url"}}}
CLICK_REPORT = {"renderFn": "cellOnClick", "renderFnParams": {"actionType": "groupBy", "groupBy": {"paramName": "report", "valueField": "date"}}}
# which earnings report the scorecard and the release show: the latest, or one picked from the company's own list
REPORT_PARAM = {"paramName": "report", "label": "Report", "value": "", "type": "endpoint", "optionsEndpoint": "/x/earnings_reports",
                "optionsParams": {"symbol": "$symbol"}, "optional": True, "show": True,
                "description": "Which report: the latest, or an earlier one (a click on a date in EPS surprise history does the same)."}


def _w(wid, name, desc, typ, endpoint, params, sub, source, w=20, h=14, cols=None, refetch=300000, **extra):
    d = {
        "name": name, "description": desc, "category": "Markets", "subCategory": sub, "type": typ, "widgetId": wid,
        "params": params, "endpoint": endpoint, "runButton": False, "gridData": {"w": w, "h": h}, "source": source,
        # markdown views return the text in the envelope's "content"; dataKey says so to every client that follows widgets.json
        "data": {"dataKey": {"table": "results", "markdown": "content"}.get(typ, ""), "table": {"showAll": True}}, "refetchInterval": refetch,
    }
    if cols:
        d["data"]["table"]["columnsDefs"] = cols
    d.update(extra)
    return d


def _p(name, label, value, desc="", typ="text", **kw):
    d = {"paramName": name, "label": label, "value": value, "description": desc or label, "type": typ, "optional": True, "show": True}
    d.update(kw)
    return d


SURPRISE_TIP = ("(Reported - consensus) / |consensus|. n.m. (not meaningful): the estimate is zero, or so close to it that the difference is more than "
                "ten times the estimate.")
RET_TIP = ("Price returns exclude distributions. Total returns reinvest distributions. Gross TR indices reinvest dividends "
           "before tax. Check the row basis on mixed boards. Yield changes are in basis points. Futures (=F): change of the "
           "contract named in the row, never from one contract to the next.")


def widgets():
    fed = {"tipField": "convention", "word": [{"field": "convention", "is": k, "text": v} for k, v in econcal.WORDS.items()]}      # a calendar figure whose row states its basis
    board_cols = [
        _col("name", "Name", "text", "Click a name to load it in the charts on this dashboard.", pinned="left", **CLICK_SYMBOL),
        _col("quote", "Quote", "text", "Currencies: the market quote shown under Last (USD/JPY = yen per dollar). The changes and returns are those of the "
             "currency named in the row against the dollar (+ = that currency gained), whichever way the pair is quoted."),
        _col("price", "Last", tip="Latest price (today's running bar during market hours). Yields in percent."),
        _col("chg", "Chg", tip="Change from the previous close (yields: in basis points; currencies: + = the named currency gained).", renderFn="greenRed"),
        _pct("chg_pct", "1D %", "Change from the previous close, in percent (yields: see Chg, in basis points)."),
        _col("spark", "3M trend", "text", "Closing prices over the last three months (currencies: value of the named currency, so up = stronger).", renderFn="sparkline"),
        _pct("w1", "1W", f"Over the last 7 days. {RET_TIP}"),
        _pct("m1", "1M", f"Over the last month. {RET_TIP}"),
        _pct("m3", "3M", f"Over the last three months. {RET_TIP}"),
        _pct("ytd", "YTD", f"Since the last close of the previous year. {RET_TIP}"),
        _pct("y1", "1Y", f"Over the last twelve months. {RET_TIP}"),
        _col("range52", "52W range", tip="Where the last price sits between the lowest (0) and highest (100) daily close of the last 52 weeks.", renderFn="range"),
        _col("symbol", "Ticker", "text", "Yahoo Finance symbol. Click to open it (a company opens in Company, anything else in the Markets chart).", **OPEN_SYMBOL),
        _col("stale", "Last trade", "text", "Shown when a row's last price is more than 4 days older than the rest of the board (halted, delisted or "
             "market closed): its date. That row's 1D change is left blank.", hide=True, explains=["price"], showIfAny=True),
        _col("pair_last", "Last", tip="Currencies board: the market quote and its pair (1.43 USD/CAD = 1.43 Canadian dollars per U.S. dollar).", hide=True),
        _col("pair_pct", "Quote 1D", tip="Currencies board: change of the quote as written under Last. USD/CAD up = the Canadian dollar fell. "
             "Not coloured, because up is not always good for the currency named.", formatterFn="normalizedPercent", signed=True, hide=True),
        _col("pair_ytd", "Quote YTD", tip="Currencies board: this year's change of the quote as written under Last.", formatterFn="normalizedPercent", signed=True, hide=True),
        dict(_pct("usd_pct", "vs USD 1D", "Currencies board: the named currency against the U.S. dollar since the previous 17:00 New York close "
                  "(+ = currency stronger). Empty for crosses and the dollar index."), hide=True),
        dict(_pct("usd_ytd", "vs USD YTD", "Currencies board: the named currency against the U.S. dollar this year (+ = currency stronger)."), hide=True),
        _col("low52", "52W low (close)", hide=True), _col("high52", "52W high (close)", hide=True), _col("as_of", "As of", "dateString", hide=True, explains=["price"]), _col("note", "Note", "text", hide=True, explains=["price"]),
    ]
    watch_cols = board_cols[:2] + [_col("currency", "Ccy", "text", "Trading currency (GBp = pence).")] + board_cols[2:]
    mult = dict(decimalPlaces=1, suffix="x")
    comps_cols = [
        _col("name", "Company", "text", "Click a company to make it the subject of this dashboard.", pinned="left", **CLICK_SYMBOL),
        _col("symbol", "Ticker", "text", "Yahoo Finance symbol."),
        _col("currency", "Quote CCY", "text", "Trading currency for this listing."),
        _col("report_currency", "Report CCY", "text", "Currency of this issuer's financial statements."),
        _col("mcap_usd", "Mkt cap $bn", tip="Market capitalisation in billions of U.S. dollars (converted at the latest exchange rate).", decimalPlaces=1),
        _col("ev_usd", "EV $bn", tip="Enterprise value in billions of U.S. dollars.", decimalPlaces=1),
        _col("pe", "P/E TTM", tip="Price over trailing 12-month earnings. Empty when earnings are negative.", **mult),
        _col("fwd_pe", "Fwd P/E", tip="Price over next fiscal year's consensus earnings.", **mult),
        _col("peg", "PEG", tip="Forward P/E over EPS growth in percent (the EPS growth column: latest quarter against a year earlier). Empty when that growth is zero or negative.", decimalPlaces=2, suffix="x"),
        _col("ev_ebitda", "EV/EBITDA", tip="Enterprise value over trailing EBITDA.", **mult),
        _col("ev_sales", "EV/Sales", tip="Enterprise value over trailing revenue.", **mult),
        _col("pb", "P/B", tip="Price over book value.", **mult),
        _lvl("gross_margin", "Gross m.", "Gross margin, trailing 12 months."),
        _lvl("ebitda_margin", "EBITDA m.", "EBITDA margin, trailing 12 months."),
        _lvl("op_margin", "Op. m.", "Operating margin, trailing 12 months."),
        _lvl("net_margin", "Net m.", "Net profit margin, trailing 12 months."),
        _pct("rev_growth", "Rev. growth", "Revenue growth, latest quarter against a year earlier.", heat=False),
        _pct("eps_growth", "EPS growth", "Earnings growth, latest quarter against a year earlier.", heat=False),
        _lvl("roe", "ROE", "Return on equity, trailing 12 months."),
        _col("nd_ebitda", "ND/EBITDA", tip="Net debt over EBITDA, derived from Yahoo's enterprise value: (EV - market cap) / EBITDA. Negative = net cash.", **mult),
        _lvl("div_yield", "Div. yield", "Dividend yield."),
        _col("beta", "Beta", tip="Beta against the local market (Yahoo).", decimalPlaces=2),
        _pct("ret_1y", "1Y price return", "First to last close in the last twelve months, excluding distributions.", heat=False),
        _col("currency", "Ccy", "text", "Trading currency.", hide=True), _col("note", "Note", "text"),
    ]
    comp_fields = {c["field"]: c for c in comps_cols}
    scatter_cols = [
        _col("symbol", "Ticker", "text", "Click to open Company.", pinned="left", **OPEN_SYMBOL),
        _col("name", "Company", "text"), _col("sector", "Sector", "text"), _col("currency", "Ccy", "text", "Trading currency."),
        _col("as_of", "Price date", "date", "Latest local price observation."),
        _pct("price_return", "Price return", "Local price change over the selected period, excluding dividends and FX."),
        *(dict(comp_fields[k]) for k in scatter.METRICS), dict(comp_fields["mcap_usd"]), _col("note", "Note", "text"),
    ]
    out = [
        _w("x_watchlist", "Watchlist", "Your own lists of symbols as a live quote board: last price, change, returns, 3-month trend and 52-week range. Press Edit to create lists and add or remove symbols (search by name or ticker); click a name to chart it.",
           "table", "/x/watchlist",
           [_p("list", "List", "", "Which of your watchlists this card shows."),
            {"paramName": "symbols", "value": None, "show": False}],
           "Boards", YAHOO, w=14, h=16, cols=watch_cols, symbolList="watchlist"),
        _w("x_chart", "Chart", "Chart any Yahoo Finance symbol (stocks worldwide, indices, FX, futures, crypto), FRED series (FRED:DGS10) or daily sovereign yield (YIELD:US10Y): candles with volume and 50/200-day averages, several symbols on one chart, percent change from the start, the ratio or spread of two symbols, log scale.",
           "chart", "/x/chart",
           [_p("symbol", "Symbol", "^GSPC", "Main symbol: a Yahoo Finance ticker (AAPL, 7203.T, ^GSPC, EURUSD=X, CL=F, BTC-USD), FRED:<series id>, or a government yield by country and maturity (YIELD:US10Y, YIELD:DE2Y, YIELD:JP10Y)."),
            _p("compare", "Compare with", None, "Other symbols, comma-separated (for example ^NDX,GLD, FRED:DGS10 or YIELD:DE10Y). Ratio and Spread use the first one. "
               "For a NYMEX calendar spread, enter two deliveries of CL, NG, RB or HO, nearer first (e.g. CLG27 and CLH27).", multiple=True),
            _p("view", "Show", "price", "Price overlays keep native dates. Ratios and spreads use common dates only. Indicative adds a dated spread note within one missed weekday and 72 hours. Choose percent change "
               "or the drawdown: percent below the running high within the range (prices only).", typ="tabs",
               options=[{"label": "Price", "value": "price"}, {"label": "% change", "value": "pct"}, {"label": "Ratio", "value": "ratio"}, {"label": "Spread", "value": "spread"},
                        {"label": "Indicative spread", "value": "indicative"}, {"label": "Drawdown", "value": "dd"}]),
            SHADE_PARAM,
            _p("period", "Range", "1Y", "Time range.", typ="tabs", options=[{"label": p, "value": p} for p in ("1M", "3M", "6M", "YTD", "1Y", "2Y", "3Y", "5Y", "10Y")] + [{"label": "Max", "value": "MAX"}]),
            SRC_PARAM,
            _p("studies", "Studies", "candles,volume,ma50,ma200", "Candles, volume, moving averages and log scale.", multiSelect=True,
               options=[{"label": "Candles", "value": "candles"}, {"label": "Volume", "value": "volume"}, {"label": "50-day average", "value": "ma50"},
                        {"label": "200-day average", "value": "ma200"}, {"label": "Log scale", "value": "log"}])],
           "Charts", ["Yahoo Finance", "FRED", "CNBC", "Central banks and treasuries"], w=28, h=22, raw=True,
           strip=[PERIOD_STRIP, VIEW_STRIP, SHADE_STRIP], dynamicSource=True, sourceParam=CHART_SOURCES),
        _w("x_etf_search", "Global ETF search", "Search Yahoo Finance worldwide by ETF ticker or name. Listings include the exchange and trading currency.",
           "table", "/x/etf_search", [_p("query", "ETF", "SPY", "Ticker or fund name.")], "Funds", YAHOO, w=22, h=16,
           cols=[_col("symbol", "Ticker", "text", **CLICK_SYMBOL), _col("name", "Fund", "text"),
                 _col("exchange", "Exchange", "text"), _col("currency", "Currency", "text")]),
        _w("x_comps", "Comparable Companies", "The selected company against its peers: market value, multiples (P/E, forward P/E, PEG, EV/EBITDA, EV/Sales, P/B), margins, growth, returns, leverage and yield, with the peer median, 20% trimmed mean, mean, high and low (peers only, the company itself left out). Peers are found automatically (same industry and similar size; the same sector, then stocks investors also watch, when the industry is thin); press Peers to type your own list, which is used as given.",
           "table", "/x/comps",
           [_p("symbol", "Symbol", "AAPL", "Subject company (Yahoo Finance ticker)."), {"paramName": "peers", "value": None, "show": False}],
           "Fundamentals", YAHOO, w=40, h=16, cols=comps_cols, symbolList="peers", refetch=3600000),
        _w("x_key_developments", "Key Developments (8-K)", "Material events from the company's SEC Form 8-K current reports, newest first: each "
           "filing's item codes decoded (material agreement, earnings, officer or director change, restructuring, auditor change...) and "
           "tagged Alert, Major or Routine. Filter by category; open the filing on SEC EDGAR. U.S. SEC filers only.",
           "table", "/x/key_developments",
           [_p("symbol", "Symbol", "AAPL", "Ticker of a U.S. SEC filer."),
            _p("category", "Category", "all", "Which events: all, alerts only, leadership, deals, earnings or Reg FD presentations.",
               options=keydev.CATEGORY_OPTIONS)],
           "Fundamentals", ["SEC EDGAR"], w=24, h=16, refetch=1800000, strip=[{"param": "category", "kind": "param"}],
           cols=[_col("filing_date", "Filed", "dateString", "Date the 8-K was filed with the SEC.", pinned="left"),
                 _col("event", "Event", "text", "The filing's items, decoded (exhibits named only when they are the only item). Bold: Alert or Major.",
                      renderFn="textClass", renderFnParams={"field": "severity", "classes": {"Alert": "strong", "Major": "strong"}}),
                 _col("severity", "Severity", "text", "Alert: bankruptcy, cybersecurity incident, restructuring, impairment, delisting notice, "
                      "auditor change, non-reliance on financials, change in control. Major: material agreement entered or ended, acquisition "
                      "or disposition, earnings, officer or director change, shareholder vote. Routine: the rest.",
                      renderFn="textClass", renderFnParams={"classes": {"Alert": "neg", "Major": "strong"}}),
                 _col("items", "Items", "text", "Form 8-K item codes as filed."),
                 _col("report_date", "Event date", "dateString", "Date of the earliest event reported (the 8-K's period of report)."),
                 _col("exhibit", "Exhibit", "text", "Look up EX-99.1 for results and Regulation FD disclosures.", hide=True, showIfAny=True),
                 _col("primary_url", "Primary document", "text", hide=True),
                 _col("document_url", "Filing", "text", "The filing on SEC EDGAR."),
                 _col("form", "Form", "text", "8-K, or 8-K/A for an amendment.", hide=True),
                 _col("accepted_date", "Accepted", "text", "When SEC EDGAR accepted the filing.", hide=True),
                 _col("description", "Description", "text", "The primary document's description as filed.", hide=True, showIfAny=True)]),
        _w("x_snapshot", "Company Snapshot", "The company on one screen: what it does, price and valuation, profitability and growth, analyst consensus and target, next earnings.",
           "markdown", "/x/snapshot", [_p("symbol", "Symbol", "AAPL", "Yahoo Finance ticker.")], "Fundamentals", YAHOO, w=24, h=24, refetch=900000),
        _w("x_company_latest", "Latest and next", "What happened last at a company and what comes next, one line each with its day: the next report, the last one against the "
           "consensus, the newest SEC filing (8-K, 6-K) or Canadian release, the newest change of an analyst's rating or target, the ex-dividend date. "
           "Click a line's name to open its tab.",
           "table", "/x/company_latest", [_p("symbol", "Symbol", "AAPL", "Yahoo Finance ticker.")], "Fundamentals", ["Yahoo Finance", "SEC EDGAR", "TMX"], w=16, h=8, refetch=900000,
           cols=[_col("what", "What", "text", "Click to open the tab with the details.", pinned="left", renderFn="cellOnClick",
                      renderFnParams={"actionType": "groupBy", "groupBy": {"paramName": "__tab", "valueField": "_tab"}}),
                 _col("date", "Day", "dateString", "The day it is due, or the day it happened."), _col("said", "In short", "text"),
                 _col("url", "Document", "text", "The filing or release itself.", linkLabel="Open", showIfAny=True)]),
        _w("x_earnings", "Earnings: expected vs reported", "The latest report (or the one picked) as a desk follows it: EPS and revenue consensus (mean, range, "
           "analysts) against what was reported and the surprise, the press release, the market's reaction (after hours on the day), the consensus for "
           "the quarter the company guides for, and the track record.",
           "markdown", "/x/earnings", [_p("symbol", "Symbol", "AAPL", "Yahoo Finance ticker."), REPORT_PARAM], "Estimates", ["Yahoo Finance", "Nasdaq", "SEC"],
           w=20, h=18, refetch=120000),
        _w("x_earnings_release", "Earnings release", "The press release of the report shown in the scorecard (Form 8-K, exhibit 99.1), in the SEC filing viewer. "
           "Follows the company and the Report picker.", "iframe", "/x/earnings_release", [_p("symbol", "Symbol", "AAPL", "Yahoo Finance ticker."), REPORT_PARAM],
           "Estimates", ["SEC"], w=20, h=18, refetch=900000),
        _w("x_earnings_history", "EPS surprise history", "EPS consensus against reported EPS for the last 12 reports (same source, same basis), the surprise, "
           "and the share price move around each report. Click a date to open that report in the scorecard and its release.",
           "table", "/x/earnings_history", [_p("symbol", "Symbol", "AAPL", "Yahoo Finance ticker.")],
           "Estimates", YAHOO, w=20, h=16, refetch=900000,
           cols=[_col("date", "Reported", "text", "Report date. Click to open that report in the scorecard and its release.", pinned="left", **CLICK_REPORT),
                 _col("eps_est", "Consensus", tip="EPS consensus before the report.", decimalPlaces=2),
                 _col("eps_actual", "Reported", tip="Reported EPS on Yahoo's headline basis (GAAP or Non-GAAP, per ticker; see the card footer), "
                      "the basis of the consensus beside it.", decimalPlaces=2),
                 _pct("surprise", "Surprise", "Reported minus consensus, in percent of the consensus.", heat=False),
                 _pct("move_2d", "Price move", "Share price from the close before the report day to the close of the first session after it "
                      "(one window for reports before the open and after the close).", heat=False)]),
        _w("x_earnings_transcript", "Earnings call transcript", "What was said on a company's earnings call, speaker by speaker: the newest call of listings worldwide "
           "(Yahoo Finance), and calls since 2005 for U.S. tickers (DefeatBeta archive). quarters lists the calls that can be read, quarters_missing those that cannot.",
           "table", "/x/earnings_transcript",
           [_p("symbol", "Symbol", "AAPL", "Yahoo Finance ticker."),
            _p("report", "Report", "", "A report date (2026-10-30), a fiscal quarter (2026Q4) or an entry of quarters. Empty: the newest."), SRC_PARAM],
           "Estimates", ["Yahoo Finance", "DefeatBeta"], w=40, h=24, refetch=3600000, dynamicSource=True, sourceParam=TRANSCRIPT_SOURCES, reader="transcript",
           cols=[_col("turn", "Turn", tip="It goes up when the speaker changes.", decimalPlaces=0),
                 _col("section", "Part", "text", "Prepared remarks or questions and answers, worked out here."), _col("speaker", "Speaker", "text"),
                 _col("role", "Role", "text", "Yahoo Finance only.", showIfAny=True), _col("company", "Company", "text", "Yahoo Finance only.", showIfAny=True),
                 _col("at", "Time", "text", "Time in the call. Yahoo Finance only.", showIfAny=True), _col("speech", "Said", "text")]),
        _w("x_consensus", "Consensus and revisions", "Analysts' consensus by period. Yahoo Finance (default, any listing): this and the next quarter and fiscal "
           "year, EPS (mean, range, analysts, growth), revenue, and how the EPS consensus has moved over 7, 30 and 90 days with the number of upward and "
           "downward revisions; each period named by the month it ends, every row on one accounting basis (GAAP or Non-GAAP, switchable; default "
           "Yahoo's headline basis for the ticker), a current quarter already reported left out, and U.S. listings checked against Nasdaq / Zacks "
           "(Non-GAAP view). Nasdaq / Zacks (U.S. listings): adjusted EPS in USD for up to 5 quarters and 4 fiscal years, with upward and downward "
           "revisions over 4 weeks.",
           "table", "/x/consensus",
           [_p("symbol", "Symbol", "AAPL", "Yahoo Finance ticker."),
            {"paramName": "source", "label": "Source", "value": "yahoo", "type": "text", "optional": True, "show": False,
             "options": [{"label": "Yahoo (2Q/2FY)", "value": "yahoo"}, {"label": "Nasdaq (5Q/4FY)", "value": "nasdaq"}]},
            {"paramName": "basis", "label": "EPS basis", "value": "", "type": "text", "optional": True, "show": False,
             "description": "Yahoo's EPS accounting basis: GAAP or Non-GAAP (empty: Yahoo's headline basis for the ticker).",
             "options": [{"label": "GAAP", "value": "gaap"}, {"label": "Non-GAAP", "value": "nongaap"}]}],
           "Estimates", YAHOO, w=20, h=12, refetch=900000, dynamicSource=True, sourceParam=CONSENSUS_SOURCES,
           strip=[{"param": "source", "kind": "param"}, {"param": "basis", "kind": "param", "controls": True}],
           cols=[_col("period", "Period", "text", "Fiscal quarter (Q) or fiscal year (FY) by the month it ends. Yahoo adds its own key (0q current "
                      "quarter, +1q, 0y, +1y). Nasdaq: fiscal quarters and years as Zacks lists them.", pinned="left"),
                 _col("eps", "EPS", tip="Consensus EPS (mean). Yahoo: on the basis picked above the table (GAAP or Non-GAAP), every row alike; Nasdaq: Zacks adjusted EPS in USD (removes one-offs but typically keeps stock-based compensation as a cost, so it often sits below company Non-GAAP figures; Nasdaq publishes no revenue forecast).", decimalPlaces=2),
                 _col("eps_n", "Analysts", tip="Analysts in the EPS consensus (blank when the source does not say; fewer than 3 flagged as thin).", decimalPlaces=0),
                 _pct("eps_growth", "EPS y/y", "Consensus EPS against the same period a year earlier.", heat=False),
                 _pct("eps_chg_30d", "EPS 30d", "Change of the EPS consensus over 30 days.", heat=False),
                 _pct("eps_chg_90d", "EPS 90d", "Change of the EPS consensus over 90 days.", heat=False),
                 _col("up_30d", "Up 30d", tip="Analysts who raised their EPS estimate in the last 30 days (Nasdaq: 4 weeks). 0 is none; blank is not published.", decimalPlaces=0),
                 _col("down_30d", "Down 30d", tip="Analysts who cut their EPS estimate in the last 30 days (Nasdaq: 4 weeks). 0 is none; blank is not published.", decimalPlaces=0),
                 _col("rev", "Revenue", tip="Consensus revenue (mean).", scale=1e9, scaleUnit="B", decimalPlaces=1),
                 _pct("rev_growth", "Revenue y/y", "Consensus revenue against the same period a year earlier.", heat=False),
                 _col("eps_low", "EPS low", hide=True, decimalPlaces=2), _col("eps_high", "EPS high", hide=True, decimalPlaces=2),
                 _pct("eps_chg_7d", "EPS 7d", "Change of the EPS consensus over 7 days.", heat=False) | {"hide": True},
                 _col("up_7d", "Up 7d", hide=True, decimalPlaces=0), _col("down_7d", "Down 7d", hide=True, decimalPlaces=0),
                 _col("rev_low", "Revenue low", hide=True, scale=1e9, scaleUnit="B", decimalPlaces=1),
                 _col("rev_high", "Revenue high", hide=True, scale=1e9, scaleUnit="B", decimalPlaces=1), _col("rev_n", "Revenue analysts", hide=True, decimalPlaces=0),
                 _col("basis", "Basis", "text", "EPS accounting basis: GAAP or Non-GAAP (Yahoo, the same on every row), Zacks adj. (Nasdaq). Blank when there is no estimate.", hide=True, explains=["eps", "eps_low", "eps_high"]),
                 _col("end_date", "Period end", "dateString", "Last day of the period, as Yahoo gives it.", hide=True),
                 _col("note", "Note", "text", "Short flags: no estimate on this basis, unreliable EPS trend (changes blank), thin coverage, the other source's figure "
                      "when the two differ by over 20%, a quarter one source skips.",
                      hide=True, showIfAny=True)]),
        _w("x_consensus_revisions", "EPS consensus over time", "How analysts' EPS consensus for one fiscal period has moved: Yahoo Finance's points of 7, 30, 60 and 90 days "
           "ago, then every day this terminal asked, with the range of estimates. The history is kept on this computer and grows with use. One accounting basis and one "
           "currency per line, never mixed with Nasdaq / Zacks. The line is broken at a stock split instead of being rescaled.",
           "chart", "/x/consensus_revisions",
           [_p("symbol", "Symbol", "AAPL", "Yahoo Finance ticker."),
            _p("period", "Period", "0y", "Fiscal period of the forecast.", options=revisions.PERIOD_OPTIONS),
            {"paramName": "basis", "label": "EPS basis", "value": "", "type": "text", "optional": True, "show": False,
             "description": "Yahoo's EPS accounting basis: GAAP or Non-GAAP (empty: Yahoo's headline basis for the ticker).",
             "options": [{"label": "GAAP", "value": "gaap"}, {"label": "Non-GAAP", "value": "nongaap"}]}],
           "Estimates", YAHOO, w=40, h=16, raw=True, refetch=900000,
           strip=[{"param": "period", "kind": "param"}, {"param": "basis", "kind": "param", "controls": True}]),
        _w("x_board", "Market Board", "Quote board for a market: last price, daily change, returns over five horizons, a 3-month sparkline and the 52-week range. Pick a ready-made board or type your own tickers.",
           "table", "/x/board",
           [_p("preset", "Board", "us_equity", "Which market to show.", options=BOARD_OPTIONS),
            _p("symbols", "Custom tickers", None, "Comma-separated Yahoo Finance tickers. Overrides the board when set.", multiple=True)],
           "Boards", YAHOO, w=14, h=16, cols=board_cols, titleParam="preset"),
        _w("x_performance", "Normalized Performance", "Percent change of several instruments from a common start date, on one axis.", "chart", "/x/performance",
           [_p("symbols", "Tickers", "^GSPC,^NDX,^DJI", "Up to eight comma-separated Yahoo Finance tickers.", multiple=True),
            _p("period", "Period", "YTD", "Look-back window.", typ="tabs", options=LONG_PERIODS)],
           "Performance", YAHOO, w=20, h=18, raw=True, strip=[PERIOD_STRIP], titlePeriod="period"),
        _w("x_perf_bars", "Performance Ranking", "Members of a board ranked by return over the chosen period.", "chart", "/x/perf_bars",
           [_p("preset", "Board", "us_sectors", "Which market to rank.", options=BOARD_OPTIONS),
            _p("period", "Period", "1D", "Return window.", typ="tabs", options=PERIODS)],
           "Performance", YAHOO, w=14, h=16, raw=True, titleParam="preset", titlePrefix="Ranking: ", strip=[PERIOD_STRIP], titlePeriod="period"),
        _w("x_heatmap", "Market Heatmap", "U.S. large caps as a treemap grouped by GICS sector: tile size = market cap in dollars, colour = return over "
           "the period (red to green, centred on zero); a sector tile is its members' cap-weighted return. Sector leaders (5 per sector, 55 "
           "stocks), the 20 largest of them, or the 11 SPDR sector ETFs (equal tiles). Click a sector to zoom in, a stock to open it.",
           "chart", "/x/heatmap",
           [_p("universe", "Universe", "leaders", "Which stocks or funds.", options=heatmap.UNIVERSE_OPTIONS),
            _p("period", "Period", "1D", "Return window.", typ="tabs", options=PERIODS)],
           "Performance", YAHOO, w=28, h=20, raw=True, strip=[PERIOD_STRIP, {"param": "universe", "kind": "param"}], titlePeriod="period"),
        _w("x_market_scatter", "Market Scatter", "Compare local price returns (excluding dividends and FX) with undated Yahoo Finance key statistics. "
           "Bubble area shows market cap in USD billions. Dashed lines mark medians of plotted pairs. Click a ticker to open Company.",
           "chart", "/x/market_scatter",
           [_p("universe", "Universe", "megacaps", "Sample of liquid stocks.", options=[{"label": v[0], "value": k} for k, v in scatter.UNIVERSES.items()]),
            _p("symbols", "Tickers", "", "Enter 2 to 20 distinct equity tickers separated by commas to replace the sample."),
            _p("x", "Price return", "m3", options=[{"label": v, "value": k} for k, v in scatter.HORIZONS.items()]),
            _p("y", "Fundamental", "fwd_pe", options=[{"label": v, "value": k} for k, v in scatter.METRICS.items()])],
           "Performance", YAHOO, w=40, h=22, raw=True, cols=scatter_cols, strip=[{"param": "x", "kind": "param"}]),
        _w("x_style_box", "U.S. Equity Style Box", "Returns of U.S. large, mid and small caps split into value, core and growth (Russell ETFs).", "table", "/x/style_box",
           [_p("period", "Period", "1D", "Return window.", typ="tabs", options=PERIODS)],
           "Performance", YAHOO, w=10, h=9, strip=[PERIOD_STRIP], titlePeriod="period",
           cols=[_col("size", "", "text", pinned="left"), _pct("value", "Value", "Russell value ETF total return (distributions reinvested)."), _pct("core", "Core", "Russell broad ETF total return (distributions reinvested)."),
                 _pct("growth", "Growth", "Russell growth ETF total return (distributions reinvested).")]),
        _w("x_global_yields", "Global Yields", "Government bond yields by country and maturity, with the 2s10s slope, the change in the 10-year yield, the central-bank policy rate and CNBC's latest 10-year market yield. Daily official yields where available, monthly OECD rates elsewhere.",
           "table", "/x/global_yields", [{"paramName": "countries", "value": "", "show": False}, SRC_PARAM], "Rates", CURVE_SOURCE_NAMES + ["BIS", "NY Fed", "ECB"], w=24, h=18, refetch=900000, dynamicSource=True,
           sourceParam=GLOBAL_YIELD_SOURCES,
           cols=[_col("country", "Country", "text", "Click a country to load it in the country widgets on this dashboard.", pinned="left", **CLICK_COUNTRY),
                 _yld("m3", "3M", "3-month government (bill) yield from the daily curve. Where the Note says so it is the OECD's monthly 3-month interbank rate instead: not a government yield."), _yld("y1", "1Y", "1-year yield."), _yld("y2", "2Y", "2-year yield."), _yld("y5", "5Y", "5-year yield."),
                 _yld("y10", "10Y", "10-year yield."), _yld("y30", "30Y", "30-year yield."),
                 _bp("slope_2s10s", "2s10s", "10-year minus 2-year yield, in basis points.", tenths=True),
                 _bp("y10_chg_1m", "10Y 1M chg", "Change in the 10-year yield over one month, in basis points.", tenths=True),
                 _bp("y10_chg_1y", "10Y 1Y chg", "Change in the 10-year yield over one year, in basis points.", tenths=True),
                 _yld("market10", "10Y mkt", "CNBC's latest 10-year market yield. Its convention differs from the official 10Y, so the gap between them is not a move."),
                 _bp("market10_chg", "Mkt chg", "Change of the market yield since CNBC's last completed close (date in 'Mkt vs'), in basis points.", tenths=True),
                 _policy("policy", "Policy rate", "Central-bank policy rate: the Federal Reserve's from the New York Fed (midpoint of the target range), the ECB's deposit facility rate from the ECB, the others from BIS."),
                 _col("as_of", "As of", "text", "Session of the official yields."), _col("market10_at", "Mkt quoted", "text", "Time of the market yield, Eastern time (ET)."),
                 _col("market10_vs", "Mkt vs", "text", "Session of the close the market change is measured from."),
                 _col("policy_as_of", "Policy date", "text", "Date of the policy rate."),
                 _col("freq", "Data", "text", "daily = official daily yields; monthly = OECD 3M and 10Y only."),
                 _col("source", "Source", "text", "Where the yields come from and what they are: par, zero-coupon (spot), constant maturity, yields of actual bonds, or "
                                                   "monthly averages. Par and zero-coupon yields differ by tens of basis points at the long end of a steep curve."),
                 _col("note", "Note", "text"), _col("key", "Key", "text", hide=True)]),
        _w("x_yield_curves", "Yield Curves by Country", "Government yield curves for the countries you pick, optionally against the same curves at earlier dates (dotted). "
           "Daily official curves for the U.S., euro area, Germany, France, Spain, U.K., Japan, Canada, Australia, Sweden, Norway, China, Singapore and Brazil, and a daily 10-year point for Switzerland; "
           "other countries show the OECD's monthly 3-month and 10-year rates as two points. Open diamonds are CNBC's latest market yields, a different convention from the official curve.", "chart", "/x/yield_curves",
           [_p("country", "Countries", "united_states,euro_area,united_kingdom,japan", "One or more countries.", options=COUNTRY_OPTIONS, multiSelect=True),
            _p("compare", "Compare with", "", "Add the curve as it was this long ago.", options=COMPARE, multiSelect=True), SRC_PARAM],
           "Rates", CURVE_SOURCE_NAMES, w=24, h=18, raw=True, refetch=900000, dynamicSource=True, sourceParam=US_CURVE_SOURCES),
        _w("x_yield_curve_table", "Yield Curve Table", "One country's curve by maturity: today, earlier dates, and the change in basis points, with CNBC's latest market yield beside it.", "table", "/x/yield_curve_table",
           [_p("country", "Country", "united_states", "Country.", options=COUNTRY_OPTIONS),
            _p("compare", "Compare with", "1M,1Y", "Earlier dates to compare against.", options=COMPARE, multiSelect=True), SRC_PARAM],
           "Rates", CURVE_SOURCE_NAMES, w=16, h=18, refetch=900000, dynamicSource=True, sourceParam=US_CURVE_SOURCES,
           cols=[_col("maturity", "Maturity", "text", pinned="left"),
                 _col("country", "Country", "text", "Issuer, when more than one curve is listed.", hide=True, showIfAny=True), _col("yield", "Yield", decimalPlaces=3, suffix="%"),
                 _col("market", "Market", decimalPlaces=3, suffix="%", tip="CNBC's latest market yield for this tenor. Its convention differs from the official yield, so the gap between them is not a move."),
                 _col("market_at", "Quoted", "text", "Time of the market yield, Eastern time (ET)."),
                 *[c for h in ("1m", "3m", "6m", "1y", "2y", "5y") for c in (_col(f"y_{h}", f"{h.upper()} ago", decimalPlaces=3, suffix="%", headerTooltip=f"Yield on the curve closest to {h.upper()} ago (date in the next column but one); left out when no curve lies within 20 days (45 for monthly data)."),
                                                                             _bp(f"chg_{h}", f"Chg {h.upper()}", f"Change versus {h.upper()} ago, in basis points."),
                                                                             _col(f"d_{h}", f"{h.upper()} date", "text", f"Date of the curve used as '{h.upper()} ago'."))],
                 _col("as_of", "As of", "text"), _col("source", "Source", "text"), _col("maturity_years", "Years", hide=True)]),
        _w("x_policy_rates", "Central Bank Policy Rates", "Policy rate of about 40 central banks with the size and date of the latest move and the change over one year.", "table", "/x/policy_rates",
           [], "Rates", ["BIS", "NY Fed", "ECB"], w=20, h=18, refetch=3600000,
           cols=[_col("country", "Central bank", "text", pinned="left"), _policy("rate", "Policy rate", "Policy rate. United States: midpoint of the target range.", us=("code", "US")),
                 _bp("last_move_bp", "Last move", "Size of the most recent change, in basis points."),
                 _col("last_move", "Moved on", "text", "Day the most recent change took effect; a month (YYYY-MM) where only month-end values exist."),
                 _policy("previous", "Before", "Rate before the most recent change.", us=None), _bp("chg_1y", "1Y chg", "Change over twelve months, in basis points."),
                 _bp("vs_us", "vs Fed", "Policy-rate differential against the U.S. Federal Reserve, in basis points (positive = higher than the Fed).", tenths=True),
                 _col("as_of", "As of", "text", "Latest day of the rate: the last business day for the Federal Reserve, today for the ECB, about a week ago for the other banks (BIS), or the month of a month-end value."),
                 _col("note", "Note", "text", "What the Federal Reserve and ECB rates are, with an ECB change already decided and the day it takes effect. 'month-end value': the BIS daily series is not available for this central bank; a decision taken since is not shown."),
                 _col("code", "Code", "text", hide=True)]),
        _w("x_policy_rate_history", "Policy Rate History", "Policy-rate paths of the selected central banks.", "chart", "/x/policy_rate_history",
           [_p("central_bank", "Central banks", "US,XM,GB,JP", "Up to eight central banks.", options=POLICY_OPTIONS, multiSelect=True),
            _p("start", "Since (year)", "2015", "First year shown."),
            {"paramName": "country", "value": None, "show": False}],
           "Rates", ["BIS", "NY Fed", "ECB"], w=20, h=18, raw=True, refetch=3600000, strip=[RANGE_STRIP]),
        _w("x_policy_path", "Policy Path (OIS)", "Policy rate priced by meeting-dated overnight index swaps for six central banks (CFTC swap-repository prints, 14-day window priced from freshest trades): "
           "one bank today against one week and one month ago, or several banks side by side, with the policy rate and latest overnight fixing as anchors.", "chart", "/x/policy_path",
           [_p("currency", "Central bank", "USD", "One central bank: today vs 1W and 1M ago. Pick several to compare today's paths side by side.", options=policy_path.OPTIONS, multiSelect=True)],
           "Rates", ["CFTC", "BIS", "NY Fed", "ECB"], w=22, h=18, raw=True, refetch=1800000),
        _w("x_policy_path_table", "Policy Path by Meeting", "OIS-implied overnight rate for each period between policy meetings (effective date / maintenance-period start), the step priced at each meeting "
           "(and as a share of a 25 bp move), cumulative move from the overnight fixing, the change over one week and one month, and the gap to the current policy rate.", "table", "/x/policy_path_table",
           [_p("currency", "Central bank", "USD", "Currency of the overnight index swaps.", options=policy_path.OPTIONS)],
           "Rates", ["CFTC", "BIS", "NY Fed", "ECB"], w=18, h=18, refetch=1800000,
           cols=[_col("meeting", "Meeting", "text", "Effective date of the policy-rate change or maintenance-period start (e.g. ECB reserve maintenance periods start a few days after the decision). First rows: the current policy rate and the current period at the latest official overnight fixing (EFFR, ESTR, SONIA, TONA, CORRA, AONIA).", pinned="left"),
                 _col("rate", "Implied rate", tip="Expected average overnight rate (EFFR, ESTR, SONIA, TONA, CORRA or AONIA) over the period, in percent, priced from freshest trades.", decimalPlaces=3, suffix="%"),
                 _bp("step", "Step", "Implied rate minus the previous period's, in basis points: the move priced at this meeting. The first meeting is measured from the official overnight fixing so the index basis cancels."),
                 _col("priced", "Priced move", tip="Unrounded step as a percent of a 25 bp move: +100 = one full 25 bp hike priced, -50 = half a cut, -150 = one cut and half of a second.",
                      formatterFn="int", suffix="%", renderFn="greenRed"),
                 _bp("cum_bp", "Cum. move", "Cumulative move priced from the current overnight fixing to this meeting period, in basis points (the overnight index basis cancels)."),
                 _bp("chg_1w", "Chg 1W", "Change in the implied rate for the same period against the path one week ago, in basis points."),
                 _bp("chg_1m", "Chg 1M", "Change in the implied rate for the same period against the path one month ago, in basis points."),
                 _bp("vs_policy", "vs policy rate", "Implied rate minus the current policy rate, in basis points. Includes the usual gap between the overnight index and the policy rate, so a few basis points are not a priced move."),
                 _col("start", "Period start", "text", "Start of the period between two policy meetings (forward start of the swap); the current fixing period starts today."),
                 _col("end", "Period end", "text", "End of the period: the next meeting or maintenance-period end. One period per meeting: bespoke forward periods overlapping them are left out."),
                 _col("rate_1w", "1W ago", tip="Implied rate for the same period on the path one week ago (blank when that path had no node within a week of this start).", decimalPlaces=3, suffix="%"),
                 _col("rate_1m", "1M ago", tip="Implied rate for the same period on the path one month ago.", decimalPlaces=3, suffix="%"),
                 _col("trades", "Trades (14d)", tip="Total trades for this period across the 14-day window (the implied rate is priced from the freshest trading day(s), not all 14 days pooled).", formatterFn="int"),
                 _col("as_of", "As of", "text", "Freshest day the period's trades or rate were disseminated on.")]),
        _w("x_cds_indices", "CDS Indices", "Credit default swap indices (CDX IG, HY, EM; iTraxx Main, Crossover), 5-year on-the-run: the day's notional-weighted level "
           "from swap-repository prints, with its range, trade count and changes. Index CDS only; no single-name CDS.", "table", "/x/cds_indices",
           [], "Credit", ["CFTC"], w=20, h=14, refetch=1800000,
           cols=[_col("index", "Index", "text", "Click for this CDS family's history.", pinned="left", renderFn="cellOnClick",
                      renderFnParams={"actionType": "groupBy", "groupBy": {"paramName": "family", "valueField": "family"}}),
                 _col("level", "Level", tip="Notional-weighted average of the day's new trades in the on-the-run series (the 5Y maturity with the most notional). "
                      "Spread in basis points for IG, iTraxx Main and Crossover; price in points of par for HY and EM (never shown in bp).", decimalPlaces=2),
                 _col("unit", "Unit", "text", "bp = spread in basis points; points = price per 100 of notional."),
                 _col("chg_1d", "Chg 1D", tip="Change against the previous day with prints at the same maturity, in the row's unit. Blank when that day had no print in this series (a roll).", decimalPlaces=2, renderFn="greenRed"),
                 _col("chg_1w", "Chg 1W", tip="Change against about one week earlier, same maturity, in the row's unit.", decimalPlaces=2, renderFn="greenRed"),
                 _col("chg_1m", "Chg 1M", tip="Change against about one month earlier, same maturity, in the row's unit.", decimalPlaces=2, renderFn="greenRed"),
                 _col("low", "Low", tip="Lowest print of the day in the series, in the row's unit.", decimalPlaces=2),
                 _col("high", "High", tip="Highest print of the day in the series, in the row's unit.", decimalPlaces=2),
                 _col("trades", "Trades", tip="New trades in the series that day.", formatterFn="int"),
                 _col("notional_mn", "Notional (mn)", tip="Sum of disseminated notionals, millions, in the currency of the next column. Notionals above the reporting cap are disseminated at the cap, so this is a floor.", formatterFn="int"),
                 _col("currency", "Ccy", "text", "Currency of the notional."),
                 _col("maturity", "Series maturity", "text", "Maturity date of the on-the-run series (the data carries no series number)."),
                 _col("date", "Date", "text", "Dissemination date of the prints (UTC)."),
                 _col("dropped", "Off-market", tip="Prints left out as off-market: more than 50% (spreads) or 20% (prices) away from the day's notional-weighted median in the series, "
                      "which are misreported conventions (seen: iTraxx Main 642,125 'bp').", formatterFn="int"),
                 _col("note", "Note", "text", "A roll: the series did not trade in the five days before."),
                 _col("family", "Family", "text", hide=True)]),
        _w("x_cds_history", "CDS Index History", "Daily on-the-run level of credit default swap indices from swap-repository prints: spreads in bp, HY and EM prices in points on their own axis.",
           "chart", "/x/cds_history",
           [_p("family", "Indices", "CDX.NA.IG,CDX.NA.HY", "Spread-quoted indices on the left axis (bp), price-quoted on the right (points).",
               options=cds.OPTIONS, multiSelect=True)],
           "Credit", ["CFTC"], w=20, h=16, raw=True, refetch=1800000, strip=[RANGE_STRIP]),
        _w("x_crypto_vol", "Implied vs Realised Volatility (crypto)", "Deribit DVOL (30-day implied volatility) against 30-day realised volatility "
           "from daily closes (close-to-close log returns, annualised x sqrt(365)), and the gap between them. Complete UTC days only.",
           "chart", "/x/crypto_vol",
           [_p("currency", "Coin", "BTC", "Bitcoin or ether (the coins with a DVOL index).", options=cryptovol.OPTIONS)],
           "Crypto", ["Deribit", "Yahoo Finance"], w=20, h=18, raw=True, refetch=1800000, strip=[RANGE_STRIP]),
        _w("x_bond_lookup", "Corporate Bonds (TRACE)", "A company's bonds with the last reported sale from FINRA TRACE: coupon, maturity, rating, price and last-sale yield. "
           "Type a ticker, a company name, a FINRA issuer name or a CUSIP.", "table", "/x/bond_lookup", BOND_PARAMS,
           "Credit", ["FINRA", "SEC", "FRED"], w=24, h=18, refetch=900000,
           cols=[_col("issuer", "Issuer (FINRA)", "text", "Issuer name as FINRA records it (abbreviated).", pinned="left"),
                 _col("coupon", "Coupon", tip="Annual coupon rate, percent.", decimalPlaces=3, suffix="%"),
                 _col("maturity", "Maturity", "text"),
                 _col("rating", "Rating", "text", "Moody's / S&P ('-' = not rated by that agency)."),
                 _col("price", "Last price", tip="Price of the last reported sale, per 100 of par.", decimalPlaces=3),
                 _col("yield", "Last-sale yield", tip="FINRA last-sale yield; yield-to-worst on callables. Percent. Blank where FINRA sends its 999999.99 placeholder.", decimalPlaces=3, suffix="%"),
                 _col("last_trade", "Last trade", "text", "Date of the last reported sale (TRACE)."),
                 _col("callable", "Callable", "text", "Callable, with the next call date where FINRA states it."),
                 _col("grade", "Grade", "text", "TRACE grade: investment grade or high yield."),
                 _col("cusip", "CUSIP", "text", "Click to load this bond's trade history below.", renderFn="cellOnClick", renderFnParams={"groupByParamName": "cusip"}),
                 _col("special", "MTN / conv. / perp.", "text", "Medium-term note programme, convertible or perpetual (hidden unless shown with the toggle)."),
                 _col("ytm", "Yield (ours)", tip="Our yield to maturity from the last-sale price: semiannual, 30/360, settled on the last trade date. Callables to maturity (call ignored). Percent.", decimalPlaces=3, suffix="%"),
                 _col("ytc", "YTC (ours)", tip="Our yield to the first call date, the call at 100 (par); same conventions as our yield. Empty on bullets and where FINRA gives no call date. Percent.", decimalPlaces=3, suffix="%"),
                 _col("ytw", "YTW (ours)", tip="Our yield to worst: the lower of our yield to maturity and to call (to maturity on a bullet). Percent.", decimalPlaces=3, suffix="%", tipField="ytw_basis"),
                 _col("ytw_basis", "YTW basis", "text", "Which redemption gives the yield to worst, or why it is not computed.", hide=True),
                 _col("g_spread", "Nominal YTM Spread (ignores call optionality) (bp)", tip="Nominal YTM spread (ignores call optionality). Trade-date settlement. Treasury par yield on or up to seven days before the trade, interpolated at the remaining maturity.", decimalPlaces=0, tipField="g_basis"),
                 _col("benchmark_yield", "Benchmark yield", tip="Treasury par curve (H.15) on the benchmark date, interpolated at the remaining maturity. Percent.", decimalPlaces=3, suffix="%"),
                 _col("benchmark_date", "Benchmark date", "date", "Treasury observation used for the nominal spread, on or up to seven calendar days before the last trade."),
                 _col("g_basis", "Nominal spread basis", "text", "How the benchmark yield was taken: interpolated at the maturity, or the curve's end tenor (named) when the maturity lies beyond it.", hide=True),
                 _col("benchmark", "Benchmark", "text", "Nearest on-the-run Treasury tenor to the remaining maturity."),
                 _col("mod_duration", "Mod. duration", tip="Modified duration at our yield (years); to maturity.", decimalPlaces=2),
                 _col("convexity", "Convexity", tip="Convexity at our yield; to maturity.", decimalPlaces=1),
                 _col("dv01", "DV01", tip="Price change for a 1 bp yield move, per 100 par (dirty price).", decimalPlaces=4),
                 _col("price_chg", "Price chg", tip="Change in the last-sale price against the previous sale (FINRA), points per 100 par.", decimalPlaces=3),
                 _col("coupon_type", "Coupon type", "text", "FINRA coupon type (Fixed Plain Vanilla, Floating ...); yield math for fixed rate only."),
                 _col("is_144a", "144A", "text", "Rule 144A private placement (institutional buyers only)."),
                 _col("call_date", "Next call", "text", "Next call date where FINRA states it.", hide=True),
                 _col("risk_basis", "Risk basis", "text", "How the yield, duration and convexity are computed.", hide=True, explains=["ytm", "mod_duration", "convexity", "dv01"]),
                 _col("isin", "ISIN", "text", "US ISIN derived from the CUSIP (check digit computed).", hide=True),
                 _col("moodys_date", "Moody's date", "text", "Date of the Moody's rating.", hide=True),
                 _col("sp_date", "S&P date", "text", "Date of the S&P rating.", hide=True)]),
        _w("x_bond_curve", "Issuer Yield Curve (TRACE)", "FINRA last-sale yield (yield-to-worst on callables) against maturity for a company's bonds, one colour per issuer name. TRACE last-sale data, not live quotes.",
           "chart", "/x/bond_curve", BOND_PARAMS, "Credit", ["FINRA", "SEC"], w=16, h=18, raw=True, refetch=900000),
        _w("x_macro", "Data Chart", "A curated chart: credit, rates, growth, housing, oil and gas fundamentals (EIA), refining margins, geopolitical risk, shipping chokepoints and more. Pick a chart, or type FRED series IDs. Inventories can be shown against their 5-year range.",
           "chart", "/x/macro_chart",
           [_p("preset", "Chart", "credit_spreads", "Which set of series to show.", options=MACRO_OPTIONS),
            _p("series", "Custom FRED IDs", None, "Comma-separated FRED series IDs (for example UNRATE,PAYEMS). Overrides the chart when set.", multiple=True),
            _p("transform", "Show as", None, "Level, year-over-year change, indexed to 100 at the start, or this year against the 5-year range.", options=[{"label": "Level", "value": "level"}, {"label": "Year over year %", "value": "yoy"}, {"label": "Indexed (start = 100)", "value": "index"}, {"label": "Seasonal (vs 5-year range)", "value": "seasonal"}]),
            _p("since", "Since (year)", "2015", "First year shown."), SHADE_PARAM],
           "Economy", ["FRED", "ECB", "U.S. EIA", "Yahoo Finance", "IMF PortWatch", "Caldara & Iacoviello"], w=20, h=16, raw=True, refetch=3600000, titleParam="preset",
           dynamicSource=True, strip=[RANGE_STRIP, TRANSFORM_STRIP, SHADE_STRIP]),
        _w("x_compare", "Company Comparison", "One reported figure (capital expenditure, revenue, debt, buybacks...) across several companies over time, taken from their SEC filings. Pick a peer group or type tickers.",
           "chart", "/x/compare",
           [_p("group", "Peer group", "hyperscalers", "A ready-made peer group.", options=GROUP_OPTIONS),
            _p("symbols", "Custom tickers", None, "Up to eight U.S.-listed tickers. Overrides the peer group when set.", multiple=True),
            _p("fact", "Figure", "capex", "Which reported figure to compare.", options=FACT_OPTIONS),
            _p("measure", "Show as", "level", "Level in USD bn; the figure as % of revenue; or its change on the same period a year earlier (%). "
               "Blank where the denominator is missing or not above zero.", options=MEASURE_OPTIONS),
            _p("period", "Period", "quarter", "Quarterly, trailing twelve months, or fiscal years.", typ="tabs", options=[{"label": "Quarterly", "value": "quarter"}, {"label": "Trailing 12M", "value": "ttm"}, {"label": "Annual", "value": "annual"}]),
            _p("since", "Since (year)", "2019", "First year shown.")],
           "Fundamentals", ["SEC"], w=20, h=18, raw=True, refetch=3600000, titleParam="fact", titleParam2="group", strip=[PERIOD_STRIP]),
        _w("x_chokepoints", "Chokepoint Monitor", "Ships per day through the world's shipping chokepoints (Hormuz, Bab el-Mandeb, Suez, Cape of Good Hope, Bosporus, Panama, Taiwan Strait...): last 30 days against a year earlier and against Jan-Oct 2023, before the Red Sea attacks.",
           "table", "/x/chokepoint_monitor", [], "Shipping", ["IMF PortWatch"], w=24, h=18, refetch=3600000,
           cols=[_col("chokepoint", "Chokepoint", "text", pinned="left"), _col("total", "All ships/day", decimalPlaces=1), _pct("total_1y", "vs 1Y ago", "All ships: change against the same days a year earlier; blank under 20 matched days."),
                 _pct("total_pre", "vs 2023", "All ships: change against Jan-Oct 2023, before the Red Sea attacks."), _col("tanker", "Tankers/day", decimalPlaces=1),
                 _col("tanker_tonnes", "Est. tanker tonnes/day", tip="IMF PortWatch estimated trade volume in metric tonnes per day, mean of observations in the latest 30 days.", decimalPlaces=0),
                 _col("tonnes_as_of", "Tonnes through", "dateString", "Last date with an estimated tanker volume."),
                 _pct("tanker_1y", "Tankers vs 1Y", "Tankers: change against a year earlier."), _pct("tanker_pre", "Tankers vs 2023", "Tankers: change against Jan-Oct 2023."),
                 _col("container", "Containers/day", decimalPlaces=1), _pct("container_1y", "Containers vs 1Y", "Container ships: change against a year earlier."),
                 _col("dry_bulk", "Dry bulk/day", decimalPlaces=1), _pct("dry_bulk_1y", "Dry bulk vs 1Y", "Dry bulk: change against a year earlier."),
                 _col("days", "Days", tip="Days observed in the 30-day window behind All ships/day. Under 20 is thin.", formatterFn="int", unit="days"),
                 _col("days_1y", "Days vs 1Y", tip="Of those, days that also have an observation 365 days earlier: only these are compared.",
                      formatterFn="int", unit="days", hide=True),
                 _col("note", "Note", "text", "Windows with missing days, and what was left blank for it.", hide=True, showIfAny=True),
                 _col("as_of", "As of", "text", "Last day in IMF PortWatch's weekly release (ends a few days back; the 30-day windows end on this day, not today). "
                      "Two copies 9.5 hours apart matched day for day (2026-11-19); later revisions of the newest days are not ruled out.")]),
        _w("x_gpr_table", "Geopolitical Risk by Country", "Caldara-Iacoviello geopolitical risk for 44 countries (share of news articles about geopolitical tension involving the country), against its own last 12 months and its average since 2000.",
           "table", "/x/gpr_table", [], "Geopolitics", ["Caldara & Iacoviello"], w=16, h=18, refetch=3600000,
           cols=[_col("country", "Country", "text", pinned="left"), _col("latest", "Latest", decimalPlaces=2), _col("avg_3m", "3-month avg", decimalPlaces=2),
                 _pct("vs_12m", "vs 12M avg", "Latest month against the previous 12 months."), _pct("vs_long_run", "vs since 2000", "3-month average against the average since 2000."),
                 _col("as_of", "Month", "text", "Latest month of the monthly file (complete months only). The daily index (Geopolitical Risk charts) runs to a few days ago "
                      "and is a separate series, not the monthly value to date: October 2026 daily average 164.2 against monthly 150.5.")]),
        _w("x_news", "News", "Headlines that matter for the subject: official releases (central banks, statistics offices, regulators, the issuer's own "
           "filings), wires and financial press, and regional press in the home language; duplicates folded into one line with a source count. "
           "'Top' ranks by materiality, source and recency; 'Monitor' lists everything newest first. A label (Fed, oil...) marks a driver of the "
           "subject rather than the subject itself. Paywalled outlets are headline and link only.",
           "newsfeed", "/x/news",
           [_p("subject", "Subject", "symbol", "What the headlines are about: the dashboard's symbol or country, the whole market, a theme (rates, macro "
               "data, credit, technology, energy, geopolitics), or a commodity, currency pair or coin.", options=news.SUBJECT_OPTIONS),
            _p("mode", "View", "top", "Top: ranked, most material first. Monitor: newest first, every curated feed. By theme: the market's news of the last day under rates, macro data, companies, technology, energy, geopolitics and credit, each story once.", typ="tabs",
               options=[{"label": "Top", "value": "top"}, {"label": "Monitor", "value": "monitor"}, {"label": "By theme", "value": "themes"}]),
            _p("feeds", "Feeds (monitor)", "all", "Which feeds the monitor reads. Any choice but 'All' reads those feeds alone, without Google News or Yahoo.", options=news.FEED_OPTIONS,
               when={"mode": "monitor"}),
            _p("hours", "Hours", "", "How far back: 48 h for Top, 24 h for the monitor (7 days for official releases) unless set."),
            {"paramName": "symbol", "value": "", "show": False}, {"paramName": "country", "value": "", "show": False},
            {"paramName": "listing", "value": "", "show": False}, {"paramName": "day", "value": "", "show": False}],
           "News", ["Terminal news"], w=20, h=16, refetch=300000, dynamicSource=True,
           data={"dataKey": "results", "table": {"showAll": True}}),
        _w("x_news_price", "Price & News Events", "The closing price of the last 60 sessions with a mark on each day that had a company filing, a press story or an unusual move (at least twice the "
           "average daily move of the 20 sessions before). Click a day to read its stories in the company news card. Same day only: no cause is claimed.",
           "chart", "/x/news_price", [{"paramName": "symbol", "value": "AAPL", "show": False}, {"paramName": "listing", "value": "", "show": False}, {"paramName": "day", "value": "", "show": False}],
           "News", ["Yahoo Finance", "SEC", "Terminal news"], w=24, h=14, raw=True),
        _w("x_news_days", "Session Log: Moves, Filings & News", "Each of the last 60 sessions: the move beside its home index and against its usual size, volume, and what was filed or published between the "
           "previous close and that close. Click a day to read its stories in the company news card. Same day only: no cause is claimed.",
           "table", "/x/news_days", [{"paramName": "symbol", "value": "AAPL", "show": False}, {"paramName": "listing", "value": "", "show": False}], "News", ["Yahoo Finance", "SEC", "Terminal news"], w=24, h=14,
           cols=[_col("label", "Day", "text", "The session: from the previous close to this one. Click to read its stories.", pinned="left", **CLICK_DAY),
                 _pct("chg_pct", "Move", "Close against the close before, price only."), _pct("index_pct", "Index", "The home index the same day (named in the footer).", heat=False),
                 _col("times_usual", "Move / Avg", tip="The size of the move against the average size of the 20 daily moves before it. 2 or more is marked on the chart.", decimalPlaces=1, unit="x"),
                 _col("volume_ratio", "Rel. Vol", tip="Shares traded against the average of the 20 sessions before. A session still open is lower.", decimalPlaces=1, unit="x"),
                 _col("filings", "Filed", "text", "SEC forms, or releases of a Canadian company, that came out in the session."),
                 _col("stories", "Stories", tip="Distinct press stories in the session. Blank: older than the feeds reach; click the day to search it.", formatterFn="int", unit="count"),
                 _col("headline", "First headline", "text", "The highest-ranked story of the session, or its filing."),
                 _col("close", "Close", tip="Closing price in the trading currency; the latest price during a session.", decimalPlaces=2, unit="row"),
                 _col("since", "Prior close date", "text", "Previous closing date used for the Move % when the prior trading day was not the preceding weekday (e.g. a market holiday or missing daily bar).", hide=True, explains=["chg_pct"], showIfAny=True),
                 _col("day", "Day", "text", hide=True), _col("pick", "Pick", "text", hide=True)]),
        _w("x_bank_failures", "U.S. Bank Failures (FDIC)", "Failed FDIC-insured banks, newest first: assets and deposits at failure, the FDIC's estimated loss to "
           "the Deposit Insurance Fund, and who took the bank over.", "table", "/x/bank_failures", [], "Banking", ["FDIC"], w=20, h=16, refetch=3600000,
           cols=[_col("failed", "Failed", "dateString", pinned="left"), _col("bank", "Bank", "text"), _col("location", "Location", "text"),
                 _col("assets_mn", "Assets", decimalPlaces=1, prefix="$", suffix="M", headerTooltip="Total assets at failure, $ millions (FDIC sends thousands)."),
                 _col("deposits_mn", "Deposits", decimalPlaces=1, prefix="$", suffix="M", headerTooltip="Total deposits at failure, $ millions."),
                 _col("est_loss_mn", "Est. loss to DIF", decimalPlaces=1, prefix="$", suffix="M", headerTooltip="FDIC's estimated cost to the Deposit Insurance Fund, $ millions; revised as the receivership winds down."),
                 _col("acquirer", "Acquirer", "text"), _col("resolution", "Resolution", "text", "FDIC resolution type (PA = purchase and assumption, PO = payout).")]),
        _w("x_bank_quality", "Bank Credit Quality and Capital", "For a U.S. bank holding company ticker: its largest FDIC-insured bank's noncurrent loans and net "
           "charge-offs (shown), leverage ratio and return on assets (in the legend), quarterly from the call reports, in percent.",
           "chart", "/x/bank_quality", [_p("symbol", "Bank", "JPM", "Ticker of a U.S. bank holding company or of a foreign bank with U.S. operations (JPM, WFC, PNC, RY).")],
           "Banking", ["FDIC", "FFIEC NIC"], w=20, h=18, raw=True, refetch=3600000),
        _w("x_rate_history", "Rate History by Country", "History of 10-year, 3-month or overnight rates for the countries you pick. 10-year yields are daily where the country publishes them (legend: last date and kind of yield) and OECD monthly averages elsewhere. "
           "3-month and overnight rates are OECD monthly averages.",
           "chart", "/x/rate_history",
           [_p("country", "Countries", "united_states", "One or more countries (OECD members and partners).", options=PLAIN_COUNTRY_OPTIONS, multiSelect=True),
            _p("duration", "Rate", "long", "Which rate.", typ="tabs", options=[{"label": "Overnight", "value": "immediate"}, {"label": "3-month", "value": "short"}, {"label": "10-year", "value": "long"}]),
            _p("start", "Since (year)", "2000", "First year shown."), SRC_PARAM],
           "Rates", list(dict.fromkeys(CURVE_SHORT[v[0]] for v in DAILY_10Y.values())) + ["OECD"], w=20, h=16, raw=True, refetch=3600000, dynamicSource=True, sourceParam=RATE_HISTORY_SOURCES, strip=[RANGE_STRIP]),
        _w("x_rates_by_country", "Interest Rates by Country", "Overnight, 3-month and 10-year rates for about 45 countries, with the 10Y-3M slope and 10-year changes (monthly).", "table", "/x/rates_by_country",
           [SRC_PARAM], "Rates", ["OECD"], w=20, h=18, refetch=3600000, dynamicSource=True, sourceParam=RATE_SOURCES,
           cols=[_col("country", "Country", "text", pinned="left"), _yld("overnight", "Overnight", "Immediate (overnight interbank) rate."), _yld("m3", "3M", "3-month interbank rate."),
                 _yld("y10", "10Y", "10-year government bond yield."), _bp("slope", "10Y-3M", "10-year minus 3-month, in basis points.", tenths=True),
                 _bp("y10_chg_1m", "10Y 1M chg", "Change in the 10-year yield over one month.", tenths=True), _bp("y10_chg_1y", "10Y 1Y chg", "Change in the 10-year yield over one year.", tenths=True),
                 _col("as_of", "As of", "text", "Month of the oldest rate shown in the row."),
                 _col("note", "Note", "text", "A rate whose series stopped more than 3 months before the newest month is left blank and named here with its last month.")]),
        _w("x_fx_matrix", "Currency Cross Rates", "Cross rates of the major currencies (like Bloomberg FXC): each row is one unit of that currency priced in the column currency, with its change against the dollar today and this year.",
           "table", "/x/fx_matrix", [], "Boards", YAHOO, w=24, h=12,
           cols=[_col("ccy", "1 unit of", "text", pinned="left")] + [_col(c, c, tip=f"Price in {c}.") for c in FX_MATRIX]
                + [_pct("chg_1d", "vs USD 1D", "Change of the row currency against the U.S. dollar since the previous close."),
                   _pct("ytd", "vs USD YTD", "Change of the row currency against the U.S. dollar this year."), _col("as_of", "As of", "dateString", hide=True)]),
        _w("x_fx_moves", "Currency strength vs. pair move", "Separates a currency's own move from the dollar's. Own strength: the average move (geometric, equal weights, "
           "not trade weighted) against the other seven majors. Against USD only: that one exchange rate, signed so + = currency stronger. Under each currency: the pair as quoted.",
           "chart", "/x/fx_moves", [_p("period", "Period", "1D", "Change window.", typ="tabs", options=PERIODS)],
           "Performance", YAHOO, w=20, h=20, raw=True, strip=[PERIOD_STRIP], titlePeriod="period"),
        _w("x_fx_trend", "Currency strength over time", "One panel per major, on one scale: its own strength against the other seven majors, and its move against the U.S. dollar "
           "alone (up = currency stronger). Where only the second line moves, it was the dollar that moved.",
           "chart", "/x/fx_trend", [_p("period", "Period", "3M", "Look-back window.", typ="tabs", options=[p for p in LONG_PERIODS if p["value"] in ("1M", "3M", "6M", "YTD", "1Y")])],
           "Performance", YAHOO, w=20, h=20, raw=True, strip=[PERIOD_STRIP], titlePeriod="period"),
        _w("x_country_monitor", "Country Monitor", "Latest actuals for the main economies (like Bloomberg ECST, without consensus): real GDP growth, consumer-price inflation, unemployment, "
           "policy rate, 3-month and 10-year rates. Click a country to load it in the country widgets on this dashboard.",
           "table", "/x/country_monitor", [], "Economy", ["Eurostat", "OECD", "IMF", "BIS", "NY Fed", "ECB"], w=40, h=16, refetch=3600000, dynamicSource=True,
           cols=[_col("country", "Country", "text", "Click a country to load it in the country widgets on this dashboard.", pinned="left", **CLICK_COUNTRY),
                 _pct("gdp_yoy", "GDP y/y", "Real GDP, change against the same quarter a year earlier: Eurostat for the euro area, its members listed, Sweden and Switzerland, else the OECD.", heat=False), _col("gdp_q", "Quarter", "text"),
                 _col("gdp_series", "GDP series", "text", "The series the GDP figure comes from, and Eurostat's flag when it is provisional or estimated.", hide=True, explains=["gdp_yoy"]),
                 _lvl("cpi_yoy", "CPI y/y", "National consumer price index, change over twelve months (IMF). The euro area has none: see HICP."), _col("cpi_m", "Month", "text"),
                 _lvl("hicp_yoy", "HICP y/y", "Harmonised index of consumer prices, change over twelve months (Eurostat): one definition across the EU, the ECB's measure. "
                      "Shown for the euro area, its members listed, Sweden and Switzerland; Eurostat has none for the others. It can differ from the national index by several tenths of a point."), _col("hicp_m", "HICP month", "text"),
                 _col("hicp_series", "HICP series", "text", "The series the HICP figure comes from.", hide=True, explains=["hicp_yoy"]),
                 _lvl("unemp", "Unemployment", "Unemployment rate, seasonally adjusted (Eurostat for its countries, else the OECD's harmonised rate). Empty where neither has a monthly series."), _col("unemp_m", "Month ", "text"),
                 _col("unemp_series", "Unemp. series", "text", "The series the unemployment figure comes from (dataset, country, frequency, adjustment).", hide=True, explains=["unemp"]),
                 _col("unemp_vintage", "Unemp. vintage", "text", "The release the unemployment figure is from: the day Eurostat updated the series, or the OECD's was retrieved.", hide=True, explains=["unemp"]),
                 _policy("policy", "Policy rate", "Central-bank policy rate: the Federal Reserve's from the New York Fed (midpoint of the target range), the ECB's deposit facility rate from the ECB, the others from BIS."), _col("policy_d", "Rate date", "text", "Date of the policy rate shown."),
                 _yld("m3", "3M", "3-month rate: bill yield from the daily curve, else the OECD's 3-month interbank rate."),
                 _yld("y10", "10Y", "10-year government bond yield."), _bp("slope", "10Y-3M", "10-year yield minus 3-month bill yield, in basis points. Only where both come from the daily government curve (a 10-year bond minus an interbank rate is not a curve slope)."),
                 _col("rates_as_of", "Rates as of", "text"), _col("rates_src", "Rates data", "text", "daily = official daily yields; monthly = OECD averages. In brackets: older data, or a 3M that is the OECD's monthly interbank rate."),
                 _col("rates_basis", "Rates source", "text", "Who publishes the 10-year yield and what it is: par, zero-coupon, constant maturity, yields of actual bonds or monthly averages."), _col("key", "Key", "text", hide=True)]),
        _w("x_cpi_history", "Inflation by Country", "Consumer-price inflation (year over year) for the countries you pick, from the IMF; the euro area is the harmonised index (HICP).",
           "chart", "/x/cpi_history",
           [_p("country", "Countries", "united_states,euro_area,united_kingdom,japan", "One or more countries.", options=PLAIN_COUNTRY_OPTIONS, multiSelect=True),
            _p("start", "Since (year)", "2015", "First year shown.")],
           "Economy", ["IMF"], w=20, h=16, raw=True, refetch=3600000, strip=[RANGE_STRIP]),
        _w("x_sp500_multiples", "S&P 500 Valuation Multiples", "Historical S&P 500 P/E, Shiller CAPE, dividend and earnings yields, price-to-sales, price-to-book and per-share fundamentals back to 1871 (multpl.com).",
           "chart", "/x/sp500_multiples",
           [_p("series_name", "Series", "pe_month,shiller_pe_month", "One or more S&P 500 valuation series (up to four, at most two units).", options=multpl.OPTIONS, multiSelect=True)],
           "Valuation", ["multpl.com"], w=40, h=18, raw=True, refetch=3600000, dynamicSource=True, strip=[RANGE_STRIP]),
        _w("x_econ_calendar", "Economic Calendar", "Scheduled economic releases worldwide, soonest first: actual, consensus and previous as the source "
           "prints them, and how much each release usually moves markets. Times are New York time. From Investing.com; Nasdaq when it does not answer.",
           "table", "/x/econ_calendar",
           [_p("country", "Countries", "", "Countries or currency codes, comma-separated (e.g. United States, Euro Zone, JPY). Empty: all."),
            _p("importance", "Importance", "all", "Expected market impact.", options=econcal.IMPORTANCE_OPTIONS),
            _p("window", "Days", "upcoming", "Which days to list (New York days; weeks run Monday to Sunday).", show=False, options=econcal.WINDOW_OPTIONS),
            _p("day", "Day", None, "One day to list (overrides the Days chips).", typ="date", show=False)],
           "Economy", ["Investing.com"], w=40, h=22, refetch=600000, dynamicSource=True,
           strip=[{"param": "window", "kind": "param", "controls": True, "clears": ["day"]},
                  {"param": "day", "kind": "date", "controls": True, "clears": ["window"], "tip": "Show one day's releases"}],
           cols=[_col("date", "Date", "dateString", "Release time in New York time; a plain date for all-day, tentative and holiday rows.", pinned="left"),
                 _col("country", "Country", "text"), _col("currency", "Ccy", "text", "Currency of the country."),
                 _col("event", "Event", "text", "The release and the period it covers (bold: high importance).",
                      renderFn="textClass", renderFnParams={"field": "importance", "classes": {"High": "strong"}}),
                 _col("importance", "Importance", "text", "Investing.com's expected market impact (Low, Medium, High); Holiday = markets closed.",
                      renderFn="textClass", renderFnParams={"classes": IMPORTANCE_CLASSES}),
                 _col("actual", "Actual", "text", "As published, with its own unit. Green: better than the consensus for the currency; red: worse (Investing.com's rating).",
                      renderFn="textClass", renderFnParams={"field": "vs_consensus", "classes": {"Better": "pos", "Worse": "neg"}}, **fed),
                 _col("consensus", "Consensus", "text", "Investing.com's consensus forecast, with its own unit.", **fed),
                 _col("previous", "Previous", "text", "The previous period's value (after any revision).", **fed),
                 _col("revised_from", "Previous before revision", "text", "The previous period's value as first published, when it was since revised.", hide=True, **fed),
                 _col("vs_consensus", "Vs consensus", "text", "Better or worse than the consensus, as Investing.com rates it for the currency.", hide=True),
                 _col("time_note", "Time note", "text", "All Day or Tentative when the source gives no release time.", hide=True, explains=["date"]),
                 _col("convention", "Basis", "text", "What the figure is where its name does not say it (the upper bound of the Fed's target range, the ECB's main refinancing rate).", hide=True)]),
        _w("x_earnings_calendar", "Earnings Calendar", "Company earnings reports, soonest first and the largest companies first each day "
           "(market caps compared within one currency, U.S. dollars first): "
           "EPS and revenue against the consensus (green: beat, red: miss, as Investing.com rates them), the surprise, reporting time and "
           "market cap; for the largest U.S. reports of the last 7 days, the results filing at the SEC (8-K) and its release. From Investing.com; Nasdaq (U.S. listings) when it does not answer. Investing.com leaves out some small caps on "
           "light days, and dates far ahead are projections.",
           "table", "/x/earnings_calendar",
           [_p("country", "Countries", "United States", "Countries, comma-separated (e.g. United States, Japan); all = every country."),
            _p("window", "Days", "upcoming", "Which days to list (New York days; weeks run Monday to Sunday).", show=False, options=econcal.WINDOW_OPTIONS),
            _p("day", "Day", None, "One day to list (overrides the Days chips).", typ="date", show=False)],
           "Estimates", ["Investing.com"], w=40, h=22, refetch=600000, dynamicSource=True,
           strip=[{"param": "window", "kind": "param", "controls": True, "clears": ["day"]},
                  {"param": "day", "kind": "date", "controls": True, "clears": ["window"], "tip": "Show one day's reports"},
                  {"param": "country", "kind": "toggle", "on": "all", "off": "United States", "label": "All countries",
                   "tip": "Every country's reports (off: U.S. listings only)"}],
           cols=[_col("report_date", "Date", "dateString", "Report date as the source lists it (the company's reporting day).", pinned="left"),
                 _col("symbol", "Symbol", "text", "Click to open the company. Blank where the source's ticker has no unambiguous Yahoo Finance "
                      "spelling (listings outside the U.S. and Japan).", pinned="left", **OPEN_SYMBOL),
                 _col("name", "Company", "text"), _col("country", "Country", "text", "Country of the listing (not always the company's home)."),
                 _col("reporting_time", "Time", "text", "Before market open or after market close; blank when the source does not say.", showIfAny=True),
                 _col("eps_consensus", "EPS est.", tip="Consensus EPS forecast, in Ccy (blank Ccy: as the source publishes it, see the note).", decimalPlaces=2, maxDecimals=4),
                 _col("eps_actual", "EPS", tip="Reported EPS. Green: beat, red: miss (Investing.com's rating).", decimalPlaces=2, maxDecimals=4,
                      renderFn="textClass", renderFnParams={"field": "eps_result", "classes": {"Beat": "pos", "Miss": "neg"}}),
                 _pct("eps_surprise", "EPS surprise", SURPRISE_TIP, heat=False),
                 _col("revenue_consensus", "Revenue est.", tip="Consensus revenue forecast for the quarter, in Ccy."),
                 _col("revenue_actual", "Revenue", tip="Reported revenue. Green: beat, red: miss (Investing.com's rating).",
                      renderFn="textClass", renderFnParams={"field": "revenue_result", "classes": {"Beat": "pos", "Miss": "neg"}}),
                 _pct("revenue_surprise", "Rev. surprise", SURPRISE_TIP, heat=False),
                 _col("sec_filed", "8-K filed", "dateString", "Day the company filed its results with the SEC (Form 8-K, item 2.02): the filing day, not the hour of the "
                      "release. Looked for on the 40 largest U.S. reports of the last 7 days among the days shown; blank elsewhere, and for foreign companies, which file no 8-K."),
                 _col("release_url", "Release", "text", "The earnings release filed with that 8-K (exhibit 99.1 or 99). Its GAAP figures can differ from the EPS "
                      "shown here, which is the source's and often adjusted.", linkLabel="EX-99"),
                 _col("currency", "Ccy", "text", "Currency of EPS and revenue, only where checked (Japanese listings: JPY). Blank: the "
                      "source names none (U.S. listings are mostly in USD, but not all; see the note)."),
                 _col("market_cap", "Market cap", tip="Market capitalisation in Cap ccy (USD for U.S. listings, JPY for Japanese ones; "
                      "blank elsewhere)."),
                 _col("mcap_currency", "Cap ccy", "text", "Currency of the market cap (blank: the source names none, see the note)."),
                 _col("period_ending", "Period end", "text", "Month the reported fiscal quarter ends."),
                 _col("eps_result", "EPS beat/miss", "text", "Beat, Miss or In line, as Investing.com rates the reported EPS.", hide=True),
                 _col("revenue_result", "Revenue beat/miss", "text", "Beat, Miss or In line, as Investing.com rates the reported revenue.", hide=True),
                 _col("ticker", "Source ticker", "text", "The ticker as the source prints it (HEIa = HEI-A).", hide=True)]),
        _w("x_data_status", "Data status", "Which data sources are broken upstream right now, which API keys are set and how many cards use each, and the known limits of free data.",
           "markdown", "/x/data_status", [], "Reference", ["Terminal"], w=40, h=20, refetch=3600000),
    ]
    out.extend(_stage3())
    out.extend(_financials())
    out.append(_fundamental_chart())
    out.extend(_short_volume())
    out.extend(_plumbing())
    out.extend(_treasury_supply())
    out.extend(_futures_curves())
    out.extend(_cot())
    out.extend(_curve_rv())
    out.extend(_tips_ops())
    out.extend(_fx_carry())
    out.extend(_crypto_perps())
    out.extend(_crypto_onchain())
    out.extend(_bis())
    out.extend(_imf())
    out.extend(_customs())
    out.extend(_segments())
    out.extend(_form_13f())
    out.extend(_oil_scorecard())
    out.extend(_agri_desk())
    out.extend(_sec_events())
    out.extend(_offerings())
    out.extend(_credit())
    from composite.gov.cards import cards as gov_cards      # imported late: the modules import composite
    out.extend(gov_cards(_w, _p, _col))
    return columns.stamp_x_units({w["widgetId"]: w for w in out})      # every number column declares its unit


SYM = [_p("symbol", "Symbol", "AAPL", "Ticker (Yahoo Finance spelling; U.S. filers use SEC figures).")]
PSYM = [_p("symbol", "Symbol", "AAPL", "Ticker (Yahoo Finance spelling).")]          # cards that use prices or options only


FIN_SOURCES = {"param": "source", "options": [{"label": "SEC for U.S. filers, Yahoo elsewhere", "value": "auto"},
                                              {"label": "SEC EDGAR (U.S. filers)", "value": "sec"}, {"label": "Yahoo Finance", "value": "yfinance"}]}
FILINGS_READ = "Several company filings are being read"        # "waits": what a card says while its first answer takes long, where one source name says too little
FIN_STATEMENTS = (("x_financials", "income", "Income statement", "an LTM column (last twelve months: FY + year-to-date - the same "
                   "period a year earlier, or the last four quarters)"),
                  ("x_financials_balance", "balance", "Balance sheet", "an MRQ column (the latest quarter as reported; balances are never summed)"),
                  ("x_financials_cash", "cash", "Cash flow statement", "an LTM column (last twelve months: FY + year-to-date - the same "
                   "period a year earlier, or the last four quarters)"))


def _financials():
    """The three statements from /x/financials: SEC filings for U.S. filers (Yahoo elsewhere), fiscal years beside LTM / MRQ."""
    return [
        _w(wid, name, f"{name} as filed: SEC 10-K / 10-Q figures for U.S. filers, Yahoo Finance for listings elsewhere, in the "
           f"reporting currency with its accounting standard when the filing declares it, or translated into USD, EUR, GBP or JPY. "
           f"Annual view: the fiscal years with {extra}.",
           "table", "/x/financials",
           SYM + [{"paramName": "statement", "value": st, "show": False},
                  _p("period", "Period", "annual", "Fiscal years (with LTM / MRQ) or quarters.",
                     options=[{"label": "Annual", "value": "annual"}, {"label": "Quarterly", "value": "quarter"}]),
                  _p("currency", "Currency", "reported", "As reported, or translated at the "
                     + ("rate of each balance sheet date" if st == "balance" else "average rate of each period") + " (ECB reference rates).",
                     options=[{"label": c if c.isupper() else "Reported", "value": c} for c in statement_fx.CHOICES]),
                  {"paramName": "source", "label": "Source", "value": "auto", "type": "text", "optional": True, "show": False,
                   "options": FIN_SOURCES["options"]}],
           "Financials", ["SEC", "Yahoo Finance"], w=40, h=18, refetch=3600000, dynamicSource=True, sourceParam=FIN_SOURCES,
           strip=[{"param": "currency", "kind": "param"}])
        for wid, st, name, extra in FIN_STATEMENTS]


def _fundamental_chart():
    """The same symbol and statement sources as Company > Financials."""
    return _w("x_fundamental_chart", "Fundamental Chart", "Plot two to four income statement metrics. Amounts are in millions "
              "of reporting currency. Margins and growth use a percentage scale. The latest LTM is separate from fiscal years.",
              "chart", "/x/fundamental_chart",
              SYM + [_p("source", "Source", "auto", options=FIN_SOURCES["options"], show=False),
                     _p("period", "Period", "annual", typ="tabs", options=[{"label": "Annual", "value": "annual"},
                                                                          {"label": "Quarterly", "value": "quarter"}]),
                     _p("metrics", "Metrics", "revenue,op_margin", "Choose 2 to 4 income metrics.", multiSelect=True,
                        options=[{"label": name, "value": k} for k, name in fundamental_chart.METRICS.items()]),
                     _p("limit", "Periods", "10", "Show 2 to 20 periods. Yahoo supplies up to five."),
                     _p("include_ltm", "Latest LTM", "yes", "Append the latest twelve months on annual charts when available.",
                        options=[{"label": "Yes", "value": "yes"}, {"label": "No", "value": "no"}])],
              "Financials", ["SEC", "Yahoo Finance"], w=40, h=22, raw=True, refetch=3600000, dynamicSource=True,
              sourceParam=FIN_SOURCES, strip=[PERIOD_STRIP],
              cols=[_col("period_ending", "Period end", "text"), _col("period_label", "Period", "text", pinned="left"),
                    _col("currency", "Currency", "text", "Reporting currency."),
                    *(_col(k, name + " (mn)", tip=name + " in millions of reporting currency.", decimalPlaces=2)
                      for k, name in fundamental_chart.AMOUNTS.items()),
                    _pct("op_margin", "Operating margin", "Operating income divided by positive revenue."),
                    _pct("net_margin", "Net margin", "Net income divided by positive revenue."),
                    _pct("revenue_yoy", "Revenue YoY", "Revenue growth from the same fiscal period a year earlier."),
                    _pct("revenue_qoq", "Revenue QoQ", "Revenue growth from the preceding quarter. Blank on annual charts.")])


def _short_volume():
    """FINRA off-exchange volume from /x/short_volume: daily Reg SHO short volume and weekly ATS / non-ATS OTC volume."""
    return [
        _w("x_short_volume", "Daily Short Volume (FINRA Reg SHO)", "Off-exchange (TRF/ORF) short and non-short volume per day from FINRA's "
           "Reg SHO file (published about 6 PM ET), short % of that volume with its 20-day average, and the daily close. Includes "
           "market-maker short sales: not short interest or net directional positioning. U.S. listings only.",
           "chart", "/x/short_volume", PSYM + [{"paramName": "mode", "value": "daily", "show": False}],
           "Shorts & Dark Pool", ["FINRA", "Yahoo Finance"], w=20, h=18, raw=True, refetch=3600000, strip=[RANGE_STRIP]),
        _w("x_darkpool_ats", "Weekly Off-Exchange ATS/OTC Volume (FINRA)", "Shares traded each week on alternative trading systems "
           "(dark pools) and other OTC venues, from FINRA OTC Transparency, with the week's last close. FINRA publishes these "
           "weeks with a 2–4 week reporting lag. U.S. listings only.",
           "chart", "/x/short_volume", PSYM + [{"paramName": "mode", "value": "weekly_ats", "show": False}],
           "Shorts & Dark Pool", ["FINRA", "Yahoo Finance"], w=20, h=18, raw=True, refetch=3600000, strip=[RANGE_STRIP]),
        _w("x_short_interest_chart", "Consolidated Short Interest (FINRA)", "Twice-monthly short positions in shares, "
           "change since the previous settlement and days to cover. Separate from daily Reg SHO volume. U.S. listings only.",
           "chart", "/x/short_interest_chart", PSYM, "Shorts & Dark Pool", ["FINRA"], w=20, h=18, raw=True, refetch=3600000),
        _w("x_sec_ftd", "Fails to Deliver (SEC)", "Daily outstanding fail balances in shares and USD across the latest "
           "four SEC files. Balances cannot be added across dates. Published with a 15–30 day lag. U.S. listings only.",
           "chart", "/x/sec_ftd", PSYM, "Shorts & Dark Pool", ["SEC"], w=20, h=18, raw=True, refetch=3600000),
    ]


def _stage3():
    """Stage 3 views (valuation, risk, FX differential, bonds, ETFs, options analytics)."""
    import optionsx
    import risk
    import valuation
    rng = _p("range", "Window", "1Y", "Look-back window.", typ="tabs", options=[{"label": k, "value": k} for k in risk.RANGES])
    frq = _p("freq", "Frequency", "auto", "Auto: daily when every symbol closes in the same market, else Friday closes (mixed time zones, FX, crypto).", options=risk.FREQ_OPTIONS)
    ff_window = _p("window", "Regression window", "36M", "Months of returns in each regression.", typ="tabs", options=[{"label": k, "value": k} for k in risk.WINDOWS])
    ff_region = _p("region", "Factor region", "auto", "Whose stocks the factors are built from. By listing: the U.S. for a U.S. ticker, Europe for SAP.DE.", options=risk.REGION_OPTIONS)
    risk_cols = [_col("symbol", "Symbol", "text", pinned="left", **OPEN_SYMBOL),
                 _col("vol", "Volatility", tip="Annualised standard deviation of returns at the stated frequency, percent.", decimalPlaces=1, suffix="%"),
                 _col("sharpe", "Sharpe", tip="Mean excess return over the average 3-month T-bill, annualised, divided by annualised volatility.", decimalPlaces=2),
                 _col("max_dd", "Max drawdown", tip="Largest fall from a running high in the window, daily closes, percent.", decimalPlaces=1, suffix="%"),
                 _col("beta", "Beta", tip="Covariance with the benchmark / variance of the benchmark, same returns.", decimalPlaces=2),
                 _col("ret_1y", "Return", tip="First to last close in the window. Price return excludes distributions. Total return reinvests them.", decimalPlaces=1, suffix="%"),
                 _col("periods", "Periods", tip="Return periods used (common dates).", formatterFn="int", hide=True)]
    return [
        _w("x_correlation", "Cross-asset correlation", "Correlation of returns between the symbols over the window: daily on common dates when all close in one market, "
           "else Friday closes (mixed time zones, FX, crypto), as the note says.", "chart", "/x/correlation",
           [_p("symbols", "Symbols", risk.DEFAULT, "Yahoo Finance tickers, comma separated (up to 20)."), frq],
           "Risk", YAHOO, w=20, h=18, raw=True, refetch=3600000, strip=[RANGE_STRIP]),
        _w("x_risk_stats", "Risk statistics", "Annualised volatility, Sharpe ratio (vs the average 3-month T-bill), max drawdown, beta and return over the window.",
           "table", "/x/risk_stats", [_p("symbols", "Symbols", risk.DEFAULT, "Yahoo Finance tickers, comma separated."), _p("benchmark", "Benchmark", "SPY", "For beta."), rng, frq],
           "Risk", ["Yahoo Finance", "FRED"], w=20, h=18, refetch=3600000, cols=risk_cols),
        _w("x_peer_risk", "Risk vs peers", "The company and its peers (the comps list, or the peers you set there): annualised volatility, Sharpe ratio, "
           "max drawdown, beta vs the S&P 500 and return over the window.", "table", "/x/risk_stats",
           PSYM + [{"paramName": "peers", "value": None, "show": False}, _p("benchmark", "Benchmark", "SPY", "For beta."), rng],
           "Risk", ["Yahoo Finance", "FRED"], w=20, h=14, refetch=3600000, cols=risk_cols, symbolList="peers"),
        _w("x_factor_exposures", "Fama-French factor exposures", "What a stock, fund or index behaves like: its monthly return over the Treasury bill regressed on the five Fama-French factors "
           "and momentum. 1.0 on Market moves with the market; a negative Value loading behaves like growth stocks. Alpha is what the factors leave unexplained, percent a year. "
           "In U.S. dollars, against the factors of the listing's region.",
           "table", "/x/factor_exposures", [_p("symbols", "Symbols", risk.FACTOR_DEFAULT, "Yahoo Finance tickers of stocks, funds or stock indices, comma separated (up to 20)."), ff_window, ff_region],
           "Risk", ["Fama-French", "Yahoo Finance"], w=40, h=15, refetch=3600000, strip=[{"param": "window", "kind": "param"}], cols=[
               _col("symbol", "Symbol", "text", pinned="left", **OPEN_SYMBOL),
               *(_col(k, risk.FACTORS[k], tip=tip, decimalPlaces=2, signed=True, unit="ratio") for k, tip in (
                   ("mkt", "Loading on the market's return over the Treasury bill."), ("smb", "Loading on small minus big companies: positive behaves like small caps."),
                   ("hml", "Loading on high minus low book-to-market: positive behaves like value, negative like growth."),
                   ("rmw", "Loading on robust minus weak operating profitability."), ("cma", "Loading on companies that invest conservatively minus aggressively."),
                   ("mom", "Loading on the past year's winners minus losers."))),
               _col("alpha", "Alpha", tip="12 x the monthly intercept, percent a year: the return the six factors leave unexplained.", decimalPlaces=1, signed=True, suffix="%"),
               _col("alpha_t", "Alpha t", tip="Alpha divided by its standard error. Between about -2 and 2, it may well be chance.", decimalPlaces=1, signed=True, unit="ratio"),
               _col("r2", "R²", tip="Share of the monthly variation the six factors explain, 0 to 1.", decimalPlaces=2, unit="ratio"),
               _col("months", "Months", tip="Monthly returns in the regression.", formatterFn="int", unit="count"),
               _col("region", "Factors", "text", "Region of the factors used."), _col("to", "To", "date", "End of the last month used.", hide=True)]),
        _w("x_factor_history", "Rolling Fama-French Factor Exposures", "One stock, fund or index: its loading on each of the five Fama-French factors and momentum, its alpha and R², estimated again "
           "every month over the 24, 36 or 60 months ending there. Shows a change of style; one unusual month stays in the figures for the whole window.",
           "chart", "/x/factor_history", [_p("symbol", "Symbol", "QQQ", "Yahoo Finance ticker of a stock, fund or stock index."), ff_window, ff_region],
           "Risk", ["Fama-French", "Yahoo Finance"], w=40, h=20, raw=True, refetch=3600000, strip=[RANGE_STRIP, {"param": "window", "kind": "param"}]),
        _w("x_bond_pricer", "Bond pricer", "Price to yield (or yield to price) for the bond clicked above, settled T+1 by default: accrued interest, yield to maturity, "
           "modified duration, convexity, DV01 and the price after yield moves of 50, 100 and 200 bp each way (a move down that ends below 0% is left blank). Semiannual, 30/360, per 100 par; fixed-rate bonds; callables to maturity.",
           "markdown", "/x/bond_pricer",
           [_p("cusip", "CUSIP", None, "The bond (a click on a CUSIP above sets it)."), _p("price", "Clean price", None, "Price per 100 par; blank = last TRACE sale."),
            _p("ytm", "Yield (%)", None, "Yield to maturity in percent; overrides the price."),
            _p("settlement", "Settlement", None, "YYYY-MM-DD. Blank uses the next regular US business day from today in New York.")],
           "Credit", ["FINRA"], w=16, h=16, refetch=900000),
        _w("x_debt_maturity_wall", "Debt maturity wall", "Long-term debt principal due in each of the next five fiscal years and after, from the issuer's latest "
           "10-K (SEC XBRL), including debt schedule and principal maturities. U.S. filers only. The source menu links to its 10-K and 424B prospectus filings on EDGAR.",
           "chart", "/x/debt_maturity_wall", [_p("company", "Company", "AAPL", "U.S. ticker of the issuer.")],
           "Credit", ["SEC"], w=16, h=16, raw=True, refetch=3600000),
        _w("x_etf_overlap", "ETF overlap (N-PORT)", "Two funds' latest SEC N-PORT portfolios side by side: weight overlap (sum of the smaller weight of each common holding), "
           "the count in common, and the common holdings with both weights. Matched by CUSIP, ISIN, then name. N-PORT is quarterly and public about 60 days after the quarter.",
           "table", "/x/etf_overlap", [_p("symbol", "Fund 1", "SPY", "First fund (a registered fund that files N-PORT)."), _p("symbol2", "Fund 2", "QQQ", "Second fund.")],
           "Funds", ["SEC"], w=20, h=18, refetch=3600000,
           cols=[_col("name", "Holding", "text", pinned="left"),
                 _col("weight_a", "Fund 1 weight", tip="Weight in the first fund, percent of net assets (N-PORT).", decimalPlaces=2, suffix="%"),
                 _col("weight_b", "Fund 2 weight", tip="Weight in the second fund, percent of net assets (N-PORT).", decimalPlaces=2, suffix="%"),
                 _col("overlap", "Overlap", tip="The smaller of the two weights: what both funds hold in common, percent.", decimalPlaces=2, suffix="%")]),
        _w("x_gex_strike", "Gamma exposure by strike", "Net dealer gamma exposure (GEX) per strike ($ millions per 1% move) and options positioning, assuming dealers are long the calls and short the "
           "puts open; Black-Scholes gamma from Yahoo implied volatility. Spot and Max Pain marked. Nearest monthly expiry, or every expiry within 60 days.",
           "chart", "/x/gex_strike", PSYM + [_p("expiry", "Expiries", "monthly", "Nearest monthly (third Friday) or all expiries within 60 days.", typ="tabs", options=optionsx.EXPIRY_OPTIONS)],
           "Options", YAHOO, w=22, h=16, raw=True, refetch=900000, strip=[VIEW_STRIP | {"param": "expiry"}]),
        _w("x_vol_cone", "Volatility cone", "Realised volatility (RV) cone over 10 to 126 trading days: today's value against the range of the last year (min, quartiles, max), "
           "with the at-the-money implied volatility (IV) term structure of each expiry on top.", "chart", "/x/vol_cone", PSYM,
           "Options", YAHOO, w=18, h=16, raw=True, refetch=900000),
        _w("x_fx_rate_diff", "Spot vs 2-year rate differential", "A currency pair against the 2-year government yield differential (base minus quote, bp): "
           "U.S. H.15 par yields, other legs from the central banks' daily curves (euro: Germany). About one year of daily data; the note gives the "
           "60-day correlation of daily changes.", "chart", "/x/fx_rate_diff",
           [_p("pair", "Pair", "EURUSD", "Currency pair.", options=risk.PAIR_OPTIONS)],
           "Rates", ["Yahoo Finance", "Bundesbank", "FRED"], w=22, h=16, raw=True, refetch=3600000, dynamicSource=True),
        _w("x_valuation_bands", "Valuation bands", "P/E (TTM), EV/EBITDA (TTM), EV/Sales (TTM), P/S (TTM) or P/B on daily closes over 3, 5 or 10 years, with the median and 10th-90th "
           "percentile band and today's percentile (historical multiples & ADR/share-class scaling). U.S. filers: SEC figures, each counted from its filing date (or deadline if earlier). "
           "Others: Yahoo annual statements, each year from 90 days after its end. Dashed: the median of the same multiple today over the "
           "company's peers (Comparable companies, three or more), a current level and not their history.",
           "chart", "/x/valuation_bands", SYM + [_p("measure", "Multiple", "pe", "Which multiple (banks: P/E, P/S and P/B only).", typ="tabs", options=valuation.OPTIONS),
                                                 _p("years", "Window", "5", "Look-back window in years.", typ="tabs", options=valuation.WINDOW_OPTIONS)],
           "Valuation", ["SEC", "Yahoo Finance"], w=24, h=16, raw=True, refetch=3600000, dynamicSource=True, strip=[VIEW_STRIP | {"param": "measure"}, VIEW_STRIP | {"param": "years"}]),
        _w("x_ratios", "Financial ratios", "Valuation, growth, profitability, capital efficiency, financial health and per-share figures of one company, worked out from its own statements (SEC filings "
           "for U.S. filers, Yahoo Finance elsewhere), all from one source: the last twelve months and five fiscal years, or eight quarters. Multiples at the close of the end of each period, on the figures public "
           "that day; today's over the consensus of the next two fiscal years. Which ratios are shown depends on the kind of company (banks, REITs). NM: not meaningful, the denominator is zero or negative.",
           "table", "/x/ratios",
           SYM + [_p("period", "Period", "annual", "Fiscal years or quarters, both with the last twelve months.",
                     options=[{"label": "Annual", "value": "annual"}, {"label": "Quarterly", "value": "quarter"}]),
                  _p("currency", "Per-share currency", "reported", "The figures per share as reported, or translated at the average rate of each period (book value at the rate of its last day). Ratios do not change.",
                     options=[{"label": c if c.isupper() else "Reported", "value": c} for c in statement_fx.CHOICES]),
                  {"paramName": "source", "label": "Source", "value": "auto", "type": "text", "optional": True, "show": False, "options": FIN_SOURCES["options"]}],
           "Valuation", ["SEC", "Yahoo Finance"], w=40, h=26, refetch=3600000, dynamicSource=True, sourceParam=FIN_SOURCES, waits=FILINGS_READ,
           cols=[_col("period", "Period", "text", tip="LTM: the last twelve months. FY: a fiscal year. Q: a quarter.", pinned="left"), _col("period_ending", "Period end", "text")] +
                [_col(k, m[1], tip=f"{m[1]} = {m[3]}.", **{"pct": {"decimalPlaces": 1, "suffix": "%"}, "x": {"decimalPlaces": 2, "suffix": "x"}, "ccy": {"decimalPlaces": 2}}[m[2]])
                 for k, m in ratios.METRICS.items()] +
                [_col(k, n, "text", t, hide=True) for k, n, t in (("nm", "NM", "Ratios with no meaning in this period."), ("why", "Why blank", "Why a ratio has no figure."),
                                                                  ("marks", "Marks", "What is to be known of a figure."))] +
                [_col("close", "Close", tip="The price the multiples use, in the currency of the quote.", decimalPlaces=2), _col("price_currency", "Quoted in", "text"),
                 _col("price_date", "Price date", "text"), _col("figures_to", "Multiples over figures to", "text", tip="The end of the twelve months the multiples of this row are over: the latest public on the price date.")]),
        _w("x_roic_dupont", "ROE (DuPont) and ROIC", "Per fiscal year: ROE DuPont decomposition (net margin x asset turnover x equity multiplier) and return on invested "
           "capital (ROIC) = operating income x (1 - tax rate) / (debt + equity - cash), tax rate clipped to 0-35%. Balances are the average of the start and the end "
           "of the year; a line the statements leave out leaves its cell blank. Banks and mortgage REITs: DuPont only.",
           "table", "/x/roic_dupont", SYM, "Valuation", ["SEC", "Yahoo Finance"], w=16, h=16, refetch=3600000, dynamicSource=True,
           cols=[_col("fiscal_year_end", "Fiscal year end", "text", pinned="left"),
                 _col("net_margin", "Net margin", tip="Net income / revenue, percent.", decimalPlaces=1, suffix="%"),
                 _col("asset_turnover", "Asset turnover", tip="Revenue / average total assets, times.", decimalPlaces=2, suffix="x"),
                 _col("equity_multiplier", "Equity multiplier", tip="Average total assets / average equity, times.", decimalPlaces=2, suffix="x"),
                 _col("roe", "ROE", tip="Net income / average equity = the three columns before multiplied, percent; blank when the average equity is zero or negative.", decimalPlaces=1, suffix="%"),
                 _col("tax_rate", "Tax rate", tip="Income tax expense / pre-tax income, clipped to 0-35% (0 when pre-tax income is negative), percent.", decimalPlaces=1, suffix="%"),
                 _col("nopat", "NOPAT (mn)", tip="Operating income x (1 - tax rate), millions of the reporting currency (named under the table).", decimalPlaces=0),
                 _col("invested_capital", "Average invested capital (mn)", tip="Debt (without leases where the source tells them apart) + equity with minority interests - cash, average of the start and the end of the year, millions of the reporting currency.", decimalPlaces=0),
                 _col("roic", "ROIC", tip="NOPAT / average invested capital, percent; blank when that is zero or negative or a line is missing, and for banks and mortgage REITs.", decimalPlaces=1, suffix="%")]),
        _w("x_capital_alloc", "Capital allocation and dilution", "What a U.S. filer pays out and what it issues, the last twelve months and five fiscal years from its SEC statements: buybacks, dividends, "
           "free cash flow and stock-based compensation (SBC), and the change of the average diluted share count, net of shares issued and bought back. A line the filing "
           "does not name is blank, not zero. Banks and mortgage REITs: no free cash flow ratios.",
           "table", "/x/capital_alloc", SYM, "Valuation", ["SEC", "Yahoo Finance"], w=24, h=16, refetch=3600000, dynamicSource=True,
           cols=[_col("period", "Period", "text", tip="LTM: the last twelve months. FY: a fiscal year.", pinned="left"),
                 _col("period_ending", "Period end", "text"),
                 _col("buybacks", "Buybacks (mn)", tip="Cash paid to repurchase common stock, before money raised by issuing shares, millions of the reporting currency.", decimalPlaces=1),
                 _col("dividends", "Dividends (mn)", tip="Cash dividends paid, preferred ones too where the filing gives one line, millions of the reporting currency.", decimalPlaces=1),
                 _col("fcf", "FCF (mn)", tip="Free cash flow: operating cash flow - capital expenditure, millions of the reporting currency.", decimalPlaces=1),
                 _col("returned_fcf", "Returned / FCF", tip="(Buybacks + dividends) / free cash flow, percent. Above 100%: paid from cash or debt too.", decimalPlaces=1, suffix="%"),
                 _col("sbc", "SBC (mn)", tip="Stock-based compensation, a noncash cost, millions of the reporting currency.", decimalPlaces=1),
                 _col("sbc_revenue", "SBC / revenue", tip="Stock-based compensation / revenue, percent.", decimalPlaces=1, suffix="%"),
                 _col("sbc_fcf", "SBC / FCF", tip="Stock-based compensation / free cash flow, percent.", decimalPlaces=1, suffix="%"),
                 _col("shares", "Diluted shares (mn)", tip="Average diluted shares of the period, millions, restated for later stock splits.", decimalPlaces=0),
                 _col("shares_yoy", "Shares YoY", tip="Change of the average diluted shares on the same period a year earlier, percent. Below 0: fewer shares.", decimalPlaces=1, suffix="%")]),
    ]


def _plumbing():
    """Systemic-stress and market-plumbing charts (owner backlog 7): composite/rates/plumbing.py."""
    from composite.macro import mct                   # imported late: the modules import composite
    from composite.rates import plumbing as pl
    return [
        _w("x_sofr_spreads", "SOFR tail vs IORB (bp)", "SOFR 99th percentile minus the interest rate on reserve balances (IORB), and minus the "
           "SOFR 1st percentile, in basis points. NY Fed SOFR percentiles against FRED IORB, matched on the same business day only: a day "
           "without an IORB value of its own is left blank, never filled from the day before.",
           "chart", "/x/sofr_spreads", [], "Rates", ["NY Fed", "FRED"], w=20, h=16, raw=True, refetch=3600000, strip=[RANGE_STRIP]),
        _w("x_vol_regime", "Cboe Volatility Regime", "Compare short and long volatility indices. "
           "VIX/VIX3M above 1 signals backwardation and below 1 contango. Spot ratios differ from tradable VX futures carry. "
           "Tail risk shows VVIX and SKEW, Correlation the implied correlation and dispersion of S&P 500 stocks (COR1M, COR3M, DSPX, VIXEQ), "
           "Treasuries & EM the implied volatility of the TLT Treasury fund's price and of emerging-market stocks (VXTLT, VXEEM): levels with full-history percentile ranks.",
           "chart", "/x/vol_regime", [_p("view", "View", "term", "Spot index ratios, tail risk, implied correlation and dispersion, or volatility outside U.S. stocks.",
                                          typ="tabs", options=[{"label": "Term structure", "value": "term"}, {"label": "Tail risk", "value": "tail"},
                                                               {"label": "Correlation", "value": "correlation"}, {"label": "Treasuries & EM", "value": "assets"}])],
           "Risk", ["Cboe"], w=40, h=18, raw=True, refetch=3600000, strip=[RANGE_STRIP, VIEW_STRIP]),
        _w("x_ofr_fsi", "OFR Financial Stress Index", "Daily financial stress and contributions by category or region in index points. "
           "Positive levels indicate above-average stress. OFR publishes with a 2-business-day lag.",
           "chart", "/x/ofr_fsi", [_p("view", "Attribution", "categories", "Group contributions by category or region.", typ="tabs",
                                       options=[{"label": "Categories", "value": "categories"}, {"label": "Regions", "value": "regions"}])],
           "Risk", ["OFR"], w=40, h=16, raw=True, refetch=3600000, strip=[RANGE_STRIP, VIEW_STRIP]),
        _w("x_mct_inflation", "Core trend inflation (NY Fed MCT)", "Multivariate Core Trend: the persistent part of monthly core PCE inflation, percent "
           "at an annual rate, with its 68% probability band beside 12-month headline and core PCE. Sector views show what goods, services ex. housing and housing add to the "
           "gap from the 2017–2019 average, in percentage points. Monthly, the business day after the PCE release; the whole history is re-estimated each "
           "time. Not an official estimate of the New York Fed or the FOMC.",
           "chart", "/x/mct_inflation", [_p("view", "View", "trend", "The trend with its band, contributions by sector, or each sector split into its "
                                            "common and sector-specific part.", typ="tabs", options=mct.VIEW_OPTIONS)],
           "Economy", ["NY Fed"], w=40, h=18, raw=True, refetch=3600000, strip=[RANGE_STRIP, VIEW_STRIP]),
        _w("x_ofr_repo", "Repo rates and volumes by segment (OFR)", "OFR Short-term Funding Monitor, U.S. Repo Markets release (preliminary): "
           "overnight/open average rate (%) or transaction volume (USD bn) in the DVP, GCF and tri-party segments. The non-centrally "
           "cleared bilateral (NCCBR) collection is not in the public API.",
           "chart", "/x/ofr_repo", [_p("view", "Show", "rates", "Average rates (%) or transaction volumes (USD bn).", typ="tabs", options=pl.OFR_VIEW_OPTIONS)],
           "Rates", ["OFR"], w=20, h=16, raw=True, refetch=3600000, strip=[RANGE_STRIP, VIEW_STRIP]),
        _w("x_ndfi_loans", "Bank loans to nonbank lenders (H.8)", "Loans to nondepository financial institutions by all U.S. commercial banks "
           "(H.8, weekly, SA, USD bn) with the change over exactly 52 weeks. 2025 break: the revised Call Report Schedule RC-C "
           "(Memorandum item 17) reclassified loans; YoY is blank where its window spans the steps.",
           "chart", "/x/ndfi_loans", [], "Credit", ["FRED"], w=20, h=16, raw=True, refetch=3600000, strip=[RANGE_STRIP]),
        _w("x_auction_stress", "Treasury auction demand stress", "Per nominal coupon auction (reopenings included): primary-dealer takedown "
           "(primary-dealer accepted / competitive accepted, %), bid-to-cover, and High–Median Spread (Tail Proxy) in bp "
           "(Fiscal Data has no when-issued yield).",
           "chart", "/x/auction_stress", [_p("term", "Term", "10-Year", "Original term of the security.", typ="tabs", options=pl.TERM_OPTIONS)],
           "Rates", ["U.S. Treasury Fiscal Data"], w=20, h=24, raw=True, refetch=3600000, strip=[RANGE_STRIP, {"param": "term", "kind": "param"}]),
        _w("x_ust_leveraged_funds", "Leveraged funds in Treasury futures (CFTC TFF)", "Leveraged funds long minus short in the 2-, 5-, 10-year, "
           "Ultra 10-year, bond and Ultra bond futures, thousands of contracts (futures only, on CFTC TFF report dates). Below zero = net "
           "short, the futures leg of the cash-futures basis trade.",
           "chart", "/x/ust_leveraged_funds", [], "Positioning", ["CFTC"], w=20, h=16, raw=True, refetch=3600000, strip=[RANGE_STRIP]),
    ]


def _treasury_supply():
    """Treasury maturity wall (MSPD) and foreign holders (TIC): composite/rates/treasury_supply.py."""
    from composite.rates import treasury_supply as ts      # imported late: the module imports composite
    bn = dict(decimalPlaces=1, unit="USD bn")
    flow = dict(bn, renderFn="greenRed")
    return [
        _w("x_treasury_maturity_wall", "U.S. Treasury Maturity Wall", "Unmatured marketable Treasury debt by time left to maturity "
           "(six buckets counted from the statement date) and security class: Bills, Notes, Bonds, TIPS, FRNs, USD bn. Latest Monthly Statement of the "
           "Public Debt. With the weighted average maturity (WAM) of all of it and the average coupon (WAC) of nominal Notes and Bonds only. "
           "A static schedule of existing debt: no future issuance or refinancing is assumed.",
           "chart", "/x/treasury_maturity_wall", [], "Rates", ["U.S. Treasury Fiscal Data"], w=40, h=18, raw=True, refetch=3600000),
        _w("x_tic_foreign_holders", "Foreign holders of Treasuries (TIC)", "Foreign holdings of U.S. Treasury securities by country, latest month: total, share of all "
           "foreign holdings, changes, net purchases, valuation change and the short-term part, USD bn. By place of custody: Belgium, Luxembourg, the Cayman "
           "Islands, the UK and Ireland hold for owners elsewhere. Flows and valuation changes start in February 2023 (expanded TIC Form SLT).",
           "table", "/x/tic_foreign_holders", [_p("view", "Show", "major", "Major holders, every reported country, or overlapping summary totals.", typ="tabs", options=ts.VIEW_OPTIONS)],
           "Rates", ["U.S. Treasury TIC"], w=40, h=18, refetch=3600000, strip=[VIEW_STRIP],
           cols=[_col("country", "Country", "text", "Country where the holdings are booked (custody), not the ultimate owner's.", pinned="left"),
                 _col("holdings_bn", "Total Holdings ($bn)", tip="Treasury securities held at the end of the month, USD bn.", **bn),
                 _col("share_pct", "Foreign Share", tip="Share of the foreign total: total holdings / Grand Total of all foreign holders, percent.", decimalPlaces=1, suffix="%"),
                 _col("chg_1m_bn", "1M Chg ($bn)", tip="Total holdings minus the month before, USD bn.", **flow),
                 _col("chg_12m_bn", "12M Chg ($bn)", tip="Total holdings minus the same month a year before, USD bn.", **flow),
                 _col("net_bn", "Net Purch. ($bn)", tip="Net purchases by foreigners in the month, long and short term, USD bn (+ = bought).", **flow),
                 _col("lt_net_bn", "LT Net Purch. ($bn)", tip="Net purchases of long-term Treasuries (notes and bonds) in the month, USD bn.", **flow),
                 _col("lt_valchg_bn", "LT Val. Chg ($bn)", tip="Price change of the long-term holdings in the month, USD bn.", **flow),
                 _col("st_holdings_bn", "ST Holdings ($bn)", tip="Short-term Treasuries (bills) held at the end of the month, USD bn.", **bn),
                 _col("st_net_bn", "ST Net ($bn)", tip="Change in short-term holdings in the month (Treasury's estimate of net purchases), USD bn.", **flow),
                 _col("lt_holdings_bn", "LT Holdings ($bn)", tip="Long-term Treasuries held at the end of the month, USD bn.", hide=True, **bn)]),
    ]


def _futures_curves():
    """Commodity futures term structure: composite/markets/curves_comm.py."""
    from composite.markets import curves_comm as cc      # imported late: the module imports composite
    month = "Delivery month of the price beside it."
    return [
        _w("x_futures_term_structure", "Commodity futures term structure", "Front, next and six-month contract of WTI, natural gas, gold, copper, "
           "soybean and coffee futures: the front-next spread and the annualised slope to six months, contango or backwardation. "
           "Delayed Yahoo quotes; the shape of the curve, not a roll return.",
           "table", "/x/futures_term_structure", [_p("group", "Group", "all", "Which commodities to list.", typ="tabs", options=cc.GROUP_OPTIONS)],
           "Futures", YAHOO, w=40, h=12, strip=[{"param": "group", "kind": "param"}],
           cols=[_col("contract", "Contract", "text", "Commodity future.", pinned="left"), _col("root", "Root", "text", "Exchange symbol.", hide=True),
                 _col("structure", "Curve", "text", "Contango: six months out is dearer than the front. Backwardation: it is cheaper."),
                 _col("slope", "6M Slope (Ann.)", tip="(6M / front - 1) x 12 / months between the two deliveries. A simple rate, not a roll return.",
                      decimalPlaces=1, suffix="%", signed=True),
                 _col("front_month", "Front Month", "text", "Nearest delivery month still trading (gold and copper: active months)."),
                 _col("front", "Front", tip="Price of the front month, in the row's unit.", unit="row"),
                 _col("next_month", "Next Month", "text", month), _col("next", "Next", tip="Price of the delivery month after the front.", unit="row"),
                 _col("spread", "Front - Next", tip="Calendar spread: front minus next (+ = front dearer).", unit="row", signed=True),
                 _col("far_month", "6M Month", "text", "Delivery month six months after the front (five or seven where six is not listed)."),
                 _col("far", "6M", tip="Price of the 6M month.", unit="row"), _col("unit", "Unit", "text", "Unit of the prices and the spread."),
                 _col("basis", "Quote", "text", "Bid/ask mid (current, delayed) or previous close (last settlement). Mixed: legs that differ are not compared."),
                 _col("as_of", "Last Trade", "date", "New York day the front contract last traded."),
                 _col("note", "Note", "text", "Why a figure is blank.", hide=True, showIfAny=True)]),
    ]


def _curve_rv():
    """Butterflies, roll-down and carry of five government curves: composite/rates/curve_analytics.py."""
    from composite.rates import curve_analytics as ca      # imported late: the module imports composite
    names = ["US Treasury", "Bundesbank", "Bank of England", "Bank of Canada", "Japan MoF"]
    bp = {"decimalPlaces": 1, "signed": True, "unit": "bp"}
    z = {"decimalPlaces": 2, "signed": True, "unit": "ratio"}
    pct = {"decimalPlaces": 2, "suffix": "%"}
    who = [_col("country", "Country", "text", "Issuer of the bonds.", pinned="left")]
    basis = _col("basis", "Basis", "text", "The kind of yield the publisher gives. Every figure of a row stays inside that one curve.")
    day = _col("date", "Session", "date", "Session of the yields used.")
    key = _col("key", "Key", "text", "The terminal's own name of the row.", hide=True)
    return [
        _w("x_curve_butterflies", "Yield curve butterflies and z-scores", "2s5s10s and 2s10s30s of the U.S., German, UK, Canadian and Japanese government curves: twice the middle "
           "yield minus the two wings, basis points, with the change over a week and a month and z-scores against one and three years of daily figures. "
           "Each country stays on one published curve. Positive: the middle of the curve is cheap to its wings.",
           "table", "/x/curve_butterflies", [], "Rates", names, w=18, h=14, refetch=3600000, dynamicSource=True, cols=[
               *who, _col("structure", "Structure", "text", "Short, middle and long maturity."),
               _col("fly_bp", "Butterfly (bp)", tip="2 x middle yield - short yield - long yield.", **bp),
               _col("z_1y", "Z 1Y", tip="Standard deviations from the average of one year of daily figures.", **z),
               _col("z_3y", "Z 3Y", tip="Standard deviations from the average of three years of daily figures.", **z),
               _col("chg_1w_bp", "1W (bp)", tip="Change over a calendar week.", **bp),
               _col("chg_1m_bp", "1M (bp)", tip="Change over a calendar month.", **bp),
               _col("short_pct", "Short", tip="Yield of the first maturity.", hide=True, **pct), _col("belly_pct", "Middle", tip="Yield of the middle maturity.", hide=True, **pct),
               _col("long_pct", "Long", tip="Yield of the last maturity.", hide=True, **pct), basis, day, key]),
        _w("x_curve_carry", "Curve carry and roll-down", "What a bond held for 3 or 12 months earns if the curve does not move, at 2, 5, 10 and 30 years, as basis points of yield: "
           "roll-down along its own curve, and carry over the curve's 1-year yield. Their sum is about how far the whole curve may move up before the position loses. "
           "Estimates from official curves; funding at a repo rate would differ.",
           "table", "/x/curve_carry", [], "Rates", names, w=22, h=14, refetch=3600000, dynamicSource=True, cols=[
               *who, _col("maturity", "Maturity", "text", "Years to maturity."), _col("yield_pct", "Yield", tip="Latest yield at the maturity.", **pct),
               _col("roll_12m_bp", "Roll 12M (bp)", tip="Yield at the maturity minus the yield one year shorter, on the same curve.", **bp),
               _col("carry_12m_bp", "Carry 12M (bp)", tip="Yield over the curve's 1-year yield, spread over the duration left after 12 months.", **bp),
               _col("total_12m_bp", "Total 12M (bp)", tip="Roll-down plus carry: about how far the whole curve may move up in 12 months before the position loses against its funding.", **bp),
               _col("roll_z_1y", "Roll Z 1Y", tip="12-month roll-down, standard deviations from its average of one year.", **z),
               _col("roll_z_3y", "Roll Z 3Y", tip="12-month roll-down, standard deviations from its average of three years.", **z),
               _col("roll_3m_bp", "Roll 3M (bp)", tip="The same over 3 months, a straight line between published maturities.", **bp),
               _col("carry_3m_bp", "Carry 3M (bp)", tip="The same over 3 months, funded at the 1-year yield.", **bp),
               _col("total_3m_bp", "Total 3M (bp)", tip="Roll-down plus carry over 3 months.", **bp), basis, day, key]),
        _w("x_curve_rv_history", "Butterfly and roll-down history", "One butterfly, or the 12-month roll-down at one maturity, day by day in basis points, with its rolling one-year average, "
           "a band of two standard deviations and, below, the z-score. All inside one official curve.",
           "chart", "/x/curve_rv_history", [_p("country", "Country", "united_states", "Government curve.", options=ca.COUNTRY_OPTIONS),
                                            _p("measure", "Figure", "fly_2s5s10s", "Butterfly or roll-down.", options=ca.MEASURE_OPTIONS)],
           "Rates", names, w=40, h=18, raw=True, refetch=3600000, dynamicSource=True,
           strip=[{"param": "country", "kind": "param"}, {"param": "measure", "kind": "param"}, RANGE_STRIP]),
    ]


def _tips_ops():
    """Fitted TIPS curves and the NY Fed's repo operations: composite/rates/tips_ops.py."""
    from composite.rates import tips_ops as to      # imported late: the module imports composite
    return [
        _w("x_tips_curve", "TIPS Breakevens & Real Yields", "Federal Reserve staff curves fitted to TIPS, daily since 1999, percent: par breakevens or "
           "par real yields at 5, 10 and 20 years with the five-year rate five years forward, or the whole 2- to 20-year curve now, a month and a year ago. "
           "A breakeven includes risk and liquidity premiums, so it is not an inflation forecast. Staff research, about a week behind.",
           "chart", "/x/tips_curve", [_p("view", "Show", "breakeven", "Breakevens, real yields, or the curves by maturity.", typ="tabs", options=to.TIPS_VIEW_OPTIONS)],
           "Rates", ["Federal Reserve"], w=40, h=18, raw=True, refetch=3600000, strip=[RANGE_STRIP, VIEW_STRIP]),
        _w("x_fed_operations", "Fed repo and reverse repo operations", "USD bn the New York Fed's Desk accepted each day in overnight repo (the standing repo facility, by "
           "collateral) and overnight reverse repo, with the operation rate. Apart, by week: primary credit and central bank swap lines, H.4.1 balances on "
           "Wednesdays. Daily operations are flows, H.4.1 figures are amounts outstanding.",
           "chart", "/x/fed_operations", [_p("view", "Show", "repo", "Repo by collateral, reverse repo, or weekly H.4.1 balances.", typ="tabs", options=to.OPS_VIEW_OPTIONS)],
           "Rates", ["NY Fed", "FRED"], w=40, h=16, raw=True, refetch=900000, dynamicSource=True, strip=[RANGE_STRIP, VIEW_STRIP]),
    ]


def _fx_carry():
    """Annualized FX forward carry: composite/markets/fx_carry.py."""
    from composite.markets import fx_carry as fc      # imported late: the module imports composite
    pct = {"decimalPlaces": 2, "suffix": "%"}
    return [
        _w("x_fx_carry", "FX Forward Carry vs. USD (Ann.)", "What holding each currency through a 1- or 3-month forward earns or costs a year against the "
           "U.S. dollar if spot does not move, from forwards reported to the U.S. swap data repository over five weekdays, each set against spot at its own minute. "
           "Beside it, the carry that overnight index swaps of the same term imply. Medians of reported trades, not dealer quotes.",
           "table", "/x/fx_carry", [_p("tenor", "Term", "3M", "Forward term.", typ="tabs", options=fc.TENOR_OPTIONS)],
           "Currencies", ["CFTC", "Yahoo Finance"], w=40, h=14, refetch=3600000, strip=[{"param": "tenor", "kind": "param"}],
           titleParam="tenor", titlePrefix="FX Forward Carry vs. USD: ", cols=[
               _col("name", "Currency", "text", "Currency held against the U.S. dollar.", pinned="left"),
               _col("currency", "Code", "text", "Currency code.", hide=True),
               _col("pair", "Pair", "text", "The market's quote: EUR/USD is dollars per euro, USD/JPY yen per dollar."),
               _col("carry", "Carry /yr", tip="Long the currency through the forward, spot unchanged, percent a year. Positive earns, negative costs.", renderFn="greenRed", signed=True, **pct),
               _col("low", "Low", tip="Lower bound of the middle half of the trades.", signed=True, **pct),
               _col("high", "High", tip="Upper bound of the middle half of the trades.", signed=True, **pct),
               _col("ois_carry", "OIS-Implied", tip="The carry two overnight index swaps of the same term imply (covered interest parity). Blank without a swap of the term.", signed=True, **pct),
               _col("gap_bp", "Gap (bp)", tip="Carry minus OIS-implied carry.", decimalPlaces=0, signed=True, unit="bp"),
               _col("spot", "Spot", tip="Spot at the minute of the median trade, in the pair's own quote.", decimalPlaces=5, unit="row"),
               _col("forward", "Forward", tip="The median trade's forward rate, in the pair's own quote.", decimalPlaces=5, unit="row"),
               _col("days", "Days", tip="From the pair's spot date to the forward's date.", formatterFn="int", unit="days"),
               _col("basis", "Day Count", "text", "Year used to annualize."),
               _col("trades", "Trades", tip="Distinct trades of the term over five weekdays. Fewer than 3: figures left blank.", formatterFn="int", unit="count"),
               _col("trade_date", "Last Trade", "date", "Day of the newest trade used."),
           ]),
    ]


def _crypto_perps():
    """Funding, basis and open interest of crypto perpetuals: terminal/crypto_perps.py."""
    import crypto_perps as cp                         # imported late: the module imports composite
    return [
        _w("x_crypto_perps", "Crypto Perpetuals: Funding & OI", "Bitcoin, ether and solana perpetual futures on OKX, Bybit and Deribit: the funding "
           "rate a year, each contract's mark price against its index, and open interest in dollars counted the same way on every venue, with the total of each coin.",
           "table", "/x/crypto_perps", [_p("currency", "Coin", "ALL", "One coin, or all three.", typ="tabs", options=cp.OPTIONS)],
           "Crypto", ["OKX", "Bybit", "Deribit"], w=40, h=18, refetch=120000, strip=[{"param": "currency", "kind": "param"}], cols=[
               _col("coin", "Coin", "text", "The coin the contracts follow.", pinned="left"),
               _col("venue", "Venue", "text", "The exchange; All is the coin's total."),
               _col("contract", "Contract", "text", "The venue's own name; on a total, how many contracts it adds up."),
               _col("funding_ann", "Funding /yr", tip="Funding rate x 24 / hours covered x 365, not compounded. Positive: longs pay shorts. A total averages by open interest.",
                    decimalPlaces=2, suffix="%", renderFn="greenRed", signed=True),
               _col("basis_bp", "Basis", tip="Mark price against the venue's own index. A total averages by open interest.", decimalPlaces=1, suffix=" bp", renderFn="greenRed", signed=True),
               _col("oi_bn", "Open Interest ($bn)", tip="One side of each contract, in billions of dollars, USDT and USDC at one dollar.", decimalPlaces=3, unit="USD bn"),
               _col("share_pct", "Share", tip="Of the coin's open interest on the venues that answered.", decimalPlaces=1, suffix="%"),
               _col("funding_pct", "Funding /period", tip="The rate over the hours it covers: expected for the period under way (OKX, Bybit), or what the last 8 hours came to (Deribit).",
                    decimalPlaces=4, suffix="%", signed=True),
               _col("hours", "Hours", tip="Hours the funding rate covers.", formatterFn="int", unit="count"),
               _col("mark", "Mark", tip="The contract's mark price, in dollars, USDT or USDC.", decimalPlaces=2, unit="USD"),
               _col("margin", "Margin", "text", "What the contract is margined and settled in."),
           ]),
    ]


def _crypto_onchain():
    """Stablecoin supply and bitcoin and ether network data: terminal/crypto_onchain.py."""
    import crypto_onchain as co                       # imported late: the module imports composite
    choices = lambda d: [{"label": v, "value": k} for k, v in d.items()]  # noqa: E731
    row = "in the row's unit."
    return [
        _w("x_stablecoin_supply", "Stablecoin Supply & Net Issuance", "Tokens of the two largest dollar stablecoins outstanding, together and apart, and how many were "
           "issued net of those burned over 30 or 90 days, the issuers' own stock included.",
           "chart", "/x/stablecoin_supply", [_p("view", "Show", "supply", "Supply, or its change over 30 or 90 days.", typ="tabs", options=choices(co.VIEWS))],
           "Crypto", ["CoinMetrics"], w=20, h=18, raw=True, refetch=3600000, strip=[RANGE_STRIP, VIEW_STRIP]),
        _w("x_onchain_history", "On-Chain History (BTC / ETH)", "Daily network data of bitcoin or ether: market value against the price coins last moved at (MVRV), dollars moving "
           "to and from exchanges, active addresses, hash rate (bitcoin) and the value of new coins.",
           "chart", "/x/onchain_history", [_p("currency", "Coin", "BTC", "Bitcoin or ether.", options=[{"label": k, "value": k} for k in co.COINS]),
                                           _p("metric", "Measure", "mvrv", "What to draw. Ether has no hash rate.", typ="tabs", options=choices(co.CHARTS))],
           "Crypto", ["CoinMetrics"], w=20, h=18, raw=True, refetch=3600000, strip=[RANGE_STRIP, {"param": "metric", "kind": "param"}]),
        _w("x_onchain_metrics", "On-Chain Metrics (BTC / ETH)", "The latest day of each network measure beside its averages over a week, a month and a year, and where it "
           "stands in its own last 365 days.",
           "table", "/x/onchain_metrics", [], "Crypto", ["CoinMetrics"], w=40, h=16, refetch=3600000, cols=[
               _col("coin", "Coin", "text", "Bitcoin or ether.", pinned="left"),
               _col("measure", "Measure", "text", "What is measured, by UTC day."),
               _col("unit", "Unit", "text", "Unit of the row."),
               _col("latest", "Latest", tip="The latest complete day, " + row, unit="row"),
               _col("avg_7d", "7D Avg", tip="Mean of the 7 days to the latest, " + row, unit="row"),
               _col("avg_30d", "30D Avg", tip="Mean of the 30 days to the latest, " + row, unit="row"),
               _col("avg_1y", "1Y Avg", tip="Mean of the 365 days to the latest, " + row, unit="row"),
               _col("rank_1y", "1Y Rank", tip="Percent of the last 365 days at or below the latest: 100% is the highest of the year.", decimalPlaces=0, suffix="%"),
               _col("date", "Day", "date", "UTC day of the latest figure."),
           ]),
    ]


def _cot():
    """CFTC positioning by type of trader: composite/rates/cot_engine.py."""
    from composite.rates import cot_engine as ce      # imported late: the module imports composite
    basis = _p("basis", "Basis", "futures", "Futures only, or futures and options combined (delta-weighted). Two separate CFTC reports.",
               typ="tabs", options=ce.BASIS_OPTIONS)
    strip = [{"param": "group", "kind": "param"}, {"param": "basis", "kind": "param"}]
    dates = "Positions are those of the CFTC report date: weekly until 8 December 2026, twice a week since."

    def columns_of(report, short):
        out = [_col("contract", "Contract", "text", "Futures contract, matched by CFTC contract market code.", pinned="left"),
               _col("group", "Class", "text", "Market group.", hide=True), _col("code", "CFTC Code", "text", "CFTC contract market code.", hide=True),
               _col("oi", "Open Interest", tip="Contracts open on the report date.", formatterFn="int", unit="count")]
        for t in ce.REPORTS[report].traders:
            s, who = short[t.key], t.label
            out += [_col(f"{t.key}_net", f"{s} Net", tip=f"{who}: long minus short contracts (spread positions in neither side).", formatterFn="int", unit="count", renderFn="greenRed"),
                    _col(f"{t.key}_pct_oi", f"{s} % OI", tip=f"{who}: net contracts / open interest.", decimalPlaces=1, suffix="%", signed=True),
                    _col(f"{t.key}_chg_1w", f"{s} 1W Chg", tip=f"{who}: net contracts minus those of the report a week earlier.", formatterFn="int", unit="count", renderFn="greenRed"),
                    _col(f"{t.key}_chg_1w_pp", f"{s} 1W Chg % OI", tip=f"{who}: change in net % of open interest over the week.", decimalPlaces=1, suffix=" pp", renderFn="greenRed", hide=True),
                    _col(f"{t.key}_pctl_3y", f"{s} 3Y Pctl", tip=f"{who}: share of the last 3 years' weekly net % OI readings at or below the latest (100 = most net long).", decimalPlaces=0, unit="score"),
                    _col(f"{t.key}_pctl_5y", f"{s} 5Y Pctl", tip=f"{who}: the same over 5 years. Blank when the contract is younger.", decimalPlaces=0, unit="score", hide=True)]
        return out + [_col("report_date", "Report Date", "date", "Date of the positions.", hide=True),
                      _col("week_ago", "1W Base", "date", "Report the 1-week changes are measured from.", hide=True, explains=[f"{t.key}_chg_1w" for t in ce.REPORTS[report].traders])]

    return [
        _w("x_tff_positions", "Financial Futures Positioning (CFTC TFF)", "Leveraged funds, asset managers and dealers in Treasury, "
           "SOFR, equity index, currency and CME crypto futures: net contracts, net as a percent of open interest, change over a week and percentile of net % OI over "
           "3 and 5 years. CFTC Traders in Financial Futures. " + dates,
           "table", "/x/tff_positions", [_p("group", "Markets", "all", "Which futures to list.", typ="tabs", options=ce.group_options("tff")), basis],
           "Positioning", ["CFTC"], w=40, h=16, refetch=3600000, strip=strip,
           titleParam="group", titlePrefix="CFTC Positioning (TFF): ", cols=columns_of("tff", {"lev": "Lev", "am": "AM", "dealer": "Dealer"})),
        _w("x_disagg_positions", "Commodity Futures Positioning (CFTC)", "Managed money, producers and merchants, and swap "
           "dealers in energy, metal and farm futures: net contracts, net as a percent of open interest, change over a week and percentile of net "
           "% OI over 3 and 5 years. CFTC Disaggregated Commitments of Traders. " + dates,
           "table", "/x/disagg_positions", [_p("group", "Markets", "all", "Which commodities to list.", typ="tabs", options=ce.group_options("disagg")), basis],
           "Positioning", ["CFTC"], w=40, h=18, refetch=3600000, strip=strip,
           titleParam="group", titlePrefix="CFTC Commodity Positioning: ",
           cols=columns_of("disagg", {"mm": "MM", "prod": "Prod", "swap": "Swap"})),
        _w("x_cot_history", "CFTC Positioning History (% OI)", "Net position of each type of trader in one futures contract as a "
           "percent of its open interest, report by report, with the 3-year percentile of the latest. " + dates,
           "chart", "/x/cot_history", [_p("code", "Contract", "13874A", "Futures contract (CFTC contract market code).", options=ce.CODE_OPTIONS), basis],
           "Positioning", ["CFTC"], w=20, h=18, raw=True, refetch=3600000, titleParam="code",
           titlePrefix="CFTC Positioning (% OI): ", strip=[RANGE_STRIP, {"param": "basis", "kind": "param"}]),
    ]


def _bis():
    """BIS statistics: composite/macro/bis_macro.py."""
    from composite.macro import bis_macro as bis      # imported late: the module imports composite
    return [
        _w("x_bis_global_liquidity", "Offshore Credit & Global Liquidity (BIS)", "Bank loans and debt securities in U.S. dollars, euros and yen "
           "owed by non-bank borrowers outside each currency's home area: growth against a year earlier, or the amount of one currency split into loans and "
           "securities, in trillions of that currency. Quarterly, published several months after the quarter ends.",
           "chart", "/x/bis_global_liquidity", [_p("view", "Show", "growth", "Growth of the three currencies, or the amount of one.", typ="tabs",
                                                   options=[{"label": v, "value": k} for k, v in bis.GLI_VIEWS.items()])],
           "Economy", ["BIS"], w=20, h=16, raw=True, refetch=3600000, strip=[RANGE_STRIP, VIEW_STRIP]),
        _w("x_bis_eer", "Effective Exchange Rates (BIS)", "Trade-weighted value of a currency against the BIS broad basket of 64 economies, monthly average, "
           "2020 = 100 (up = stronger): real (adjusted for relative consumer prices) or nominal. Up to eight countries.",
           "chart", "/x/bis_eer", [_p("country", "Countries", bis.EER_DEFAULT, "One or more of 64 economies.", options=bis.COUNTRY_OPTIONS, multiSelect=True),
                                   _p("view", "Basis", "real", "Adjusted for relative consumer prices, or not.", typ="tabs",
                                      options=[{"label": v[1], "value": k} for k, v in bis.EER_VIEWS.items()])],
           "Economy", ["BIS"], w=20, h=16, raw=True, refetch=3600000, strip=[RANGE_STRIP, VIEW_STRIP]),
        _w("x_bis_credit_cycle", "Credit and property cycles (BIS)", "Three BIS measures of a country's financial cycle: the credit-to-GDP gap (private credit against "
           "its Basel III long-run trend, percentage points), the private debt service ratio (percent of income) and real house prices (2010 = 100). "
           "Quarterly, published several months after the quarter ends. Up to eight countries.",
           "chart", "/x/bis_credit_cycle", [_p("country", "Countries", bis.CYCLE_DEFAULT, "One or more countries; BIS covers {gap} for the gap, {dsr} for debt service and "
                                               "{property} for house prices.".format(**{k: len(v) for k, v in bis.COVERED.items()}), options=bis.COUNTRY_OPTIONS, multiSelect=True),
                                            _p("view", "Show", "gap", "Credit-to-GDP gap, debt service ratio or real house prices.", typ="tabs",
                                               options=[{"label": v, "value": k} for k, v in bis.CYCLE_VIEWS.items()])],
           "Economy", ["BIS"], w=20, h=16, raw=True, refetch=3600000, dynamicSource=True, titleParam="view", strip=[RANGE_STRIP, VIEW_STRIP]),
    ]


def _agri_desk():
    """World crop balances (USDA) and food prices (FAO): composite/macro/agri_desk.py."""
    from composite.macro import agri_desk as agri     # imported late: the module imports composite
    crop = _p("crop", "Crop", "corn", "Corn, soybeans or wheat.", typ="tabs", options=[{"label": c.label, "value": k} for k, c in agri.CROPS.items()])
    crop_strip = [{"param": "crop", "kind": "param"}]
    tonnes, pct, points = {"decimalPlaces": 1, "unit": "mn tonnes"}, {"decimalPlaces": 1, "suffix": "%"}, {"decimalPlaces": 1, "suffix": " pp", "signed": True}
    return [
        _w("x_crop_stocks_use", "Crop Stocks-to-Use (USDA)", "Ending stocks in percent of a year's use by marketing year, for corn, soybeans or wheat: the main "
           "exporters, the world and the world without China (USDA). The lower, the less there is to cover a bad harvest. A country's use counts its exports; the world's does not.",
           "chart", "/x/crop_stocks_use", [crop], "Agriculture", ["USDA"], w=20, h=22, raw=True, refetch=3600000, strip=[RANGE_STRIP, *crop_strip]),
        _w("x_food_price_index", "World food prices (FAO)", "The FAO Food Price Index and its five groups (cereals, vegetable oils, meat, dairy, sugar), monthly from 1990, 2014-2016 = 100, "
           "or their change over a year. Export prices in U.S. dollars, not adjusted for inflation and not shop prices.",
           "chart", "/x/food_price_index", [_p("view", "Show", "level", "The index or its change over a year.", typ="tabs", options=[{"label": v, "value": k} for k, v in agri.FAO_VIEWS.items()])],
           "Agriculture", ["FAO"], w=40, h=17, raw=True, refetch=3600000, strip=[RANGE_STRIP, VIEW_STRIP]),
        _w("x_crop_balances", "World crop balances (USDA)", "Production, use, exports and ending stocks of the main exporters, China, the world and the world without China for the newest marketing "
           "year, with stocks in percent of use against last year and the five years before. Million tonnes.",
           "table", "/x/crop_balances", [crop], "Agriculture", ["USDA"], w=40, h=16, refetch=3600000, strip=crop_strip, cols=[
               _col("region", "Region", "text", pinned="left"), _col("marketing_year", "Year", "text", "Marketing year."),
               _col("production", "Production", tip="Million tonnes.", **tonnes), _col("consumption", "Consumption", tip="Domestic consumption, million tonnes.", **tonnes),
               _col("exports", "Exports", tip="Million tonnes. Part of a country's use, not of the world's.", **tonnes), _col("stocks", "Ending stocks", tip="Million tonnes at the end of the marketing year.", **tonnes),
               _col("stocks_to_use", "Stocks to use", tip="Ending stocks in percent of the year's use.", **pct), _col("last_year", "Last year", tip="The same ratio a marketing year before.", **pct),
               _col("chg", "Change", tip="Against last year, percentage points.", **points), _col("avg_5y", "5Y avg", tip="Average ratio of the five marketing years before.", **pct),
               _col("vs_avg", "vs 5Y avg", tip="Against that average, percentage points.", **points), _col("stocks_share", "Share of world stocks", tip="Percent of the world's ending stocks.", **pct)]),
    ]


def _oil_scorecard():
    """The EIA's weekly oil report as one table: composite/macro/energy_desk.py."""
    move = {"decimalPlaces": 2, "signed": True, "unit": "row"}
    level = {"decimalPlaces": 1, "unit": "row"}
    return [
        _w("x_oil_scorecard", "Weekly oil scorecard (EIA)", "The EIA's weekly petroleum report on one page: commercial crude, Cushing, gasoline and distillate stocks and refinery utilization, "
           "with the week's change beside the usual change for that week, and the level against the same week of the five years before. Stocks in million barrels. "
           "Released on Wednesdays for the week to the Friday before. No analyst consensus is shown.",
           "table", "/x/oil_scorecard", [], "Energy", ["U.S. EIA"], w=40, h=10, refetch=1800000, cols=[
               _col("name", "Series", "text", pinned="left"), _col("level", "Latest", tip="End of the latest week.", **level), _col("unit", "Unit", "text", "Unit of the row; changes in utilization are percentage points."),
               _col("chg", "1W change", tip="Latest week minus the week before.", **move),
               _col("chg_avg", "Usual change", tip="Average change of the same week in the five years before.", **move),
               _col("vs_avg_pct", "vs 5Y avg %", tip="Stocks against the average of the same week in the five years before.", decimalPlaces=1, signed=True, suffix="%"),
               _col("vs_avg", "vs 5Y avg", tip="The same as a difference, in the row's unit.", **move), _col("vs_1y", "vs year ago", tip="Latest week minus the same week a year before.", **move),
               _col("range_5y", "5Y range", "text", "Below, within or above the lowest and highest of the same week in the five years before."),
               _col("low_5y", "5Y low", tip="Lowest of the same week in the five years before.", **level), _col("high_5y", "5Y high", tip="Highest of the same week in the five years before.", **level),
               _col("avg_5y", "5Y avg", tip="Average of the same week in the five years before.", hide=True, **level), _col("week_ending", "Week to", "date", "Last day of the week shown.")]),
    ]


def _customs():
    """Customs duties in the Monthly Treasury Statement: composite/macro/customs.py."""
    from composite.macro import customs     # imported late: the module imports composite
    return [
        _w("x_customs_duties", "U.S. Customs Duties (Treasury)", "U.S. customs duties as cash, from the Monthly Treasury Statement: gross receipts, refunds and net "
           "receipts by month, or each fiscal year's net receipts to date against the years before, USD bn. Published around the eighth business day of the next month, history from "
           "March 2015. Cash, not the tariff rate in law nor the effective rate (duties over the value of imports).",
           "chart", "/x/customs_duties", [_p("view", "Show", "monthly", "Each month, or the fiscal year to date.", typ="tabs",
                                             options=[{"label": v, "value": k} for k, v in customs.VIEWS.items()])],
           "Economy", ["U.S. Treasury Fiscal Data"], w=20, h=16, raw=True, refetch=3600000, strip=[RANGE_STRIP, VIEW_STRIP]),
    ]


def _imf():
    """IMF World Economic Outlook: composite/macro/imf_fiscal.py."""
    from composite.macro import imf_fiscal as imf     # imported late: the module imports composite
    return [
        _w("x_imf_fiscal", "Government debt and budget balance (IMF)", "General government gross debt, or net lending and borrowing (the budget balance), in percent of GDP: "
           "history as a solid line, then IMF World Economic Outlook estimates and projections as a dashed line. Published in April and October. Up to eight countries.",
           "chart", "/x/imf_fiscal", [_p("country", "Countries", imf.DEFAULT, f"One or more of {len(imf.ECONOMIES) - 1} economies, or the euro area.",
                                         options=imf.COUNTRY_OPTIONS, multiSelect=True),
                                      _p("view", "Show", "debt", "Gross debt or the budget balance.", typ="tabs",
                                         options=[{"label": v, "value": k} for k, v in imf.VIEWS.items()])],
           "Economy", ["IMF"], w=20, h=16, raw=True, refetch=3600000, titleParam="view", strip=[RANGE_STRIP, VIEW_STRIP]),
    ]


def _segments():
    """Company > Financials: revenue and profit by segment, place and product (composite/equity/segments.py)."""
    from composite.equity import segments as sg     # imported late: the module imports composite
    year = datetime.date.today().year
    by = _p("by", "Breakdown", "segment", "By business segment, by place, or by product and service.", typ="tabs",
            options=[{"label": v, "value": k} for k, v in sg.BY.items()])
    strip = [{"param": "by", "kind": "param"}]
    return [
        _w("x_segments", "Segments (SEC)", "Revenue by business segment, place or product over five fiscal years, with "
           "each part's share and, for segments, the company's own profit measure and margin. Read from the tagged figures of 10-K, 20-F and 40-F "
           "reports and tied to the revenue of the income statement: what the rows leave is shown as Other. After a reorganisation the older years "
           "stand in rows of their own. U.S. SEC filers only.",
           "table", "/x/segments", [_p("symbol", "Symbol", "AAPL", "Ticker of a U.S. SEC filer."), by],
           "Financials", ["SEC EDGAR"], w=40, h=20, refetch=3600000, strip=strip, waits=FILINGS_READ,
           cols=[_col("segment", "Segment", "text", "The company's own name for it. \"As reported to FY2022\": known only from an older report, on another basis.", pinned="left"),
                 # one column for each year a report can give (oldest to newest, matching the chart beside it)
                 *(_col(f"FY{y}", f"FY{y}", tip="Fiscal year, as the company numbers it. Amounts in millions of the reporting currency.", unit="row")
                   for y in range(year - 7, year + 2)),
                 _col("yoy", "YoY", tip="Latest fiscal year against the one before; share and margin in percentage points.", renderFn="greenRed", unit="row"),
                 _col("measure", "Measure", "text", hide=True), _col("unit", "Unit", "text", hide=True)]),
        _w("x_segment_chart", "Segment history (SEC)", "The segments, places or products of the table above as bars by fiscal year: revenue, share of revenue, "
           "segment profit, or segment margin. U.S. SEC filers only.",
           "chart", "/x/segment_chart", [_p("symbol", "Symbol", "AAPL", "Ticker of a U.S. SEC filer."), by,
                                         _p("measure", "Measure", "revenue", "Profit and margin are reported by segment only.",
                                            options=[{"label": v, "value": k} for k, v in sg.MEASURES.items()])],
           "Financials", ["SEC EDGAR"], w=40, h=18, raw=True, refetch=3600000, strip=[*strip, {"param": "measure", "kind": "param"}],
           cols=[_col("date", "Fiscal year end", "dateString", pinned="left"), _col("fiscal_year", "Fiscal year", "text"), _col("segment", "Segment", "text"),
                 _col("value", "Value", tip="Millions of the reporting currency, or a fraction (0.05 = 5%): see Unit.", unit="row"), _col("unit", "Unit", "text")]),
    ]


def _form_13f():
    """Form 13F: a manager's positions against the quarter before, and all managers' holdings of a stock (composite/equity/holdings_13f.py)."""
    from composite.equity import holdings_13f as hf     # imported late: the module imports composite
    pct = dict(formatterFn="normalizedPercent")
    mn = dict(decimalPlaces=1, prefix="$", suffix=" mn", unit="USD mn")
    return [
        _w("x_filer_13f", "13F Manager Holdings", "What a large manager held at the latest quarter end against the quarter before: new, added, "
           "trimmed and exited positions, with the change in shares and in weight. Read from the Form 13F reports on SEC EDGAR, amendments applied, share "
           "counts restated for stock splits. Reports arrive up to 45 days after the quarter end and show long U.S. positions only: no short sales, "
           "cash or foreign listings.",
           "table", "/x/filer_13f",
           [_p("filer", "Manager", "0001067983", "Managers with a concentrated or closely followed portfolio.", options=[{"label": n, "value": c} for c, n in hf.FILERS.items()]),
            _p("change", "Show", "all", "All positions, or those that changed in the quarter.", options=[{"label": n, "value": k} for k, n in hf.CHANGES.items()]),
            _p("cik", "Other manager (CIK)", "", "The SEC number of any other manager that files Form 13F; it replaces the choice above.")],
           "Lookup & Reference", ["SEC EDGAR"], w=40, h=22, refetch=3600000, strip=[{"param": "change", "kind": "param"}],
           cols=[_col("issuer", "Issuer", "text", "Name of the company as the manager wrote it.", pinned="left"),
                 _col("ticker", "Ticker", "text", "From the SEC's list of CUSIP numbers and tickers; blank when it has none.", **CLICK_TICKER),
                 _col("status", "Change", "text", "Against the quarter before, after splits: New, Added, Trimmed, Unchanged or Exited."),
                 _col("type", "Type", "text", "Stock, Note (convertible), or a Put or Call: options are rows of their own and show the underlying shares."),
                 _col("shares", "Shares", tip="At the quarter end. Notes: principal amount in USD.", formatterFn="int", unit="count"),
                 _col("shares_prev", "Previous", tip="Shares a quarter earlier, restated for a split since.", formatterFn="int", unit="count"),
                 _col("shares_chg", "Shares chg", tip="Change in shares, percent. Blank for new positions.", renderFn="greenRed", **pct),
                 _col("value_mn", "Value", tip="As reported at the quarter end, USD millions.", **mn),
                 _col("weight", "Weight", tip="Value / all stock and notes reported. Blank for options.", **pct),
                 _col("weight_chg", "Weight chg", tip="Change in weight, percentage points. It moves with prices too.", decimalPlaces=2, suffix=" pp", renderFn="greenRed"),
                 _col("price", "Price", tip="Value / shares at the quarter end, USD: not the price paid.", decimalPlaces=2, prefix="$", unit="USD"),
                 _col("value_prev_mn", "Previous value", tip="Value a quarter earlier, USD millions.", hide=True, **mn),
                 _col("class", "Class", "text", "Class of the security as written.", hide=True), _col("cusip", "CUSIP", "text", hide=True)]),
        _w("x_top_holders", "Top Institutional Holders (13F)", "The managers that hold most of the stock at the latest quarter end, against the quarter before: who "
           "added, trimmed, came in or left. Click a manager to see its other holdings. Two managers can report the same shares, so do not add the rows up. Reports arrive up to 45 "
           "days after the quarter end. U.S. listings only.",
           "table", "/x/top_holders", [_p("symbol", "Symbol", "AAPL", "Ticker of a U.S. listing."),
                                       _p("show", "Show", "largest", "Which managers.", options=[{"label": n, "value": k} for k, n in
                                                                                               (("largest", "Largest"), ("bought", "Bought most"), ("sold", "Sold most"), ("new", "New"), ("out", "Sold out"))])],
           "Fundamentals", ["SEC EDGAR"], w=24, h=20, refetch=3600000, strip=[{"param": "show", "kind": "param"}],
           cols=[_col("holder", "Manager", "text", "As it signs its Form 13F. Click for everything it holds.", pinned="left", **CLICK_MANAGER),
                 _col("pct_out", "% of shares", tip="Shares held / shares outstanding nearest the quarter end (cover of the 10-Q or 10-K; without one, today's count). Managers can overlap: the rows do not add up.", decimalPlaces=2, **pct),
                 _col("change_pct", "Change %", tip="Blank for a new or closed position.", renderFn="greenRed", decimalPlaces=1, **pct),
                 _col("status", "Move", "text", "Added, Trimmed, Unchanged, New or Sold out in the quarter. New filer, No report: no list of its own on one side, so nothing is read from it.",
                      renderFn="textClass", renderFnParams={"classes": {"New": "pos", "Added": "pos", "Trimmed": "neg", "Sold out": "neg", "New filer": "imp-low", "No report": "imp-low", "Unchanged": "imp-low"}}),
                 _col("shares", "Shares", tip="At the quarter end, restated for later splits.", formatterFn="int", unit="count"),
                 _col("change", "Change", tip="Shares against the quarter before. Blank when the manager has no report on one side.", formatterFn="int", unit="count", renderFn="greenRed"),
                 _col("value_usd", "Value", tip="Shares x the managers' median price at the quarter end, USD.", prefix="$", unit="USD"),
                 _col("shares_prev", "Quarter before", tip="Shares a quarter earlier, restated for splits.", formatterFn="int", unit="count", hide=True),
                 _col("cik", "CIK", "text", "The manager's number at the SEC.", hide=True)]),
        _w("x_holder_moves", "Largest 13F Position Changes", "The eight largest increases and the eight largest decreases among the managers' reported shares over the latest quarter. "
           "Managers without a report on one side are left out: no purchase or sale is read from that. U.S. listings only.",
           "chart", "/x/holder_moves", [_p("symbol", "Symbol", "AAPL", "Ticker of a U.S. listing.")], "Fundamentals", ["SEC EDGAR"], w=16, h=20, raw=True, refetch=3600000,
           cols=[_col("holder", "Manager", "text", pinned="left", **CLICK_MANAGER), _col("status", "Move", "text"),
                 _col("change", "Change", tip="Shares against the quarter before.", formatterFn="int", unit="count", renderFn="greenRed"),
                 _col("change_pct", "Change %", tip="Blank for a new or closed position.", renderFn="greenRed", decimalPlaces=1, **pct),
                 _col("shares", "Shares now", tip="At the quarter end.", formatterFn="int", unit="count"), _col("cik", "CIK", "text", hide=True)]),
        _w("x_holders_13f", "Institutional Ownership History (13F)", "How many managers hold the stock and how many shares they report together, over "
           "the last eight quarter ends, with the shares under their call and put positions. Counted from the SEC's data sets of all Form 13F reports. "
           "Several managers can report the same shares, so the total can pass the float. The first view reads one large SEC file per quarter and can "
           "need a few refreshes to complete. U.S. listings only.",
           "chart", "/x/holders_13f", [_p("symbol", "Symbol", "AAPL", "Ticker of a U.S. listing.")], "Fundamentals", ["SEC EDGAR"], w=40, h=18, raw=True, refetch=3600000,
           cols=[_col("date", "Quarter end", "dateString", pinned="left"),
                 _col("holders", "Managers", tip="Managers with a long stock position.", formatterFn="int", unit="count"),
                 _col("holders_chg", "Managers chg", tip="Against the quarter before.", formatterFn="int", unit="count", renderFn="greenRed"),
                 _col("shares_mn", "Shares (mn)", tip="Shares reported, restated for later splits.", decimalPlaces=1, unit="shares mn"),
                 _col("shares_chg", "Shares chg", tip="Against the quarter before.", renderFn="greenRed", **pct),
                 _col("value_bn", "Value", tip="Shares x price, USD billions.", decimalPlaces=1, prefix="$", suffix=" bn", unit="USD bn"),
                 _col("price", "Price", tip="Median value per share the managers report, restated for later splits.", decimalPlaces=2, prefix="$", unit="USD"),
                 _col("calls_mn", "Calls (mn)", tip="Shares under call options reported, millions.", decimalPlaces=1, unit="shares mn"),
                 _col("puts_mn", "Puts (mn)", tip="Shares under put options reported, millions.", decimalPlaces=1, unit="shares mn"),
                 _col("put_call", "Put/call", tip="Puts / calls, in underlying shares.", decimalPlaces=2, unit="ratio")]),
    ]


def _offerings():
    """Prospectus supplements and late-filing notices from EDGAR full-text search (composite/equity/offerings.py)."""
    from composite.equity import deals_activism as da, filing_reader, offerings as of        # imported late: the modules import composite
    link = _col("document_url", "Filing", "text", "The filing on SEC EDGAR.", linkLabel="EDGAR")
    acc = _col("accession", "Accession", "text", "The filing's number on SEC EDGAR.", hide=True)
    return [
        _w("x_offerings", "Registered offerings (424B5, 424B2)", "Prospectus supplements filed with the SEC in the last days: shares, corporate debt, "
           "asset-backed deals and structured notes, each under its own type. The type and the securities are read from the cover page of each filing. "
           "A filing is an offer, not a completed sale. Some 2,000 structured notes a week are left out unless picked.",
           "table", "/x/offerings",
           [_p("kind", "Type", "offers", "Which offerings to list.", options=[{"label": n, "value": k} for k, n in of.KINDS.items()]),
            _p("days", "Days", "7", "How many days back.", options=[{"label": f"{d} days", "value": d} for d in of.DAY_OPTIONS])],
           "Calendars", ["SEC EDGAR"], w=40, h=18, refetch=1800000, strip=[{"param": "kind", "kind": "param"}, {"param": "days", "kind": "param"}],
           cols=[_col("filing_date", "Filed", "dateString", "Day the prospectus supplement was filed.", pinned="left"),
                 _col("ticker", "Ticker", "text", "A ticker of the issuer or its parent; blank when EDGAR lists none.", **OPEN_TICKER),
                 _col("issuer", "Issuer", "text", "The registrants, as EDGAR names them."),
                 _col("type", "Type", "text", "Equity, Preferred, Debt, Convertible debt, Asset-backed or Structured notes."),
                 _col("security", "Securities offered", "text", "As printed on the cover page. A preliminary prospectus can leave amounts and rates blank."),
                 _col("method", "Method", "text", "At the market: sold over time at market prices. Sale by holders: the company receives nothing from their part."),
                 _col("stage", "Stage", "text", "Preliminary (terms not set yet) or Final."),
                 _col("form", "Form", "text"), link, acc]),
        _w("x_filings", "Filings", "What a company filed with the SEC, newest first, each in plain words. Reports and news are listed by default; insiders' trades, "
           "prospectuses and large holders are a choice away. A share listed outside the U.S. is read as the company of the same name at the SEC. A click opens the filing in the reader.",
           "table", "/x/filings",
           [_p("symbol", "Symbol", "AAPL", "Ticker of any listing."),
            _p("show", "Show", "news", "Which filings to list.", options=filing_reader.SHOW_OPTIONS)],
           "Filings", ["SEC EDGAR"], w=16, h=30, refetch=1800000, strip=[{"param": "show", "kind": "param"}],
           cols=[_col("filed", "Filed", "dateString", "Day it was filed.", pinned="left"),
                 _col("form", "Form", "text", "The SEC's name of the form. Click to read the filing.", **READ_FILING),
                 _col("what", "What it is", "text", "In plain words; an 8-K by the items it names, a 6-K by its own headline. Click to read the filing.", **READ_FILING),
                 _col("period", "Period", "dateString", "End of the period it covers, or the day of the event."),
                 _col("url", "Original", "text", "The document as filed: at the SEC, or at SEDAR+ for a Canadian company that does not file there.", linkLabel="Open")]),
        _w("x_filing", "Read a filing", "One SEC filing to read here: its own table of contents, the parts most asked for on buttons, its exhibits, and search through the whole document. "
           "Without a choice it opens the newest annual or quarterly report of the company; an 8-K or 6-K opens at its press release.",
           "table", "/x/filing",
           [_p("symbol", "Symbol", "AAPL", "Ticker of any listing."),
            _p("url", "SEC address", "", "Address of a filing on sec.gov. Empty: the company's newest report.", placeholder="paste a link"),
            _p("document", "Document", "", "Address of one document of the filing, exactly this one.", show=False),
            _p("section", "Section", "", "mda, risk, business, legal, figures, or a value of sections.", show=False),
            _p("find", "Search", "", "Words to count in every section.", show=False)],
           "Filings", ["SEC EDGAR"], w=24, h=30, refetch=21600000, reader="filing",
           cols=[_col("n", "Line", tip="Its place in the section.", decimalPlaces=0), _col("kind", "Kind", "text", "h: heading, p: paragraph, table, img: a picture, pre: text as set."),
                 _col("level", "Level", tip="Of a heading.", decimalPlaces=0), _col("text", "Text", "text"),
                 _col("rows", "Cells", "text", "The rows of a table, cell by cell; text has them too, a line each.", hide=True)]),
        _w("x_late_filings", "Late-filing notices (NT 10-K, NT 10-Q)", "Companies that told the SEC an annual or quarterly report will be late, and the report filed since "
           "for the same period. Days run from the notice to the report, or to today while none is found. The list does not say whether a company is within "
           "the extra time the rule gives.",
           "table", "/x/late_filings",
           [_p("days", "Window", "30", "Notices filed in the last days.", options=[{"label": f"{d} days", "value": d} for d in of.LATE_DAYS]),
            _p("show", "Show", "all", "All notices, or by whether a report followed.", options=[{"label": n, "value": k} for k, n in of.LATE_SHOW.items()])],
           "Filings", ["SEC EDGAR"], w=40, h=16, refetch=3600000, strip=[{"param": "days", "kind": "param"}, {"param": "show", "kind": "param"}],
           cols=[_col("filing_date", "Notice filed", "dateString", "Day the notice was filed.", pinned="left"),
                 _col("ticker", "Ticker", "text", "Blank when EDGAR lists none.", **CLICK_TICKER), _col("company", "Company", "text"),
                 _col("form", "Form", "text", "NT 10-K: annual report. NT 10-Q: quarterly report."),
                 _col("period", "Period end", "dateString", "End of the period the late report covers, as the notice names it."),
                 _col("status", "Status", "text", "Whether a report for that period is in EDGAR's index."),
                 _col("days", "Days", tip="Calendar days from the notice to the report, or to today while none is found.", formatterFn="int", unit="days"),
                 _col("report_date", "Report filed", "dateString", "Day the report was filed."),
                 _col("report_form", "Report form", "text", "Form of the report found.", hide=True),
                 _col("report_url", "Report", "text", "The report on SEC EDGAR.", linkLabel="Report"),
                 dict(link, headerName="Notice"), _col("note", "Note", "text")]),
        _w("x_deals_activism", "Deal and activist filings", "Tender offers, merger proxies, target responses and proxy material filed by someone other than the company, "
           "of all companies that file with the SEC, newest first. Names, forms and links only: no price is read, and a filing is not a completed deal. "
           "Merger communications (Form 425), more than all the others together, are left out unless picked.",
           "table", "/x/deals_activism",
           [_p("kind", "Type", "all", "Which filings to list.", options=[{"label": n, "value": k} for k, n in da.KINDS.items()]),
            _p("days", "Window", "30", "Filings of the last days.", options=[{"label": f"{d} days", "value": d} for d in da.DAY_OPTIONS])],
           "Filings", ["SEC EDGAR"], w=40, h=18, refetch=1800000, strip=[{"param": "kind", "kind": "param"}, {"param": "days", "kind": "param"}],
           cols=[_col("filing_date", "Filed", "dateString", "Day the document was filed.", pinned="left"),
                 _col("ticker", "Ticker", "text", "Of the company the filing is about; blank when EDGAR lists none.", **CLICK_TICKER),
                 _col("company", "Company", "text", "The company the filing is about: the target of an offer, the one whose holders vote."),
                 _col("type", "Type", "text", "Tender offer: SC TO-T, by a third party. Merger proxy: PREM14A or DEFM14A, for a vote on a merger or sale. Target's response: "
                      "SC 14D9. Outside proxy material: DFAN14A, from an activist holder or a bidder. Merger communication: 425."),
                 _col("filed_by", "Filed by", "text", "The bidder, holder or other party that filed it, or the company itself."),
                 _col("form", "Form", "text", "/A is an amendment."), link, acc]),
    ]


def _sec_events():
    """SEC EDGAR ownership feeds (composite/equity/sec_events.py, insiders.py, ownership.py): market-wide insider buys; a company's 13D/13G holders, insiders and proposed sales."""
    from composite.equity import insiders as ins       # imported late: the module imports composite
    frac = dict(formatterFn="normalizedPercent")
    KINDS = {"Purchase": "pos", "Sale": "neg"}               # by choice; planned and routine ones stay plain
    link = _col("document_url", "Filing", "text", "The filing on SEC EDGAR.", linkLabel="EDGAR")
    return [
        _w("x_insider_buys", "Latest insider buys (Form 4)", "Open-market or private purchases by officers, directors and 10% owners across all "
           "SEC issuers (Form 4 transaction code P covers both), from the EDGAR daily index of the latest filing days, newest first. Value = shares "
           "x price summed over the filing's purchase lots. Grants, option exercises and sales are left out. A day's filings are read "
           "a few hundred at a time (SEC fair access), so the first views of a new day are partial: the note says how much is read, and each refresh goes on.",
           "table", "/x/insider_buys",
           [_p("min_value", "Min value", "100000", "Smallest purchase value shown, USD.",
               options=[{"label": lbl, "value": v} for lbl, v in (("All", "0"), ("$100k+", "100000"), ("$250k+", "250000"), ("$1M+", "1000000"))]),
            _p("days", "Filing days", "1", "How many of the latest EDGAR filing days to read.",
               options=[{"label": f"{d}d", "value": str(d)} for d in (1, 2, 3, 5)])],
           "Movers", ["SEC EDGAR"], w=40, h=16, refetch=900000, strip=[{"param": "min_value", "kind": "param"}, {"param": "days", "kind": "param"}],
           cols=[_col("filing_date", "Filed", "dateString", "Day the Form 4 was filed (EDGAR daily index).", pinned="left"),
                 _col("trade_date", "Trade date", "dateString", "Latest purchase date in the filing."),
                 _col("ticker", "Ticker", "text", "Issuer's trading symbol as filed.", **CLICK_TICKER),
                 _col("issuer", "Issuer", "text"), _col("insider", "Insider", "text", "Reporting owner(s) as filed."),
                 _col("role", "Role", "text", "Officer title, Director, 10% owner or Other, as filed."),
                 _col("shares", "Shares", tip="Shares bought (code P lots summed).", formatterFn="int", unit="count"),
                 _col("price", "Price", tip="Share-weighted average price, USD.", decimalPlaces=2, prefix="$", unit="USD"),
                 _col("value_usd", "Value (USD)", tip="Shares x price summed over the purchase lots, USD.", formatterFn="int", prefix="$", unit="USD"),
                 _col("lots", "Lots", tip="Purchase rows in the filing.", formatterFn="int", unit="count", hide=True),
                 _col("security", "Security", "text", "Security title as filed.", hide=True), link]),
        _w("x_schedule_13d", "13D / 13G filings (5%+ holders)", "Holders of more than 5% of a class, from their Schedule 13D (may seek influence) and 13G (passive) filings on "
           "SEC EDGAR: the newest filing of each holder over three years with its percent before, or all filings, newest first. U.S. SEC filers only.",
           "table", "/x/schedule_13d", [_p("symbol", "Symbol", "AAPL", "Ticker of a U.S. SEC filer."),
                                        _p("show", "Show", "holders", "One row a holder, or every filing.", options=[{"label": "Holders", "value": "holders"}, {"label": "All filings", "value": "all"}])],
           "Fundamentals", ["SEC EDGAR"], w=20, h=14, refetch=3600000, strip=[{"param": "show", "kind": "param"}],
           cols=[_col("filer", "Holder", "text", "Reporting person (joint filers counted).", pinned="left",
                      renderFn="textClass", renderFnParams={"field": "kind", "classes": {"13D (active)": "strong"}}),
                 _col("kind", "Type", "text", "13D: active intent; 13G: passive.",
                      renderFn="textClass", renderFnParams={"classes": {"13D (active)": "sec-13d", "13G (passive)": "imp-low"}}),
                 _col("pct_class", "% of class", tip="Percent of the class reported on the cover page. Under 5% the holder left the list with this filing.", decimalPlaces=2, suffix="%"),
                 _col("shares_chg", "Shares, change", tip="Shares against the same holder's filing before, both restated for splits since: what it bought or sold. Blank when there is none in three years, or when the company's number of shares changed too much between them to compare.", formatterFn="int", unit="count", renderFn="greenRed"),
                 _col("pct_chg", "% of class, change", tip="Percentage points against that filing. It also moves when the company issues or buys back shares.", decimalPlaces=2, suffix=" pp"),
                 _col("class", "Class", "text", "Class of shares, where the filing names one."),
                 _col("filing_date", "Filed", "dateString", "Day the schedule was filed."),
                 _col("form", "Form", "text", "Form as filed (/A = amendment)."),
                 _col("pct_prev", "% before", tip="Percent of the class in that filing.", decimalPlaces=2, suffix="%", hide=True),
                 _col("shares", "Shares", tip="Aggregate shares reported on the cover page.", formatterFn="int", unit="count"),
                 _col("event_date", "Event date", "dateString", "Date of the event that required the filing.", hide=True),
                 _col("note", "Note", "text", "Why a figure is blank, or who else reports the same shares."), link]),
        _w("x_ownership", "Ownership Summary", "Four answers in a line each: who owns the company, whether institutions add or leave, whether insiders buy or sell by their own choice, "
           "and whether a holder has filed a Schedule 13D, which allows it to seek influence. Each with its date; click one for the card behind it. Outside the U.S.: what Yahoo Finance "
           "and, for Canada, TMX publish.",
           "markdown", "/x/ownership", [_p("symbol", "Symbol", "AAPL", "Yahoo Finance ticker.")], "Fundamentals", ["SEC EDGAR", "Yahoo Finance"], w=40, h=8, refetch=3600000),
        _w("x_insider_people", "Insider Summary (Forms 3, 4, 5)", "One row for each officer, director and large holder that bought or sold in the last twelve months, or that filed at all, latest trader first: "
           "what they bought minus sold by their own choice, the sales under 10b5-1 plans apart, and how much of the holding that moved. Click a name for that person's transactions. "
           "U.S. SEC filers only.",
           "table", "/x/insider_people", [_p("symbol", "Symbol", "AAPL", "Ticker of a U.S. SEC filer."),
                                         _p("show", "Show", "traded", "Those who bought or sold in twelve months, or everyone who filed.", options=[{"label": n, "value": k} for k, n in ins.PEOPLE.items()])],
           "Fundamentals", ["SEC EDGAR"], w=24, h=20, refetch=3600000, strip=[{"param": "show", "kind": "param"}],
           cols=[_col("insider", "Insider", "text", "Click for this person's transactions.", pinned="left", **CLICK_INSIDER),
                 _col("net_3m", "Net 3M", tip="Bought minus sold in the market by choice, USD: no 10b5-1 plan, no tax sale, nothing bought from the company. Blank: none.", formatterFn="int", prefix="$", unit="USD", renderFn="greenRed"),
                 _col("net_12m", "Net 12M", tip="Bought minus sold by choice, USD: no 10b5-1 plan, no tax sale. Blank: none.", formatterFn="int", prefix="$", unit="USD", renderFn="greenRed"),
                 _col("planned_12m", "10b5-1 (12M)", tip="Trades under a plan adopted months before, USD. Not in the net.", formatterFn="int", prefix="$", unit="USD"),
                 _col("holding_chg", "Holding changed", tip="Shares bought minus sold in twelve months, planned ones too, against the holding without those trades.", renderFn="greenRed", decimalPlaces=1, **frac),
                 _col("last_date", "Last trade", "dateString", "Of the latest purchase or sale; without one, of the latest transaction or filing."),
                 _col("last_kind", "Action", "text", "Kind of that transaction.", renderFn="textClass", renderFnParams={"classes": KINDS}),
                 _col("last_price", "Price", tip="Average price of that transaction, USD.", decimalPlaces=2, prefix="$", unit="USD"),
                 _col("role", "Role", "text", "Officer title, Director or 10% owner, as filed."),
                 _col("held", "Shares held", tip="Every account on the latest filings (own name, trusts, funds, family), with the class that converts into the listed one; no options, units or unvested awards. The people of a fund can report the same shares.", formatterFn="int", unit="count"),
                 _col("held_direct", "Held directly", tip="Of which in the person's own name.", formatterFn="int", unit="count", hide=True),
                 _col("last_shares", "Shares traded", tip="In that transaction; minus = disposed of.", formatterFn="int", unit="count", hide=True),
                 _col("owner_url", "All companies", "text", "This person's insider filings at every company, on SEC EDGAR.", linkLabel="EDGAR"), _col("owner_cik", "CIK", "text", hide=True)]),
        _w("x_insider_flow", "Monthly Insider Flow", "Purchases, sales by choice and sales under 10b5-1 plans, by month over twelve months, with the share price. Exercises, tax "
           "withholding, gifts and grants are left out. U.S. SEC filers only.",
           "chart", "/x/insider_flow", [_p("symbol", "Symbol", "AAPL", "Ticker of a U.S. SEC filer.")], "Fundamentals", ["SEC EDGAR"], w=16, h=20, raw=True, refetch=3600000,
           cols=[_col("month", "Month", "text", pinned="left"), _col("net", "Discretionary net", tip="Bought minus sold by choice, USD.", formatterFn="int", prefix="$", unit="USD", renderFn="greenRed"),
                 _col("bought", "Bought", tip="By choice, USD.", formatterFn="int", prefix="$", unit="USD"), _col("sold", "Discretionary sales", tip="USD.", formatterFn="int", prefix="$", unit="USD"),
                 _col("planned", "10b5-1 sales", tip="Under Rule 10b5-1 plans, USD.", formatterFn="int", prefix="$", unit="USD"),
                 _col("planned_bought", "10b5-1 buys", tip="Under Rule 10b5-1 plans, USD.", formatterFn="int", prefix="$", unit="USD"),
                 _col("from_company", "Issuer purchases", tip="Bought in a placement or an offering, USD.", formatterFn="int", prefix="$", unit="USD")]),
        _w("x_insider_trades", "Insider transactions (Forms 4, 5, 144)", "Every purchase and sale by officers, directors and large holders over twelve months, newest first: price, value and what part of the "
           "holding it was. By choice, under a 10b5-1 plan and routine ones (exercises, tax withholding, gifts, grants) are kept apart. Planned (Form 144): the notices of proposed sales, and whether a sale followed. U.S. SEC filers only.",
           "table", "/x/insider_trades",
           [_p("symbol", "Symbol", "AAPL", "Ticker of a U.S. SEC filer."),
            _p("show", "Show", "trades", "Which transactions.", options=[{"label": n, "value": k} for k, n in ins.SHOWS.items()]),
            {"paramName": "insider", "label": "Insider", "value": "", "type": "endpoint", "optionsEndpoint": "/x/insider_names", "optionsParams": {"symbol": "$symbol"}, "optional": True, "show": True,
             "description": "One person or fund, or everyone. A click on a name in the table of insiders does the same."}],
           "Fundamentals", ["SEC EDGAR"], w=40, h=18, refetch=3600000, strip=[{"param": "show", "kind": "param"}],
           cols=[_col("trade_date", "Date", "dateString", "Day of the transaction.", pinned="left"),
                 _col("insider", "Insider", "text", "Click for this person's transactions only.", **CLICK_INSIDER), _col("role", "Role", "text", "Officer title, Director or 10% owner, as filed."),
                 _col("kind", "Action", "text", "By choice unless the row says otherwise.", renderFn="textClass", renderFnParams={"classes": KINDS}),
                 _col("followed", "Form 4", "text", "Whether that person reported selling those shares on Form 4, from the day before the notice to 90 days after. Part sold: how many. None yet: the notice is at most 10 days old. No Form 4 since: the person has filed none after the notice, for instance after leaving the company, and may have sold. Blank: the seller's name is of nobody who files Form 4 here, such as a trust or its trustee.",
                      renderFn="textClass", renderFnParams={"classes": {"None yet": "sec-13d", "No sale reported": "strong", "Sale reported": "imp-low", "No Form 4 since": "imp-low"}}),
                 _col("shares", "Shares", tip="Minus = disposed of. Restated for splits since.", formatterFn="int", unit="count", renderFn="greenRed"),
                 _col("price", "Price", tip="Average over the lots, USD, restated for splits since.", decimalPlaces=2, prefix="$", unit="USD"),
                 _col("value_usd", "Value", tip="Shares x price, USD; purchases and sales only.", formatterFn="int", prefix="$", unit="USD", renderFn="greenRed"),
                 _col("pct_holding", "% of holding", tip="Shares / all the person's shares before the transaction: every account and class of common stock on the filings.", renderFn="greenRed", decimalPlaces=1, **frac),
                 _col("held_after", "Held after", tip="In the same account (direct, or the trust or fund named).", formatterFn="int", unit="count"),
                 _col("held_as", "Held", "text", "Direct, or through whom."),
                 _col("plan_date", "10b5-1 plan", "dateString", "Adoption date of the trading plan the notice names; blank when it names none."),
                 _col("sold_3m", "Sold in 3 months", tip="Shares the notice lists as sold in the three months before it, by the seller and related persons, all share classes together.", formatterFn="int", unit="count"),
                 _col("acquired_by", "Acquired by", "text", "How the shares were acquired, as stated in the notice."),
                 _col("pct_out", "% of shares", tip="Proposed shares / shares outstanding stated in the notice.", decimalPlaces=4, suffix="%", hide=True), _col("broker", "Broker", "text", hide=True), _col("form", "Form", "text", hide=True),
                 _col("filing_date", "Filed", "dateString", "Day the form was filed.", hide=True), _col("security", "Security", "text", hide=True),
                 _col("note", "Footnote", "text", "First footnote of the transaction, shortened.", hide=True, explains=["price", "value_usd"]), _col("owner_cik", "CIK", "text", hide=True), link]),
        _w("x_form_144", "Proposed insider sales (Form 144)", "Notices of proposed sale by officers, directors, large holders and other affiliates over the last "
           "twelve months, newest first, from SEC EDGAR. A notice is filed when the sell order is placed or before: it is an intention, not a confirmed "
           "sale. A 10b5-1 plan date means the sale follows a trading plan adopted on that day. U.S. SEC filers only.",
           "table", "/x/form_144", [_p("symbol", "Symbol", "AAPL", "Ticker of a U.S. SEC filer.")],
           "Fundamentals", ["SEC EDGAR"], w=40, h=16, refetch=3600000,
           cols=[_col("filing_date", "Filed", "dateString", "Day the notice was filed.", pinned="left"),
                 _col("sale_date", "Approx. sale", "dateString", "Approximate date of the proposed sale, as stated."),
                 _col("seller", "Seller", "text", "Person or entity for whose account the shares are to be sold."),
                 _col("relationship", "Relationship", "text", "Relationship to the company, as stated."),
                 _col("shares", "Proposed shares", tip="Shares to be sold, as stated in the notice.", formatterFn="int", unit="count"),
                 _col("value_usd", "Proposed value", tip="Market value of those shares as stated in the notice, USD.", formatterFn="int", prefix="$", unit="USD"),
                 _col("price", "Price", tip="Stated value / shares, USD: not a sale price.", decimalPlaces=2, prefix="$", unit="USD"),
                 _col("sold_3m", "Sold in 3 months", tip="Shares the notice lists as sold in the three months before it, by the seller and related persons (family, trusts), all share classes together.", formatterFn="int", unit="count"),
                 _col("plan_date", "10b5-1 plan", "dateString", "Adoption date of the trading plan; blank when the notice names none."),
                 _col("acquired_by", "Acquired by", "text", "How the shares were acquired, as stated."),
                 _col("pct_out", "% of shares", tip="Proposed shares / shares outstanding stated in the notice.", decimalPlaces=4, suffix="%", hide=True),
                 _col("security", "Security", "text", "Share class, as stated."), _col("broker", "Broker", "text", hide=True),
                 _col("form", "Form", "text", "144, or 144/A for a correction: the notice it replaces is left out."), link]),
    ]


def _credit():
    """Structured credit (composite/credit/): holders, dealer positions, the ABS-15G pipeline, the pool pricer, bank NDFI and RC-S."""
    from composite import BANK_STRESS_RATIOS
    from composite.credit import cycle_flows, dealers, holders, pipeline      # imported late: the modules import composite
    usd_bn = dict(decimalPlaces=1, prefix="$", suffix=" bn", unit="USD bn")
    usd_bn3 = dict(decimalPlaces=3, prefix="$", suffix=" bn", unit="USD bn")
    pct = dict(decimalPlaces=2, suffix="%")
    pct1 = dict(decimalPlaces=1, suffix="%")
    num = [("wac", "WAC (%)", "6.5", "Gross coupon of the loans, percent."), ("wam", "WAM (months)", "360", "Remaining term, months."),
           ("servicing", "Servicing (%)", "0.5", "Servicing and guarantee fee, percent; the investor coupon is WAC minus this."),
           ("psa", "Speed (PSA)", "150", "Prepayment speed in percent of the PSA benchmark (100 PSA: CPR rising to 6% by month 30)."),
           ("cdr", "Default rate (CDR %)", "0", "Constant annual default rate, percent of the performing balance."),
           ("severity", "Loss severity (%)", "35", "Share of a defaulted balance lost (the rest recovered the same month)."),
           ("wala", "Loan age (months)", "0", "Months since origination: the PSA ramp starts from here."),
           ("sub_pct", "Sub B (%)", "0", "Subordinate tranche as a percent of the pool; 0 = a plain pass-through."),
           ("price", "Price", "", "Price per 100 of face; blank = 100."), ("ytm", "Yield (%)", "", "Bond-equivalent yield; overrides the price.")]
    return [
        _w("x_credit_holders", "Who holds structured & private credit", "Holder shares (%) or amounts outstanding of private credit loans, "
           "commercial mortgages, agency and GSE securities, private-label MBS/ABS (Fed Z.1, USD bn, end of quarter) and what U.S. ABS "
           "issuers hold; or euro-area securitised loans by originator (ECB FVC, EUR bn). Z.1 codes: FL = book value, LM = market value; "
           "each answer states its basis.", "chart", "/x/credit_holders",
           [_p("preset", "Market", "private_credit", "Which market's holders.", options=holders.PRESET_OPTIONS),
            _p("view", "Show", "share", "Share of the holders listed (%) or amounts outstanding (USD bn or EUR bn).", typ="tabs", options=holders.VIEW_OPTIONS)],
           "Credit", ["Federal Reserve", "ECB"], w=22, h=18, raw=True, refetch=3600000, dynamicSource=True, strip=[RANGE_STRIP, VIEW_STRIP]),
        _w("x_dealer_securitized", "Primary dealer positions in ABS and MBS", "Primary dealers' weekly net positions (long minus short) in asset-backed "
           "securities by collateral, non-agency RMBS and CMBS, or agency MBS (TBAs, specified pools, agency CMBS), USD bn, as of Wednesday "
           "(NY Fed Primary Dealer Statistics, millions / 1,000). Below zero = net short.", "chart", "/x/dealer_securitized",
           [_p("group", "Products", "abs", "Which family of securitized products.", typ="tabs", options=dealers.GROUP_OPTIONS)],
           "Credit", ["NY Fed"], w=18, h=18, raw=True, refetch=3600000, strip=[RANGE_STRIP, {"param": "group", "kind": "param"}]),
        _w("x_dealer_transactions", "Primary Dealer ABS & MBS Volume", "What primary dealers bought and sold during each week ended Wednesday, USD bn: "
           "asset-backed securities and non-agency RMBS and CMBS, or agency pass-throughs with TBA cash trades, TBA dollar rolls and specified "
           "pools apart (NY Fed Primary Dealer Statistics, millions / 1,000). Volumes, not positions.", "chart", "/x/dealer_transactions",
           [_p("group", "Products", "credit", "Credit products, or agency TBAs and specified pools.", typ="tabs", options=cycle_flows.GROUP_OPTIONS)],
           "Credit", ["NY Fed"], w=40, h=16, raw=True, refetch=3600000, strip=[RANGE_STRIP, {"param": "group", "kind": "param"}]),
        _w("x_credit_cycle", "GZ Credit Spread & Excess Bond Premium", "Federal Reserve staff estimates since 1973, monthly, bp: the "
           "Gilchrist-Zakrajšek spread of U.S. nonfinancial corporate bonds over matched Treasuries, and the excess bond premium, the part expected "
           "default does not explain (above zero = tight credit). Or the chance of a recession starting within 12 months that the premium implies. "
           "A different measure from the ICE BofA option-adjusted spreads.", "chart", "/x/credit_cycle",
           [_p("view", "Show", "spread", "Spread and premium (bp), or the recession probability (%).", typ="tabs", options=cycle_flows.VIEW_OPTIONS),
            dict(SHADE_PARAM, value="rec")],
           "Credit", ["Federal Reserve"], w=40, h=16, raw=True, refetch=3600000, dynamicSource=True, strip=[RANGE_STRIP, VIEW_STRIP, SHADE_STRIP]),
        _w("x_abs_pipeline", "Securitization pipeline (Form ABS-15G)", "Form ABS-15G filings on SEC EDGAR, newest first. Item 2.01 (Rule 15Ga-2): "
           "third-party due-diligence findings furnished at least five business days before a registered or Rule 144A ABS, CMBS or RMBS "
           "deal is first sold, an early sign of a new issue. Items 1.01-1.03 (Rule 15Ga-1): repurchase demands on earlier deals. Offshore "
           "(Cayman) broadly syndicated loan CLOs generally fall outside Rule 15Ga-2. Asset class guessed from the depositor's name.",
           "table", "/x/abs_pipeline",
           [_p("days", "Window", "30", "Filing days to read.", typ="tabs", options=[{"label": f"{d}d", "value": str(d)} for d in pipeline.DAY_OPTIONS]),
            _p("rule", "Filings", "new_issue", "Due diligence before a new issue (Rule 15Ga-2), repurchase demands (Rule 15Ga-1), or all.",
               options=[{"label": "New issues", "value": "new_issue"}, {"label": "Repurchases", "value": "repurchase"}, {"label": "All", "value": "all"}]),
            _p("sector", "Asset class", "all", "Keyword guess from the depositor's name.", options=[{"label": v, "value": k} for k, v in pipeline.SECTORS.items()])],
           "Credit", ["SEC EDGAR"], w=24, h=18, refetch=1800000,
           strip=[{"param": "days", "kind": "param"}, {"param": "rule", "kind": "param"}, {"param": "sector", "kind": "param"}],
           cols=[_col("filing_date", "Filed", "dateString", "Day the ABS-15G was filed.", pinned="left"),
                 _col("depositor", "Depositor / sponsor", "text", "Filer as EDGAR names it (the depositor or securitizer)."),
                 _col("asset_class", "Asset class", "text", "Keyword guess from the name; Other when the name does not say."),
                 _col("rule", "Rule", "text", "15Ga-2: due diligence before a new issue (Item 2.01). 15Ga-1: repurchase demands (Items 1.01-1.03)."),
                 _col("items", "Items", "text", "Form ABS-15G items reported.", hide=True), _col("form", "Form", "text", "ABS-15G, or /A for an amendment."),
                 _col("accession", "Accession", "text", "EDGAR accession number.", hide=True),
                 _col("document_url", "Filing", "text", "The filing on SEC EDGAR.", linkLabel="EDGAR")]),
        _w("x_mbs_pricer", "MBS / ABS pool and tranche pricer", "Price to yield (or yield to price) of a mortgage or ABS pool at a prepayment speed "
           "(PSA) and a constant default rate (CDR) with loss severity: WAL, bond-equivalent yield, static modified duration and convexity, "
           "principal loss. With Sub B above 0: a two-tranche sequential-pay split (Senior A paid first, Sub B written down first). Tables: "
           "price by PSA and yield move; yield and loss by PSA and CDR. A model of the inputs, not a market quote.",
           "markdown", "/x/mbs_pricer", [_p(k, label, v, d) for k, label, v, d in num], "Credit", ["Terminal"], w=16, h=18, refetch=3600000),
        _w("x_bank_stress", "Bank Balance-Sheet Stress", "Quarterly unrealized securities gains and losses relative to Tier 1 capital, "
           "uninsured deposit shares and non-owner-occupied commercial real estate loans relative to total capital. "
           "Category I/II banks include AOCI in capital. Category III/IV banks can opt out.",
           "chart", "/x/bank_stress", [_p("symbol", "Bank", "JPM", "Holding company ticker for its largest FDIC-insured bank.")],
           "Banking", ["FDIC", "FFIEC NIC"], w=40, h=18, raw=True, refetch=3600000),
        _w("x_bank_stress_board", "U.S. Bank Balance-Sheet Stress Monitor", "Compare the 30 largest FDIC-insured banks by assets "
           "in the latest quarter with major bank filings. Negative securities marks are unrealized losses.",
           "table", "/x/bank_stress_board", [], "Banking", ["FDIC"], w=40, h=18, refetch=3600000,
           cols=[_col("bank", "Bank", "text", "Click for the insured bank's FFIEC reports.", pinned="left",
                      renderFn="cellOnClick", renderFnParams={"actionType": "groupBy", "groupBy": {"paramName": "cert", "valueField": "cert"}}),
                 _col("assets_bn", "Assets", tip="Total assets in USD billions.", **usd_bn),
                 *[_col(k, label, tip=tip, **pct) for k, (label, tip) in BANK_STRESS_RATIOS.items()],
                 _col("cert", "FDIC cert", "text", "FDIC certificate number.", hide=True),
                 _col("date", "Quarter", "dateString", "Call Report quarter end.")]),
        _w("x_bank_ndfi_leaders", "Banks lending to nonbank lenders (NDFI loans)", "The 30 U.S. banks with the most loans to nondepository financial "
           "institutions (private credit funds, BDCs, mortgage and consumer lenders, PE funds), latest FDIC quarter: USD bn, share of net "
           "loans and of equity, and the change over four quarters (blank across the 2025 Schedule RC-C reclassification).",
           "table", "/x/bank_ndfi_leaders", [], "Banking", ["FDIC"], w=40, h=18, refetch=3600000,
           cols=[_col("rank", "#", tip="Rank by NDFI loans.", formatterFn="int", unit="count", pinned="left"),
                 _col("bank", "Bank", "text", "Click to look up the insured bank by FDIC certificate.", pinned="left",
                      renderFn="cellOnClick", renderFnParams={"actionType": "groupBy", "groupBy": {"paramName": "cert", "valueField": "cert"}}),
                 _col("ndfi_bn", "NDFI loans", tip="Loans to nondepository financial institutions, USD bn: consolidated where filed, else domestic offices.", **usd_bn),
                 _col("pct_loans", "% of loans", tip="NDFI loans / net loans and leases, percent.", **pct),
                 _col("pct_equity", "% of equity", tip="NDFI loans / total equity capital, percent.", **pct),
                 _col("yoy_pct", "4Q change", tip="Change against four quarters earlier, percent; blank across the 2025 RC-C reclassification.", renderFn="greenRed", **pct),
                 _col("ndfi_domestic_bn", "Domestic", tip="NDFI loans of domestic offices only, USD bn.", hide=True, **usd_bn),
                 _col("basis", "Basis", "text", "Consolidated (all offices) or domestic: a bank without foreign offices files domestic figures only."),
                 _col("cert", "FDIC cert", "text", "FDIC certificate number.", hide=True), _col("date", "Quarter", "dateString", "Report date.", hide=True)]),
        _w("x_bdc_soi", "BDC Portfolio Marks (SEC)", "Business development companies, the public window on private credit: "
           "portfolio fair value against cost at the latest filed quarter, unrealized gain or loss, first-lien, junior and equity mix, ten "
           "largest holdings, mean loan spread and maturity. From SEC BDC data sets and reported XBRL totals; six weeks or more behind the "
           "quarter end. Mix columns are blank where a filer's schedule does not add up to its reported totals.",
           "table", "/x/bdc_soi", [], "Credit", ["SEC"], w=40, h=20, refetch=3600000,
           cols=[_col("bdc", "BDC", "text", "The company; the first row adds up all of them.", pinned="left"),
                 _col("fair_value_bn", "Fair value", tip="Total investments at fair value as reported, USD bn.", **usd_bn3),
                 _col("cost_bn", "Cost", tip="Total investments at amortized cost as reported, USD bn.", **usd_bn3),
                 _col("mark_pct", "FV / cost", tip="Fair value / cost, percent: below 100 the portfolio is marked under cost.", **pct),
                 _col("unrealized_bn", "Unrealized", tip="Fair value - cost, USD bn.", renderFn="greenRed", **usd_bn3),
                 _col("first_lien_pct", "First lien", tip="First-lien and unitranche loans, percent of fair value.", **pct1),
                 _col("junior_pct", "Junior debt", tip="Second-lien, subordinated and unsecured debt, percent of fair value.", **pct1),
                 _col("equity_pct", "Equity", tip="Common, preferred, warrants, fund and joint venture interests, percent of fair value.", **pct1),
                 _col("top10_pct", "Top 10", tip="Ten largest schedule lines, percent of fair value (lines, not borrowers).", **pct1),
                 _col("spread_pct", "Spread", tip="Mean contractual spread over SOFR, Prime or another base rate, percentage points, by fair value.", **pct),
                 _col("maturity_years", "Maturity", tip="Mean years to maturity of the debt, by fair value.", decimalPlaces=1, unit="years"),
                 _col("due_3y_pct", "Due in 3Y", tip="Debt maturing within three years of the period end, percent.", **pct1),
                 _col("holdings", "Lines", tip="Schedule lines used.", formatterFn="int", unit="count"),
                 _col("schedule_pct", "Schedule", tip="Schedule lines / reported fair value, percent; the mix is shown within 2% of 100.", hide=True, **pct1),
                 _col("period", "Quarter", "dateString", "Period end."), _col("form", "Form", "text", "10-Q or 10-K.", hide=True),
                 _col("filed", "Filed", "dateString", "Filing date.", hide=True), _col("cik", "CIK", "text", "SEC company number.", hide=True),
                 _col("filing_url", "Filing", "text", "The filing on SEC EDGAR.", linkLabel="EDGAR")]),
        _w("x_bank_ndfi_mix", "Bank's NDFI loans by counterparty (call report)", "One U.S. bank's loans to nondepository financial institutions by type "
           "of borrower (mortgage, business credit incl. CLOs and BDCs, private equity funds, consumer credit, other): drawn (Schedule RC-C "
           "Memorandum 10) and undrawn commitments (RC-L), USD bn, and each type's share. Consolidated (RCFD) where filed, else domestic offices "
           "(RCON). The bank that files the call report, not its holding company.",
           "table", "/x/bank_ndfi_mix", [_p("symbol", "Bank", "JPM", "Ticker of a U.S. bank holding company (JPM, BAC, WFC, C, GS).")],
           "Banking", ["FFIEC"], w=40, h=14, refetch=3600000,
           cols=[_col("counterparty", "Borrower type", "text", "Type of nondepository financial institution.", pinned="left"),
                 _col("drawn_bn", "Drawn", tip="Loans outstanding, USD bn (RC-C Memorandum 10).", **usd_bn),
                 _col("undrawn_bn", "Undrawn", tip="Unused commitments, USD bn (Schedule RC-L).", **usd_bn),
                 _col("total_bn", "Total", tip="Drawn + undrawn, USD bn.", **usd_bn),
                 _col("share_pct", "Share", tip="Share of the bank's drawn + undrawn NDFI exposure, percent.", **pct),
                 _col("basis", "Basis", "text", "RCFD = consolidated, RCON = domestic offices.")]),
        _w("x_bank_securitizations", "Bank-securitized loans: size and performance (RC-S)", "Loans U.S. banks sold into securitizations while keeping "
           "servicing or recourse (Call Report Schedule RC-S), by asset type: principal (USD bn), 30-89 and 90+ days past due and annualized "
           "net charge-offs (percent of principal). All reporting banks, or the largest bank of one holding company (ticker).",
           "table", "/x/bank_securitizations", [_p("symbol", "Bank (optional)", "", "Ticker of a U.S. bank holding company; blank = all reporting banks.")],
           "Banking", ["FDIC"], w=40, h=14, refetch=3600000, dynamicSource=True,
           cols=[_col("asset", "Asset type", "text", "Schedule RC-S asset type.", pinned="left"),
                 _col("principal_bn", "Principal", tip="Outstanding principal sold and securitized, USD bn.", **usd_bn),
                 _col("dpd30_89_pct", "30-89 days", tip="Past due 30-89 days, percent of principal.", **pct),
                 _col("dpd90_pct", "90+ days", tip="Past due 90 days or more, percent of principal.", **pct),
                 _col("chargeoff_ann_pct", "Net charge-offs", tip="Charge-offs minus recoveries, year to date annualized, percent of principal.", **pct)]),
    ]
