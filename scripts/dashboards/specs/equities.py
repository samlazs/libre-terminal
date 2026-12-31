from ..dsl import (
    STACKS,
    W,
    C,
    LIB,
    METRICS,
    ANALYST_ACTIONS,
    MOVERS,
    X,
    NEWS,
    HYPERSCALERS,
    T,
    D,
    P,
    SYMBOL,
    REPORT,
    PERF,
)

DASHBOARDS = [
    # ============================================================ EQUITIES
    D("eq-company", "Company", "equities", "Everything about one company: price, profile, statements, estimates, ownership, filings, options. Type a ticker once.", [
        # Tab order follows how an analyst works a name (layout review 1.2): what it is, how it trades against peers, what it earns,
        # what it is worth, who owns and shorts it, events and options, then the raw filings.
        # DES: chart, snapshot and company news first, consensus and recent analyst actions beside them, comps below
        # who it is and what it is worth (one card), what happened and what comes next (Latest, the news), how it is priced beside its peers
        T("Overview", rows=STACKS([X("snapshot", 40, 12)],
            (24, [W("yfinance/tv_widget/view", h=26)]),
            (16, [X("company_latest", h=10), NEWS(h=16, subject="symbol", title="Company news", compact=True)]),
        ) + [[X("comps", 40, 21, title="Comparable companies", cols=["name", "symbol", "mcap_usd", "pe", "fwd_pe", "ev_ebitda", "ev_sales", "pb", "gross_margin", "op_margin", "rev_growth",
                                                                    "eps_growth", "roe", "div_yield", "ret_1y", "note"])]]),
        # how it moved against the market, how steadily beside its peers, and what those peers cost: one screen. The sources' own records in one card below
        T("Price & Peers", rows=[[X("chart", 25, 21, compare="^GSPC", view="pct", period="1Y"), W("x:risk_stats", 15, 21, wid="x_peer_risk")],
                                 [X("comps", 40, 22)],
                                 [LIB("Price data and records", ["equity/price/historical", "equity/price/quote", "equity/fundamental/metrics", "equity/profile", "yfinance/asset_info/view",
                                                                 "equity/compare/peers", "equity/compare/groups", "equity/price/nbbo"], w=40, h=20, first="equity/price/historical")]]),
        # the three statements (SEC filings for U.S. filers, Yahoo elsewhere, with an LTM / MRQ column beside the fiscal years),
        # then segment revenue from SEC filings (keyless, U.S. filers; the former Segments & KPIs tab, layout review 1.2); the
        # KPI endpoints after it need legacy V4 (FMP / Intrinio)
        T("Financials", cols=1, h=16, rows=[
            [W("x:financials", 40, 22, wid="x_financials", title="Income statement")],
            [W("x:financials", 40, 22, wid="x_financials_balance", title="Balance sheet")],
            [W("x:financials", 40, 22, wid="x_financials_cash", title="Cash flow statement")],
            [X("fundamental_chart", 40, 22, title="Fundamental Chart")],
        ], auto=["equity/fundamental/employee_count",
                 "equity/fundamental/historical_attributes", "equity/fundamental/latest_attributes", "equity/fundamental/search_attributes",
                 "equity/fundamental/esg_score"]),
        T("Segments", rows=[
            [X("segments", 22, 32, title="Segments (SEC)"), X("segment_chart", 18, 32)],      # the figures and their picture
        ], auto=["equity/fundamental/revenue_per_segment", "equity/fundamental/revenue_per_geography"]),
        # every ratio over time first; then where the multiple sits in its own history beside the market cap; what drives the
        # returns and what the company does with its cash, five years each at full width; the sources' own tables in one library
        T("Growth & Ratios", rows=[
            [X("ratios", 40, 32)],
            [X("valuation_bands", 24, 18, title="Valuation bands"),
             W("equity/historical_market_cap", 16, 18, title="Market cap history", plot={"x": "date", "ys": ["market_cap"], "split": "", "type": "line"})],
            [X("roic_dupont", 40, 10)],
            [X("capital_alloc", 40, 10, title="Capital allocation and dilution")],
            [LIB("Growth & Provider Ratios", ["equity/fundamental/income_growth", "equity/fundamental/balance_growth", "equity/fundamental/cash_growth",
                                                       "equity/fundamental/ratios", "equity/fundamental/trailing_dividend_yield", "equity/price/performance"], w=40, h=12)],
        ]),
        # EE / ANR, earnings day first: the report against the consensus (with the reaction and the next quarter the company
        # guides for), where the consensus is now beside the record of surprises, what was said on the call, what analysts did
        # since and how the consensus moved; everything else in one library
        T("Estimates", rows=[
            [X("earnings", 18, 22, title="Earnings: expected vs reported"), X("earnings_release", 22, 22, title="Earnings release (SEC 8-K, exhibit 99.1)")],
            [X("consensus", 23, 14, title="Consensus and revisions"), X("earnings_history", 17, 14, title="EPS surprise history")],
            [X("earnings_transcript", 40, 24)],            # what was said in the report picked above
            [W("equity/estimates/price_target", 23, 16, title="Analyst actions", **ANALYST_ACTIONS), X("consensus_revisions", 17, 16)],
            [X("consensus", 23, 14, source="nasdaq", title="Extended EPS consensus (4FY / 5Q)",
               cols=["period", "eps", "eps_low", "eps_high", "eps_n", "eps_growth", "up_30d", "down_30d", "note"]),
             W("yfinance/estimates/eps_revisions", 17, 14, title="EPS Revision Breadth (7 and 30 days)")],
            [LIB("More estimates", ["rest:yfinance/estimates/*", "rest:equity/estimates/*", "equity/fundamental/historical_eps", "equity/fundamental/transcript"], w=40, h=12)]]),
        # four answers first, then holders and insiders as a table beside a chart: that is the first screen. Below, in the same order: more on
        # the holders, stakes over 5%, every insider trade (the sales announced on Form 144 are a choice of that card), who runs the company
        # and what they are paid. Cards that only read SEC filings fold away for a company listed elsewhere (mk)
        T("Ownership & Insiders", rows=[
            [X("ownership", 40, 13)],
            [X("top_holders", 24, 19), X("holder_moves", 16, 19, mk=["us"])],
            [X("insider_people", 24, 17, mk=["us"]), X("insider_flow", 16, 17, mk=["us"])],
            [X("holders_13f", 14, 14, mk=["us"]), W("yfinance/ownership/mutual_fund", 13, 14, title="Top Mutual-Fund Holders", sort="percent_held:desc"),
             W("etf/equity_exposure", 13, 14, title="ETFs that hold it", sort="weight:desc", cols=["etf_symbol", "etf_name", "weight"], mk=["us"])],
            [X("schedule_13d", 40, 9, title="5%+ Holders (Schedule 13D / 13G)", mk=["us"])],
            [X("insider_trades", 40, 15)],
            [W("equity/fundamental/management", 20, 12), W("sec/executive_compensation", 20, 12, compact=True, mk=["us"])],
            [LIB("More Ownership & Pay", ["sec/beneficial_ownership", "sec/pay_versus_performance", "sec/management_profiles", "equity/fundamental/management_compensation",
                                               "equity/ownership/share_statistics", "yfinance/ownership/*", "equity/ownership/major_holders", "x:form_144"], w=40, h=9,
                 first="equity/ownership/share_statistics")],
        ], whole=True),
        # the four charts first, each beside the one it is read with, then the three tables behind them
        T("Shorts & Dark Pool", rows=[[W("x:short_volume", 20, 18, wid="x_short_volume", title="Daily Short Volume (FINRA Reg SHO)"),
                                       W("x:short_volume", 20, 18, wid="x_darkpool_ats", title="Weekly Off-Exchange ATS/OTC Volume (FINRA)")],
                                      [X("short_interest_chart", 20, 18), X("sec_ftd", 20, 18)],
                                      [W("equity/shorts/short_interest", 20, 14), W("equity/darkpool/otc", 20, 14)],
                                      [W("equity/shorts/fails_to_deliver", 40, 12)]],
          auto=["equity/shorts/*"]),
        T("Dividends & Events", rows=[[X("key_developments", 40, 16, title="Key Developments (8-K)")],
                                      [W("yfinance/company_calendar", 14, 14), W("equity/fundamental/dividends", 13, 14), W("equity/fundamental/historical_splits", 13, 14)]],
          auto=["equity/calendar/events"]),
        T("Options", rows=[[W("derivatives/options/chains", 40, 16, provider="yfinance", groups=["Symbol"])]], auto=["cboe/options/term_structure", "cboe/options/smile", "cboe/options/surface", "cboe/options/stats"]),
        # what the company filed beside the reader; a click in the list opens there. The single tools behind it, for one part or one exhibit, share a card below
        T("Filings & SEC Data", rows=[
            [X("filings", 16, 46), X("filing", 24, 46)],
            [W("sec/as_filed_statement", 20, 18), W("equity/compare/company_facts", 20, 18, params={"fact": "NetIncomeLoss"})],        # every filer has it; "Revenues", the default, ends in 2018 for Apple
            # the SEC income, balance and cash flow statements are the Source menu of Financials (layout review 2.5)
            # not first: the overview turns a whole report into text inside the data service, which stops all cards for a minute on a long 20-F (Petrobras)
            [LIB("More SEC tools", [
                W("sec/company_filings"),
                W("sec/company_overview"),
                W("sec/filing_headers"),
                W("sec/filing_viewer_app"),
                W("sec/exhibit"),
                W("sec/htm_file"),
                W("equity/fundamental/management_discussion_analysis"),
                W("sec/section_markdown", wid="sec_risk_factors_sec_obb"),
                W("sec/section_markdown", wid="sec_segment_revenue_sec_obb"),
                W("sec/section_markdown", wid="sec_disclosures_sec_obb"),
                W("sec/section_markdown", wid="sec_legal_proceedings_sec_obb"),
                W("nasdaq/equity/filings_viewer"),
            ], w=40, h=18, first="sec_company_filings_sec_obb")],
        ], auto=["equity/fundamental/reported_financials"]),
    ], groups=[SYMBOL, REPORT], more=["equity/fundamental/*"],
      about={
          "Overview": P("shares 1, options 2, bonds 3 research", "One company at a glance: key figures, chart, what happened last, what comes next, and its peers."),
          "Price & Peers": P("shares 1", "How the share did against the market and against similar companies."),
          "Financials": P("shares 2 research income picture, shares 3, bonds 3 research", "What the company sold, earned, owns and owes, year by year."),
          "Segments": P("shares 2 research, shares 3", "Which products and regions the sales come from."),
          "Growth & Ratios": P("shares 2 research income, shares 3", "Growth, margins, returns and how expensive the share is against its past."),
          "Estimates": P("shares 2 research trade news, shares 3, options 2", "What analysts expect, how the last report compared, and the earnings call."),
          "Ownership & Insiders": P("shares 2 research, shares 3", "Who owns the company, and what its managers buy and sell."),
          "Shorts & Dark Pool": P("shares 2 trade, shares 3, options 3", "How many bet on a falling price, and trading away from the exchange.", where="us"),
          "Dividends & Events": P("shares 1", "Dividends paid, splits and what the company announced."),
          "Options": P("options 2", "All options on this share, and the volatility they imply."),
          "Filings & SEC Data": P("shares 2 research, shares 3, bonds 3 research", "The company's official reports to the SEC, in plain words, with a reader to search each text."),
      }),

    D("eq-screen", "Screeners & Movers", "equities", "Find stocks: screeners, daily movers, sectors and industries, relative rotation, symbol lookup.", [
        # layout review 1.3: today's movers (an 18-row strip) on top of the screeners, one tab instead of two
        T("Screener & Movers", rows=[MOVERS(18), [W("yfinance/screener_builder/view", 40, 30)], [W("equity/screener", 40, 20, provider="finviz")],
                                     [W("x:insider_buys", 40, 18, wid="x_insider_buys", title="Latest insider buys over $100k (Form 4, all companies)")]],
          auto=["re:equity/discovery/(?!filings|latest|gainers|losers|active).*", "equity/market_snapshots"]),
        T("Sectors & Industries", rows=[[X("perf_bars", 13, 18, preset="us_sectors"), X("board", 14, 18, preset="us_sectors"), X("board", 13, 18, preset="us_industries")]],
          auto=["yfinance/sectors/*", "yfinance/industry/*"]),
        T("Themes", rows=[[X("perf_bars", 13, 22, preset="themes", period="1M"), X("board", 27, 22, preset="themes")],
                          [X("board", 14, 24, preset="ai_complex"), X("board", 13, 24, preset="datacenter_power"), X("board", 13, 24, preset="private_markets")],
                          [C("hyperscalers", "capex", 14, 18, period="ttm"), C("hyperscalers", "debt", 13, 18), C("megacaps", "buybacks", 13, 18, period="ttm")],
                          [METRICS(HYPERSCALERS, "Valuation and margins: AI hyperscalers"), METRICS("NVDA,AVGO,AMD,MU,INTC,QCOM,TXN", "Valuation and margins: semiconductors")],
                          [X("board", 20, 18, preset="defense"), PERF("ITA,EUAD,XAR,SPY", "3Y", w=20, h=18, title="Normalized Performance: defense vs market")],     # defense spending: Government Finance; tech investment: U.S. Economy (layout review 2.5)
                          [X("board", 40, 18, preset="banks")]]),
        # lookups and the institutional / insider searches: reference tools, all on one tab
        T("Lookup & Reference", auto=[W("equity/search", params={"query": "apple"}), W("yfinance/search", params={"query": "apple"}), W("nasdaq/markets/quotes", params={"symbol": "AAPL,MSFT,NVDA,AMZN,GOOGL"}),
                                       "equity/ownership/form_13f", "sec/institutions_search", "equity/ownership/government_trades", "regulators/sec/institutions_search",
                                       "nasdaq/markets/status", W("sec/sic_search", params={"query": "software"}), "sec/symbol_map", "sec/cik_map", "yfinance/private_companies", "finra/equity/securities",
                                       "re:regulators/sec/(symbol_map|cik_map|sic_search)", "sec/schema_files", X("filer_13f", 40, 22)]),
    ], more=["equity/discovery/*", "equity/*"],
      about={
          "Screener & Movers": P("shares 2", "Today's biggest gains and losses, and a search for shares by figures you set."),
          "Sectors & Industries": P("shares 2, funds 3", "Which parts of the economy lead and lag on the stock market."),
          "Themes": P("shares 2 trade news picture, shares 3, funds 3", "Groups of shares by story, such as artificial intelligence or defense."),
          "Lookup & Reference": P("shares 3", "Find a company's ticker or number, and what large investors hold."),
      }),

    D("eq-canada", "Canada (TMX)", "equities", "Toronto Stock Exchange: company pages, fundamentals, screener, movers, insiders, short interest and news.", [
        T("Company", auto=["tmx/equity/asset_info/view", "tmx/equity/fundamental/*", "tmx/equity/filings_view", "tmx/equity/ownership/insider_transactions"]),
        # Fund Info describes an ETF: pinned to XIU, not the dashboard's stock picker (review A3: it ran on BCE)
        T("Market", auto=["tmx/equity/screener_builder/view", "tmx/markets/*", "tmx/equity/rankings", W("tmx/etf/fund_info/view", params={"symbol": "XIU"}, groups=[]), "tmx/index/document_view"]),
        # ranked news on the TMX ticker (RY -> RY.TO: Canadian press, TMX releases), the issuer's own releases beside it, other TMX feeds in a library
        T("News", rows=[[NEWS(24, 24, subject="symbol", listing="TO", title="Company news"), W("tmx/news/feed", 16, 24, title="Issuer releases (TMX)")],
                        [LIB("More TMX news feeds", ["tmx/news/market", "tmx/news/search", "tmx/news/blog"], 40, 20, first="tmx/news/market")]]),
    ], groups=[dict(SYMBOL, value="RY")], more=["tmx/equity/*", "tmx/etf/*", "tmx/index/*", "tmx/markets/*", "tmx/news/*"],
      about={
          "Company": P("shares 2", "One company listed in Canada: profile, figures and insiders.", where="canada"),
          "Market": P("shares 1", "The Toronto exchange today, with a screener.", where="canada"),
          "News": P("shares 2", "News and releases of companies listed in Canada.", where="canada"),
      }),

    D("eq-nordic", "Nordics (Nasdaq Nordic)", "equities", "Stockholm, Copenhagen, Helsinki and Iceland: screener, fundamentals, movers, bonds and news. Tickers look like VOLV B or NOVO B.", [
        # an index board first (Yahoo, keyless), then the exchange's own lists
        T("Market", rows=[[X("board", 16, 26, preset="nordics", groups=[]), PERF("^OMX,^OMXC25,^OMXH25,OBX.OL", "1Y", w=24, h=26, title="Normalized Performance: Nordic indices")]],
          auto=["nasdaq/nordic/movers", "nasdaq/nordic/screener", "nasdaq/nordic/news", "nasdaq/nordic/holidays", "nasdaq/nordic/trading_hours"]),
        T("Company", auto=["nasdaq/nordic/info", "nasdaq/nordic/fundamentals", "nasdaq/nordic/historical", "nasdaq/nordic/historical_trades", "nasdaq/nordic/dividends"]),
        # the exchange's reference lists (holidays, trading hours) close the Market tab; anything new from the exchange lands here
        T("Rates & Derivatives", auto=["nasdaq/nordic/bond_yields", "nasdaq/nordic/mortgage_rates", "nasdaq/nordic/index_factors", "nasdaq/nordic/derivatives_volume", "nasdaq/nordic/knocked_out",
                                       "nasdaq/nordic/*"]),
    ], groups=[dict(SYMBOL, value="VOLV B")],
      about={
          "Market": P("shares 1", "The exchanges of Stockholm, Copenhagen, Helsinki and Iceland today.", where="nordic"),
          "Company": P("shares 2", "One company listed in the Nordic countries.", where="nordic"),
          "Rates & Derivatives": P("bonds 2, shares 3, options 3", "Nordic bond and mortgage rates, and derivatives of the exchange.", where="nordic"),
      }),

    # ============================================================ INDICES / ETFs / FUNDS
    D("indices", "Indices", "funds", "Index levels, history, constituents, valuation multiples and volatility.", [
        T("World Indices", rows=[[X("board", 16, 26, preset="global_indices"), PERF("^GSPC,^STOXX50E,^FTSE,^N225,^HSI", "1Y", w=24, h=26, title="Normalized Performance: world indices")],
                                 [X("board", 20, 16, preset="us_equity"), X("perf_bars", 20, 16, preset="global_indices", period="YTD")]]),
        T("History & Constituents", rows=[[W("index/price/historical", 40, 20, chart=True, params={"symbol": "^GSPC"}, title="S&P 500 price history")]],
          auto=["index/price/historical", "index/snapshots", W("index/constituents", title="Index constituents (FTSE 100; Cboe Europe indices)"),
                W("index/sectors", title="Index sector weights (S&P/TSX)"), "index/available", "index/search", "cboe/index/documents_viewer"]),
        T("Valuation", rows=[[X("sp500_multiples", 40, 18)],
                             [PERF("RSP,SPY,QQQ,IWM", "3Y", w=22, h=18, title="Normalized Performance: equal weight vs cap weight"), X("board", 18, 18, preset="megacaps")]],
          auto=["economy/risk_premium"]),
        T("Volatility", rows=[[X("board", 16, 16, preset="volatility"), PERF("^VIX,^VVIX,^MOVE", "1Y", w=24, h=16, title="Normalized Performance: volatility indices")],
                              [W("derivatives/futures/curve", 20, 16, provider="cboe", params={"symbol": "VX"}, title="VIX futures curve", plot={"x": "expiration", "ys": ["price"], "split": "", "type": "line"}),
                               W("cboe/futures/settlement_prices", 20, 16)],
                              [X("vol_regime", 40, 18)]]),
    ], more=["index/*"],
      about={
          "World Indices": P("shares 1, funds 1, options 2", "How the stock markets of the world are doing."),
          "History & Constituents": P("shares 3, funds 3", "The long history of an index and what is in it."),
          "Valuation": P("shares 2 research picture, shares 3, funds 2", "How expensive the S&P 500 is against its own past."),
          "Volatility": P("options 1, shares 2 trade picture, shares 3", "How much movement the market expects: the VIX and its curve."),
      }),

    D("etfs", "ETFs & Mutual Funds", "funds", "ETF profiles, holdings, exposures and flows; mutual-fund analytics; fund regulatory filings.", [
        # holdings, sector and country weights take the source that covers the ETF (Yahoo/SEC for SPY, TMX for XIU.TO)
        T("ETF Profile", rows=[[W("etf/historical", 24, 18, chart=True, title="ETF price chart"), W("etf/info", 16, 18)],
                               [W("etf/holdings", 20, 14, provider="tmx"), W("etf/sectors", 20, 14, sort="weight:desc")],
                               [W("yfinance/funds/performance", 20, 14, title="ETF performance"), W("yfinance/funds/risk", 20, 14, title="ETF risk vs benchmark")],
                               [W("etf/historical", 24, 14, title="ETF price history"), W("etf/countries", 16, 14)]],
          auto=["etf/price_performance"]),
        T("ETF Search & Movers", rows=[[X("board", 24, 18, preset="major_etfs", title="Major ETFs (USD)"), X("perf_bars", 16, 18, preset="us_sectors", period="1D", title="Sector ETFs: 1D ranking")],
                                       [X("etf_search", 22, 16, title="Global ETF search"), W("etf/equity_exposure", 18, 16, params={"symbol": "AAPL"}, groups=[], title="ETF exposure by stock")]],
          auto=[W("etf/discovery/gainers", title="ETF movers (gainers, losers, most active)"), "etf/discovery/*", W("etf/search", provider="tmx", title="Canadian ETF search (TMX)")], groups=[]),
        T("Mutual Funds", rows=[[W("yfinance/funds/historical", 22, 18, title="Fund price chart", plot={"x": "date", "ys": ["close"], "split": "", "type": "line"}, view="chart"),
                                 W("yfinance/funds/info", 18, 18, title="Fund profile")],
                                [W("yfinance/funds/performance", 20, 14, title="Fund performance"), W("yfinance/funds/holdings", 20, 14, title="Top holdings")],
                                [W("yfinance/funds/allocation", 14, 14, title="Fund allocation"), W("yfinance/funds/risk", 13, 14, title="Risk vs benchmark"), W("yfinance/funds/ratings", 13, 14, title="Morningstar ratings")]],
          auto=["yfinance/funds/*"], groups=["Fund"]),
        T("Fund Filings (N-PORT)", rows=[[X("etf_overlap", 20, 18), W("sec/nport_fund_metrics", 20, 18, title="Fund performance & flows (N-PORT)")],
                                         [W("etf/nport_disclosure", 40, 18, title="Full portfolio holdings (N-PORT)", sort="weight:desc")]],
          groups=["Symbol"]),
    ], groups=[dict(SYMBOL, value="SPY"), {"name": "Fund", "paramName": "symbol", "value": "VFIAX"}], more=["etf/*"],
      about={
          "ETF Profile": P("funds 1", "One fund at a glance: what it holds, costs and returned."),
          "ETF Search & Movers": P("funds 1", "The large funds today, and a search for others."),
          "Mutual Funds": P("funds 2 research income, funds 3", "One mutual fund: returns, risk, rating and what it holds."),
          "Fund Filings (N-PORT)": P("funds 2 research income, funds 3", "How much two funds overlap, and every position a fund reports.", where="us"),
      }),
]
