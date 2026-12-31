from ..dsl import (
    W,
    ECON_CAL,
    EARN_CAL,
    M,
    X,
    NEWS,
    OVB,
    WATCH,
    T,
    D,
    P,
    SYMBOL,
    PERF,
)

DASHBOARDS = [
    # ============================================================ OVERVIEW
    D("markets", "Markets Summary", "overview", "Cross-asset overview: equities, index and Treasury futures, sectors, rates, credit, currencies, commodities, crypto and news on one screen.", [
        # layout review 2.1: glance cards only (the chart embed is the Chart tab, credit ETFs the Rates & Credit tab);
        # equities in the first column, everything cross-asset in the last, so no column runs past ~75 rows
        T("Overview", columns=[
            (12, [W("x:watchlist", h=16, groups=[], cols=["name", "currency", "price", "chg_pct", "ytd"]), OVB("us_equity", 15), OVB("us_sectors", 17), OVB("global_markets", 26)]),
            (16, [NEWS(h=20, subject="market", title="Top market news", groups=[], compact=True),
                  PERF("^GSPC,^NDX,^DJI,^RUT", h=20, title="Normalized Performance: U.S. indices"),
                  X("global_yields", h=17, countries="g10", title="Global Yields (G10)", cols=["country", "m3", "y2", "y10", "slope_2s10s", "policy"]),
                  OVB("crypto", 17)]),
            # index and Treasury futures on top: 1D is the move since the last settlement (Sunday evening: since Friday's close)
            (12, [OVB("futures_brief", 12), OVB("fx", 22), OVB("commodities", 30), X("style_box", h=10)]),
        ]),
        T("Chart", rows=[[W("yfinance/tv_widget/view", 28, 26), WATCH(12, 26)],
                         [X("chart", 28, 22, title="Compare chart",compare="^NDX,^RUT", view="pct", period="1Y", studies="ma50,ma200"), X("board", 12, 22, preset="megacaps")],
                         [X("board", 20, 18, preset="us_equity"), X("board", 20, 18, preset="global_indices")]]),
        # layout review 1.5 / 2.1: world indices, the sector ranking and volatility on the first screen; the movers trio lives in
        # Screeners & Movers, the theme ranking and table in Screeners > Themes
        T("Equities", rows=[[X("board", 15, 14, preset="global_indices"), X("perf_bars", 12, 14, preset="us_sectors", period="1M"), X("board", 13, 14, preset="volatility")],
                            [PERF("^GSPC,^STOXX50E,^N225,^HSI,EEM", w=20, h=12, title="Normalized Performance: world equities"),
                             X("heatmap", 20, 12, title="Market Heatmap")],
                            [X("perf_bars", 14, 12, preset="global_markets", period="1M"), X("perf_bars", 13, 12, preset="us_industries", period="1M"),
                             X("board", 13, 12, preset="us_factors")],          # one horizon per row (review G2)
                            [X("market_scatter", 40, 22, title="Market Scatter", groups=[])]]),
        # layout review 2.1: what moved in rates and credit; curves, policy-rate history and liquidity live in Rates & Curves
        T("Rates & Credit", rows=[[X("global_yields", 24, 20), X("policy_rates", 16, 20)],
                                  [X("board", 14, 18, preset="fixed_income"), M("credit_spreads", 13, 18), M("treasury_yields", 13, 18)],
                                  [X("cds_indices", 40, 14)]]),
        T("FX, Commodities & Crypto", rows=[[X("board", 20, 25, preset="fx", cols=["name", "pair_last", "chg_pct", "ytd"]),
                                             X("perf_bars", 20, 25, preset="fx", period="1M", title="Ranking: currencies vs USD")],
                                            [X("board", 15, 22, preset="commodities"), X("perf_bars", 12, 22, preset="commodities", period="1M"), PERF("CL=F,GC=F,HG=F,NG=F", "1Y", w=13, h=22, title="Normalized Performance: commodities")],
                                            [X("board", 20, 18, preset="crypto"), PERF("BTC-USD,ETH-USD,SOL-USD", "1Y", w=20, h=18, title="Normalized Performance: crypto")]]),
        # layout review 2.1: a glance; tanker transits and GPR by country live in Trade & Shipping and Economy by Country
        T("Risk & Geopolitics", columns=[
            (14, [X("board", h=30, preset="risk_monitor")]),
            (26, [M("gpr_daily", h=15, since="2019"), M("oil_volatility", h=15, since="2021")]),
        ], rows=[[X("chokepoint_monitor", 24, 16), M("policy_uncertainty", 16, 16, since="2019")],
                 [X("ofr_fsi", 40, 16)]]),
        # earnings and IPO calendars are one click away in Calendars & Events (layout review 1.1)
        T("News & Calendar", rows=[[NEWS(27, 22, subject="market", mode="monitor", title="Market Monitor", groups=[]), W("x:econ_calendar", 13, 22, title="Economic calendar", **ECON_CAL)]]),
    ], groups=[dict(SYMBOL, value="^GSPC")],
      about={
          "Overview": P("all 1", "What moved today in every market, on one page."),
          "Chart": P("all 2 trade", "A large price chart with drawing tools, beside your list."),
          "Equities": P("shares 2, funds 2, options 2", "World share indices, sectors and volatility today."),
          "Rates & Credit": P("bonds 1, economy 2", "Government yields, central bank rates and credit spreads at a glance."),
          "FX, Commodities & Crypto": P("fx 2, commodities 2, crypto 2", "Currencies, raw materials and coins at a glance."),
          "Risk & Geopolitics": P("all 2 picture, commodities 3, fx 3, politics 2", "How nervous markets are, and which political risks are rising."),
          "News & Calendar": P("all 2 news", "The latest headlines beside today's economic releases."),
      }),

    # layout review 1.1: a "what's coming" view for every user, not only equities (id kept: saved state is keyed by it)
    D("eq-calendar", "Calendars & Events", "overview", "The economic calendar, earnings, dividends, splits, IPOs and newly filed reports.", [
        T("Economic", rows=[[W("x:econ_calendar", 40, 24, title="Economic calendar", **ECON_CAL)]],
          auto=["federal_reserve/release_calendar", "usda/report_calendar"]),
        # the week ahead: earnings first (full width, by date), then dividends, splits and IPOs
        T("Corporate", rows=[[W("x:earnings_calendar", 40, 22, title="Earnings calendar", **EARN_CAL)]],
          auto=["equity/calendar/dividend", "equity/calendar/splits", "equity/calendar/ipo", "nasdaq/markets/upcoming", "equity/calendar/*",
                "equity/discovery/latest_financial_reports", "equity/discovery/filings", X("offerings", 40, 18)]),
    ],
      about={
          "Economic": P("all 1", "Which economic figures come out and when, with what is expected."),
          "Corporate": P("shares 1, options 1", "Which companies report next, and upcoming dividends, splits and listings."),
      }),
]
