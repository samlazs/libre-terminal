from ..dsl import (
    W,
    CURVE,
    M,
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
    # ============================================================ DERIVATIVES
    D("options", "Equity Options", "derivatives", "Option chains, volatility surfaces, smiles and term structure, and strategy pricing.", [
        # the chain with open interest and the term structure first; smile and surface on Volatility
        T("Chain", rows=[[W("derivatives/options/chains", 40, 22, provider="yfinance", groups=["Symbol"])], [W("cboe/options/stats", 20, 16), W("cboe/options/term_structure", 20, 16)]]),
        # Stage 3 10a: where dealer hedging concentrates, and today's realised and implied volatility against the past year
        T("Volatility", rows=[[X("gex_strike", 22, 16), X("vol_cone", 18, 16)]], auto=["cboe/options/smile", "cboe/options/surface"]),
        # one card per analysis; its source follows the ticker (Cboe for U.S. listings, TMX for .TO, Deribit for BTC/ETH).
        # The market-wide Intrinio scans need a paid key: last on the tab.
        T("Strategies", auto=["cboe/options/straddle", "cboe/options/strangle", "cboe/options/spreads", "cboe/options/payoff", "cboe/options/trade_optimizer",
                              "tmx/derivatives/options/covered_calls", W("derivatives/options/snapshots", groups=[]), W("derivatives/options/unusual", groups=[])]),
    ], groups=[dict(SYMBOL, value="AAPL")], more=["cboe/options/*", "derivatives/options/*"],
      about={
          "Chain": P("options 1", "All calls and puts on a share, by date and price."),
          "Volatility": P("options 2", "How volatile the share is expected to be, and where options pile up."),
          "Strategies": P("options 2", "What a combination of options costs and pays."),
      }),

    # Swaps (SDR) and FX derivatives live in Rates & Curves and Currencies; CDS index trades in Credit
    D("futures", "Futures & Positioning", "derivatives", "Front-month futures across equity indices, Treasuries, currencies, commodities and crypto; "
      "VIX and Fed funds curves; history, contract reference, and Commitments of Traders positioning.", [
        # cross-asset first: the 1D column is the move since the last settlement (Sunday evening: since Friday), the bars rank it
        T("Futures", columns=[
            (16, [X("board", h=32, preset="futures")]),
            (24, [X("perf_bars", h=14, preset="futures", period="1D", title="Ranking: futures moves"),
                  W("derivatives/futures/historical", None, 18, provider="yfinance", params={"symbol": "ES"}, title="Futures price history",
                    tparam={"param": "symbol", "labels": {"ES": "E-mini S&P 500", "NQ": "E-mini Nasdaq-100", "RTY": "E-mini Russell 2000", "ZN": "10-year T-note",
                                                          "ZB": "30-year T-bond", "6E": "Euro FX", "6J": "Japanese yen", "CL": "WTI crude", "GC": "Gold",
                                                          "BTC": "CME bitcoin"}})]),
        ], rows=[[W("derivatives/futures/curve", 14, 16, provider="cboe", params={"symbol": "VX"}, title="VIX futures curve (term structure)",
                    plot={"x": "expiration", "ys": ["price"], "split": "", "type": "line"}),
                  W("derivatives/futures/curve", 13, 16, provider="yfinance", params={"symbol": "ZQ"}, title="Fed funds futures: implied policy rate by month (%)",
                    plot={"x": "expiration", "ys": ["implied_rate"], "split": "", "type": "line"}, only=["yfinance"]),
                  CURVE("CL", "Crude oil futures curve (WTI)", 13, 16)]],
          auto=["cboe/futures/settlement_prices", "derivatives/futures/instruments", X("futures_term_structure", 40, 12)]),
        # the positioning index (spec score, zones) first; the raw report last. Commodity reports sit on Commodities, Energy, Agriculture.
        T("Positioning (COT)", rows=[[W("cftc/cot_index", 24, 18, title="COT positioning index (all markets)"), W("cftc/cot_movers", 16, 18)],
                                     [W("cftc/cot_search", 14, 16, params={"query": "S&P 500"}), W("cftc/cot", 26, 16, params={"code": "13874A"}, title="Commitments of Traders report",
                                                                                                                       tparam={"param": "code", "labels": {
                                                                                                                           "13874A": "13874A · E-mini S&P 500", "209742": "209742 · E-mini Nasdaq-100",
                                                                                                                           "043602": "043602 · 10-year T-note", "099741": "099741 · Euro FX",
                                                                                                                           "097741": "097741 · Japanese yen", "067651": "067651 · WTI crude"}})]],
          auto=[W("cftc/cot_positioning", plot={"x": "report_date", "ys": ["large_specs_net_pct_oi", "commercials_net_pct_oi", "small_specs_net_pct_oi"], "split": "", "type": "line"}),
                X("ust_leveraged_funds", 40, 16),            # backlog 7: leveraged funds net in Treasury futures (basis trade)
                X("tff_positions", 40, 26), X("cot_history", 40, 18, code="13874A")]),
    ], more=["derivatives/futures/*", "cftc/*"],
      about={
          "Futures": P("commodities 2, fx 2, options 2, bonds 3, shares 3 trade", "Prices for later delivery: indices, bonds, currencies and raw materials."),
          "Positioning (COT)": P("commodities 2, fx 2, bonds 3, options 3", "What funds and producers bet on, from the weekly U.S. report."),
      }),

    # ============================================================ FX
    D("fx", "Currencies", "fx", "Spot boards, currency strength, cross-rate matrix, policy-rate differentials, history, real effective rates, reserves, forwards, implied volatility and positioning.", [
        T("Board", columns=[
            (20, [X("board", h=26, preset="fx", cols=["name", "pair_last", "pair_pct", "usd_pct", "usd_ytd"]),
                  X("perf_bars", h=18, title="Ranking: currencies vs USD", preset="fx", period="1M")]),
            (20, [X("fx_moves", h=22, period="1D"), X("fx_trend", h=22, period="3M")]),
        ], rows=[[X("fx_matrix", 40, 14)],
                 [X("policy_rates", 18, 16, title="Policy rates and differential vs the Fed"), X("fx_rate_diff", 22, 16)],
                 [NEWS(40, 14, subject="eurusd", title="Currency news", groups=[])]]),
        T("History & Reference", rows=[[W("currency/price/historical", 26, 20, chart=True, params={"symbol": "EURUSD"}), M("dollar", 14, 20, since="2006")],
                                       [X("bis_eer", 20, 16), M("fx_reserves", 20, 16, since="2010")]],
          auto=["currency/reference_rates", "currency/snapshots", "currency/search"]),
        T("Forwards, Vol & Positioning", rows=[[W("cftc/cot_index", 40, 16, params={"asset_class": "currencies"}, title="Positioning: currencies (COT index, high = long the named currency)")]],
          auto=["cftc/fx_forward_curve", "cftc/fx_forward_points", "cftc/fx_implied_vol", "cftc/fx_forward_trades", "cftc/fx_option_trades",
                X("tff_positions", 40, 14, group="fx"), X("cot_history", 40, 18, code="099741"), X("fx_carry", 40, 14)]),
    ], more=["currency/*"],
      about={
          "Board": P("fx 1", "All major currencies today, and which are strong or weak."),
          "History & Reference": P("fx 2", "The long history of a currency pair and of the dollar."),
          "Forwards, Vol & Positioning": P("fx 2", "Forward rates, expected movement and how traders are positioned."),
      }),

    # ============================================================ COMMODITIES
    D("commodities", "Commodities", "commodities", "Futures boards, spot prices, curves, positioning and official outlooks.", [
        T("Board", rows=[[X("board", 16, 26, preset="commodities"), PERF("CL=F,BZ=F,NG=F,GC=F,HG=F", "1Y", w=24, h=26, title="Normalized Performance: key commodities")],
                         [X("perf_bars", 20, 20, preset="commodities", period="1M"), NEWS(20, 20, subject="gold", title="Commodity news", groups=[])]]),   # YTD bars: the 1M card's period chips
        T("Prices & Curves", rows=[[CURVE("CL", "Crude oil futures curve (WTI)"), CURVE("NG", "Natural gas futures curve (Henry Hub)")],
                                   [CURVE("GC", "Gold futures curve"), CURVE("HG", "Copper futures curve")],
                                   [X("futures_term_structure", 40, 12)], [W("commodity/price/spot", 40, 14)]]),      # crude spot, gas Europe vs U.S. and uranium are in Energy (layout review 2.5)
        T("Positioning", rows=[[W("cftc/cot_index", 24, 16, params={"asset_class": "hard_commodities"}, title="COT positioning index: energy and metals"),
                                 W("cftc/cot_movers", 16, 16, params={"asset_class": "hard_commodities"}, title="COT largest changes: energy and metals")],   # review F2/H3: was "all"
                               [W("cftc/cot_search", 14, 16, params={"query": "gold"}), W("cftc/cot", 26, 16, params={"code": "088691"}, title="Commitments of Traders report (gold)")]],
          auto=[X("disagg_positions", 40, 18), X("cot_history", 40, 18, code="088691")]),
    ], more=["commodity/*"],
      about={
          "Board": P("commodities 1", "Oil, gas, metals and crops today."),
          "Prices & Curves": P("commodities 2", "What later delivery costs: the curves of oil, gas, gold and more."),
          "Positioning": P("commodities 2 trade, commodities 3", "What funds and producers bet on in raw materials."),
      }),

    D("energy", "Energy", "commodities", "Oil, gas, power and uranium: prices, inventories against their seasonal range, refining margins, global supply and tanker flows, and outlooks. Chokepoints, shipping and geopolitical risk: Trade & Shipping and Economy by Country.", [
        T("Overview", columns=[
            (15, [X("board", h=32, preset="energy")]),
            (12, [M("oil_prices", h=16, since="2020"), M("crack_spreads", h=16, since="2022")]),
            (13, [M("gas_europe_us", h=16, since="2021"), M("chokepoint_tankers", h=16, since="2023")]),
        ], rows=[
            [M("crude_stocks_seasonal", 20, 16), M("natgas_storage_seasonal", 20, 16)],
            [M("oil_volatility", 14, 16, since="2021"), CURVE("CL", "Crude oil futures curve (WTI)", 13, 16),
             NEWS(13, 16, subject="crude", title="Oil news", groups=[])],
        ]),        # the gas curve stays on Natural Gas & LNG
        T("Oil", rows=[[M("oil_prices", 20, 16, since="2015"), M("brent_wti", 20, 16, since="2020")],
                       [M("crack_spreads", 14, 16, since="2021"), M("pump_prices", 13, 16, since="2020"), M("refinery_utilization", 13, 16)],
                       [M("crude_stocks", 14, 16, since="2015"), M("cushing_seasonal", 13, 16), M("us_oil_flows", 13, 16, since="2018")],
                       [M("gasoline_stocks_seasonal", 14, 16), M("distillate_stocks_seasonal", 13, 16), M("oil_demand", 13, 16, since="2018")],
                       [CURVE("CL", "Crude oil futures curve (WTI)", 20, 16),
                        W("cftc/cot", 20, 16, params={"code": "067651"}, title="Positioning: WTI crude (Commitments of Traders)")],
                       [W("commodity/petroleum_status_report", 40, 18, title="EIA Weekly Petroleum Status Report")]],
          auto=[X("disagg_positions", 40, 11, group="energy"), X("cot_history", 40, 18, code="067651"), X("oil_scorecard", 40, 10)]),
        T("Natural Gas & LNG", rows=[[M("gas_europe_us", 20, 16, since="2019"), M("natgas_storage_seasonal", 20, 16)],
                                     [M("lng_exports", 14, 16, since="2016"), M("gas_supply", 13, 16, since="2016"), M("natgas_price", 13, 16, since="2015")],
                                     [CURVE("NG", "Natural gas futures curve (Henry Hub)", 20, 16),
                                      W("cftc/cot", 20, 16, params={"code": "023651"}, title="Positioning: natural gas (Commitments of Traders)")]],
          auto=[X("cot_history", 40, 18, code="023651")]),
        T("Power & Uranium", rows=[[X("board", 14, 22, preset="datacenter_power"), M("electricity_prices", 13, 22, since="2015"), M("power_output", 13, 22, since="2015")],
                                   [M("construction", 20, 16, since="2015"), M("uranium", 20, 16, since="2022")],
                                   # review H3: the lower 48 as a whole, plotted; fuels by name (type_name), not EIA codes (BAT, COL)
                                   [W("eia/electricity_grid/demand", 20, 16, title="U.S. lower-48 demand, forecast and generation (hourly, MWh)", params={"respondent": "united_states_lower_48"},
                                      plot={"x": "date", "ys": ["value"], "split": "series_type_name", "type": "line"}),
                                    W("eia/electricity_grid/generation_by_fuel", 20, 16, title="U.S. lower-48 generation by fuel (hourly, MWh)", params={"respondent": "united_states_lower_48"},
                                      plot={"x": "date", "ys": ["value"], "split": "type_name", "type": "line"})],
                                   [W("eia/nuclear_outages/us_nuclear_outages", 20, 14, title="U.S. nuclear outages")]]),
        # oil supply only (layout review 2.4): chokepoints, Red Sea, shipping and freight, disruptions and GPR are in Trade & Shipping and
        # Economy by Country > Geopolitical Risk; the tanker transits stay (oil-specific)
        T("Global Supply & Flows", rows=[[M("oil_producers", 14, 16, since="2019"), M("world_oil_balance", 13, 16, since="2019"), M("chokepoint_tankers", 13, 16, since="2023")],
                                         [W("jodi/oil/production", 20, 16, title="Crude production by country (JODI)"), W("jodi/oil/exports", 20, 16, title="Crude exports by country (JODI)")]]),
        T("Outlooks & Reports", rows=[[M("oil_price_forecast", 14, 16, since="2022"), M("oecd_oil_stocks", 13, 16, since="2019"), M("gas_price_forecast", 13, 16, since="2022")]],
          auto=["commodity/short_term_energy_outlook", "eia/aeo", "eia/ieo", "eia/rss_feed", "federal_reserve/dallas/energy_survey", "federal_reserve/dallas/breakeven_prices",
                "re:federal_reserve/kc/.*energy.*"]),
        T("Data Library", rows=[[LIB("Petroleum (EIA)", ["eia/petroleum/*"], 20, 26, first="eia/petroleum/prices/weekly_retail_gasoline_and_diesel_prices"),
                                 LIB("Natural gas (EIA)", ["eia/natural_gas/*"], 20, 26, first="eia/natural_gas/storage/weekly_working_gas_in_underground_storage")],
                                [LIB("Electricity, grid and nuclear (EIA)", ["eia/electricity_grid/*", "eia/electricity/*", "eia/nuclear_outages/*", "eia/state_electricity_profiles/*"], 20, 26),
                                 LIB("Coal and biomass (EIA)", ["eia/coal/*", "eia/densified_biomass/*"], 20, 26)],
                                [LIB("World oil and gas statistics (JODI)", ["jodi/oil/*", "jodi/gas/*"], 20, 26),
                                 LIB("EIA overview, international and data browsers", ["eia/total_energy", "eia/international", "eia/seds", "eia/crude_oil_imports", "eia/*@Data Browsers", "eia/*@Reference"], 20, 26)]]),
    ], more=["eia/*", "jodi/*"],
      about={
          "Overview": P("commodities 1", "Oil, gas and fuel prices with U.S. stocks at a glance."),
          "Oil": P("commodities 2 trade research, commodities 3", "Oil prices, stocks against the usual season, and refining margins."),
          "Natural Gas & LNG": P("commodities 2 trade research, commodities 3", "Gas prices in the U.S. and Europe, storage and shipments."),
          "Power & Uranium": P("commodities 3", "Electricity prices and output, and the uranium market."),
          "Global Supply & Flows": P("commodities 3", "Who produces oil, and where the tankers go."),
          "Outlooks & Reports": P("commodities 3", "Official forecasts for oil and gas prices."),
          "Data Library": P("commodities 3", "Every energy series of the U.S. statistics office, to search."),
      }),
    D("agri", "Agriculture & Food", "commodities", "Grain, softs and livestock futures, positioning, world supply and demand (WASDE/PSD), and USDA and Federal Reserve farm data in library cards.", [
        T("Markets", rows=[[X("board", 16, 30, preset="agriculture"), PERF("ZC=F,ZW=F,ZS=F,KC=F,CC=F,LE=F", "1Y", w=24, h=30, title="Normalized Performance: corn, wheat, soybeans, coffee, cocoa, cattle")],
                           [CURVE("ZS", "Soybean futures curve", 20, 16),
                            CURVE("KC", "Coffee futures curve", 20, 16)],
                           [W("cftc/cot_index", 24, 16, params={"asset_class": "soft_commodities"}, title="COT positioning index: agriculture and softs"),
                            W("cftc/cot", 16, 16, params={"code": "002602"}, title="Commitments of Traders report (corn)")]],
          auto=[X("disagg_positions", 40, 11, group="agri"), X("cot_history", 40, 18, code="002602")]),
        T("Supply & Demand", auto=["commodity/psd_data", "commodity/psd_report", "usda/bell_report", "usda/report_calendar", "usda/publication_documents", "usda/ers_chart", "commodity/weather_bulletins_download",
                                  X("crop_stocks_use", 20, 22), X("crop_balances", 40, 16), X("food_price_index", 40, 17)]),
        # USDA ERS publishes ~60 similar datasets: one library card per topic instead of tabs of cards
        T("USDA Data Library", rows=[
            [LIB("Crops, oilseeds, sugar, bioenergy and fertilizer", ["re:usda/(wheat_data|rice_yearbook|feed_grains_database|oil_crops_yearbook|cotton_wool_and_textile_data|sugar_sweeteners_yearbook|fruit_and_tree_nuts_data|vegetables_and_pulses|season_average_price_forecasts|adoption_of_genetically_engineered_crops|us_bioenergy_statistics|fertilizer_use_and_price)"], 20, 26, first="usda/feed_grains_database"),
             LIB("Livestock, meat and dairy", ["re:usda/(livestock.*|dairy_data|milk_cost_of_production|meat_price_spreads)"], 20, 26)],
            [LIB("Agricultural trade and world markets", ["re:usda/(agricultural_trade.*|state_agricultural_trade|us_food_imports|international_.*|global_food_assessment|agricultural_exchange_rates)"], 20, 26),
             LIB("Food prices, spending and consumption", ["re:usda/(food_.*|price_spreads|fruit_and_vegetable_prices|purchase_to_plate|normalized_prices|cost_estimates_of_foodborne_illnesses|eating_and_health_module_atus|resource_requirements_of_food_demand|snap_policy_data_sets)"], 20, 26, first="usda/food_price_outlook")],
            [LIB("Farm income, costs, productivity and land", ["re:usda/(farm_.*|commodity_costs_and_returns|agricultural_productivity|agricultural_and_food_rd_expenditures|major_land_uses)"], 20, 26, first="usda/farm_income_and_wealth_statistics"),
             LIB("Rural economy and other USDA data", ["rest:usda/*"], 20, 26, first="usda/rural_urban_continuum_codes")],
            [LIB("Farm credit and farmland surveys (regional Feds)", ["re:federal_reserve/(kc/ag_.*|chicago/(ag_credit_conditions|farm_loan_rates|farmland_values)|dallas/agricultural_survey|minneapolis/.*ag.*)"], 40, 26)]]),
    ],
      about={
          "Markets": P("commodities 2", "Grain, coffee, cocoa and livestock prices."),
          "Supply & Demand": P("commodities 3", "World harvests and stocks by crop and country."),
          "USDA Data Library": P("commodities 3", "Every series of the U.S. farm statistics, to search."),
      }),

    # ============================================================ CRYPTO
    D("crypto", "Crypto", "crypto", "Coin boards and history, plus Deribit order books, options, funding and volatility.", [
        # coins, then funding and implied volatility (what a crypto desk reads next to price)
        T("Board", rows=[[X("board", 16, 20, preset="crypto"), PERF("BTC-USD,ETH-USD,SOL-USD,XRP-USD", "1Y", w=24, h=20, title="Normalized Performance: major coins")],
                         [W("crypto/price/historical", 24, 20, chart=True, params={"symbol": "BTCUSD"}, title="Bitcoin price chart"), NEWS(16, 20, subject="btc", title="Crypto news", groups=[])],
                         [X("crypto_vol", 20, 18), W("deribit/rates/funding_history", 20, 18, title="Perpetual Funding Rate (Deribit)", plot={"x": "date", "ys": ["funding_apr_8h"], "split": "symbol", "type": "line"})],
                         [W("deribit/volatility/index", 14, 16, title="Deribit volatility index (DVOL)", plot={"x": "date", "ys": ["close"], "split": "currency", "type": "line"}),
                          W("deribit/volatility/realized", 13, 16, title="Realized Volatility, Hourly (Deribit)", plot={"x": "date", "ys": ["volatility"], "split": "currency", "type": "line"}),
                          W("deribit/rates/apr_history", 13, 16, title="Coin Yield History (Deribit)", plot={"x": "date", "ys": ["apr"], "split": "currency", "type": "line"})]],
          auto=["deribit/volatility/*", "deribit/rates/*",
                X("tff_positions", 40, 9, group="crypto"),
                X("cot_history", 40, 18, code="133741"), X("crypto_perps", 40, 18), X("stablecoin_supply", 20, 18), X("onchain_history", 20, 18)]),     # review H4: DVOL against realised
        T("Market (Deribit)", auto=["deribit/market/ticker", "deribit/market/book_summary", "deribit/market/order_book", "deribit/market/trades",
                                    "deribit/market/block_rfq_trades",
                                    W("deribit/market/settlements", manual="Deribit disabled public settlement history by currency and instrument (13025). Retry if service resumes."),
                                    "deribit/market/*"]),
        T("Options (Deribit)", auto=["deribit/options/surface", "deribit/options/smile", "deribit/options/term_structure", "deribit/options/stats", "deribit/options/*"]),
        T("Indices & Reference", auto=["deribit/index/*", W("derivatives/futures/info", params={"symbol": "BTC-PERPETUAL"}, title="Perpetual contract details (BTC)"),
                                       W("crypto/search", params={"query": "bitcoin"}), "deribit/reference/*", X("onchain_metrics", 40, 18)]),
    ], more=["crypto/*", "deribit/*"],
      about={
          "Board": P("crypto 1", "The major coins today, their charts and news."),
          "Market (Deribit)": P("crypto 2", "Order books, trades and funding rates of coin futures."),
          "Options (Deribit)": P("crypto 3", "Options on coins, and the volatility they imply."),
          "Indices & Reference": P("crypto 3", "The index prices and contract terms behind coin derivatives."),
      }),
]
