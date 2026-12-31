from ..dsl import (
    W,
    LIB,
    X,
    NEWS,
    T,
    D,
    P,
    SYMBOL,
    PERF,
)

DASHBOARDS = [
    # ============================================================ NEWS & RESEARCH
    D("news", "News", "research", "Market, economy and company news; regional exchange feeds.", [
        # the morning screen: what matters now by theme beside the reader's own list; then everything newest first, and the official releases
        T("Markets", rows=[[NEWS(26, 36, subject="market", mode="themes", title="Today by theme", groups=[], compact=True),
                            NEWS(14, 36, subject="market", title="Top news", groups=[], compact=True, prefs={"list": True})],
                           [NEWS(26, 20, subject="market", mode="monitor", title="Market Monitor", groups=[], compact=True),
                            NEWS(14, 20, subject="market", mode="monitor", feeds="official", title="Official Releases", groups=[], compact=True)]]),
        # one company: its price with the days that had news, those days in figures, and the stories of the day picked in either
        T("Company", rows=[[X("news_price", 24, 22, title="Price & News Events"), NEWS(16, 22, subject="symbol", title="Company news", compact=True)],
                                      [X("news_days", 24, 34, title="Session Log: Moves, Filings & News"), LIB("Raw News Feeds", ["news/company", "news/rss", "yfinance/news"], 16, 34, first="news/company")]]),
        # the regional feeds (not linked to the Symbol); world news needs a paid FMP plan (last)
        T("Regions", rows=[[NEWS(20, 46, subject="market", mode="monitor", feeds="ea", title="Regional news monitor", groups=[]), W("nasdaq/nordic/news", 20, 46, groups=[])]],
          auto=["news/world"]),
    ], groups=[dict(SYMBOL, value="AAPL")], more=["news/*"],
      about={
          "Markets": P("all 1", "What matters today, by theme, with the latest headlines."),
          "Company": P("shares 1, options 2", "News of one company beside its share price."),
          "Regions": P("all 2 news picture", "News from exchanges and papers outside the U.S.", where="canada nordic euro world"),
      }),
    # SEC filings, plus the SEC's enforcement and adviser data (folded in from the former SEC & Regulation dashboard)
    D("filings", "SEC Filings & Enforcement", "research", "Search and read SEC filings (full text, EDGAR, viewer, sections), enforcement actions and investment advisers.", [
        T("Search & Read", rows=[
            [W("sec/company_filings", 20, 14),
             W("sec/full_text_search", 20, 14, params={"query": "artificial intelligence"}, title='Full-text search: "artificial intelligence"')],
            [W("sec/latest_financial_reports", 20, 14), W("sec/filing_headers", 20, 14)],
            [W("sec/filing_viewer_app", 40, 24)],
            [W("sec/exhibit", 20, 16), W("sec/htm_file", 20, 16)],
        ], auto=[W("sec/section_markdown", 40, 16, wid="sec_disclosures_sec_obb"), "https://www.sec.gov/edgar/search/", X("late_filings", 40, 16), X("deals_activism", 40, 18)]),
        T("Enforcement & Advisers", auto=["sec/rss_litigation", "regulators/sec/rss_litigation", "sec/adviser_*"], groups=[]),
    ], groups=[SYMBOL], more=["sec/*", "regulators/*"],
      about={
          "Search & Read": P("shares 3 research, bonds 3 research", "Search every report to the SEC by its words, and read it here.", where="us"),
          "Enforcement & Advisers": P("politics 3, shares 3 data", "Whom the SEC took to court, and a register of advisers.", where="us"),
      }),
    D("factors", "Factors & Styles", "funds",          # review G2: beside indices and ETFs, not under News & Research
        "Live factor, style and rotation views, plus Fama-French factor and portfolio returns.", [
        T("Live", rows=[[X("board", 16, 22, preset="us_factors"), X("perf_bars", 14, 22, preset="us_factors", period="YTD"), X("style_box", 10, 11)],
                        [PERF("MTUM,QUAL,USMV,VLUE,IWM,SPY", "1Y", w=20, h=22, title="Normalized Performance: factor ETFs vs S&P 500"), W("yfinance/rrg/view", 20, 22)],
                        # Stage 3 3a: how the main assets move together, and their risk over the same window (the former Correlation & Risk tab)
                        [X("correlation", 20, 18), W("x:risk_stats", 20, 18, wid="x_risk_stats")]]),
        T("Fama-French", auto=["famafrench/factors", "famafrench/us_portfolio_returns", "famafrench/*", X("factor_exposures", 40, 15), X("factor_history", 40, 20)]),
    ],
      about={
          "Live": P("shares 2 picture, shares 3, funds 3", "Which styles lead today: cheap, fast-growing, small or steady shares."),
          "Fama-French": P("shares 3, funds 3", "A century of returns by style, from the well-known research data."),
      }),
]
