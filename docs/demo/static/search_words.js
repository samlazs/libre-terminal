/*
 * The words people type, and what they mean here: topics, what a card shows in everyday words, what one can ask about a
 * company or a country, countries, actions. Hand-kept; search.js reads it. A place is written "dashboard/tab#card", where
 * card is the widget id plus its preset ("x_macro|charge_offs"); test_search.py fails when a place no longer exists.
 */
(function (T) {
  "use strict";
  var W = T.searchWords = {};

  /* Words that are also tickers but nearly always mean the topic: these alone come before the ticker ($GOLD is the stock). */
  W.market = "gold corn cash move job oil".split(" ");

  /* Topics: [title, words, places in order]. */
  W.topics = [
    ["Crude oil", "oil|crude|crude oil|petroleum|oil price|oil prices|crude oil price|crude prices|price of oil", ["d:energy/oil", "d:commodities/prices-curves"]],
    ["Gold and precious metals", "gold|gold price|gold prices|precious metals|price of gold", ["d:commodities/prices-curves", "d:commodities/positioning"]],
    ["Silver, copper and other metals", "silver|copper|metals|silver price|copper price|industrial metals", ["d:commodities/prices-curves", "d:commodities/board"]],
    ["Corn and grains", "corn|wheat|soybean|grain|corn price|wheat price|soybean price|crop prices", ["d:agri/markets", "d:agri/supply-demand"]],
    ["Coffee, cocoa, sugar and livestock", "coffee|cocoa|sugar|cotton|cattle|hog|softs|livestock", ["d:agri/markets", "d:commodities/board"]],
    ["Money markets and cash rates", "cash|money market|money market rates|cash rates|overnight rates|repo|repo rates|t bill rates", ["d:rates/money-markets", "d:rates/policy-expectations"]],
    ["Market risk monitor", "move|risk monitor|market risk|risk off", ["d:markets/risk-geopolitics", "d:indices/volatility"]],
    ["Jobs and unemployment", "job|jobs|employment|payroll|nfp|nonfarm payrolls|labor market|labour market|jobs report", ["d:macro-us/jobs", "d:macro-country/snapshot"]],
    ["Unemployment rate", "unemployment|unemployment rate|jobless rate|us unemployment", ["d:macro-us/jobs", "d:macro-country/snapshot"]],
    ["Inflation", "inflation|cpi|consumer prices|core cpi|pce|core inflation|cost of living|price inflation", ["d:macro-us/inflation", "d:macro-country/snapshot"]],
    ["Economic growth", "gdp|economic growth|economy|gdp growth|recession|recession risk", ["d:macro-us/overview", "d:macro-us/growth-activity", "d:macro-country/snapshot"]],
    ["Yield curves", "yield curve|global yields|government bond yields|sovereign yields|bond yields|world yields", ["d:rates/global", "d:rates/united-states", "d:rates/by-country"]],
    ["U.S. Treasuries", "treasury|us treasury|treasury yields|us yields|treasury curve|treasury bonds|us rates|us bonds", ["d:rates/united-states", "d:rates/global"]],
    ["Fed policy path", "fed|fed cuts|fed hikes|rate cuts|rate hikes|fed rate cuts|rate expectations|fed expectations|fed path|next fed meeting|fed meeting|fomc|fed funds futures|policy expectations|dot plot|when will the fed cut", ["d:rates/policy-expectations", "d:rates/money-markets"]],
    ["Central banks", "central bank|central bank rates|policy rates|interest rates|key rates|boj|bank of japan|boe|bank of england|snb|pboc|riksbank", ["d:rates/global#x_policy_rates", "d:rates/global"]],
    ["Euro-area rates", "ecb|euro area rates|euro rates|eurozone rates|ecb rate|ecb policy rate|euribor", ["d:rates/euro-area", "d:explorers/ecb"]],
    ["Swaps", "swap|swap rates|ois|interest rate swaps", ["d:rates/swaps-ois"]],
    ["TIPS and real yields", "tips|tips yields|inflation linked bonds", ["d:rates/united-states#x_tips_curve", "d:macro-us/inflation#x_macro|breakevens"]],
    ["Credit spreads", "credit spread|spreads|oas|corporate spreads|bond spreads|credit risk", ["d:credit/spreads"]],
    ["High-yield credit", "high yield|high yield spreads|junk bonds|junk|hy spreads|hy|junk bond spreads", ["d:credit/spreads#x_macro|hy_by_rating", "d:credit/spreads"]],
    ["Investment-grade credit", "investment grade|ig spreads|investment grade spreads|ig credit", ["d:credit/spreads#x_macro|ig_by_rating", "d:credit/spreads"]],
    ["Private credit", "private credit|bdc|direct lending|private debt|business development companies|private credit marks", ["d:credit/private-credit-loans#x_bdc_soi", "d:credit/private-credit-loans"]],
    ["Structured credit", "clo|abs|mbs|securitization|asset backed securities|mortgage backed securities|securitised products", ["d:credit/structured-credit"]],
    ["Corporate bonds", "corporate bonds|bond prices|bond search|bond lookup|find a bond|company bonds", ["d:credit/bond-lookup-trace", "d:credit/corporate-debt"]],
    ["Banks", "bank|banks|banking|banking sector|bank health", ["d:banking/credit-quality", "d:banking/bank-lookup"]],
    ["Options", "options|option|option chain|options chain|calls and puts", ["d:options/chain", "d:options/volatility"]],
    ["Volatility", "volatility|vol|implied volatility|market volatility", ["d:indices/volatility", "d:options/volatility"]],
    ["Futures", "futures|futures prices|futures board", ["d:futures/futures"]],
    ["Futures positioning (COT)", "positioning|commitment of traders|commitments of traders|cot report|futures positioning|speculative positioning|hedge fund positioning", ["d:futures/positioning-cot"]],
    ["Currencies", "currency|fx|forex|exchange rate|foreign exchange|dollar|us dollar", ["d:fx/board", "d:fx/history-reference"]],
    ["Crypto", "crypto|cryptocurrency|coins|crypto prices|digital assets", ["d:crypto/board"]],
    ["Natural gas", "natural gas|gas|lng|natgas|gas prices europe|natural gas price", ["d:energy/natural-gas-lng"]],
    ["Power and uranium", "power|electricity|uranium|nuclear|power grid|uranium stocks|nuclear stocks|power demand", ["d:energy/power-uranium"]],
    ["Oil inventories", "oil inventories|crude inventories|oil stocks|crude stocks|oil storage|eia inventories|petroleum status|weekly oil data", ["d:energy/oil#x_macro|crude_stocks", "d:energy/oil"]],
    ["Oil supply", "opec|oil supply|oil production|global oil supply|world oil supply", ["d:energy/global-supply-flows"]],
    ["Shipping chokepoints", "hormuz|strait of hormuz|red sea|suez|suez canal|panama canal|bab el mandeb|taiwan strait|chokepoint|shipping lanes|shipping", ["d:trade/chokepoints#x_chokepoints", "d:trade/chokepoints"]],
    ["Freight and shipping", "freight|freight rates|shipping rates|baltic dry|baltic dry index|shipping stocks|shipping costs|container rates", ["d:trade/chokepoints"]],
    ["Index members", "index members|constituents|index constituents|index weights", ["d:indices/history-constituents"]],
    ["Tariffs and trade", "tariff|trade war|customs|duties|imports|exports|trade", ["d:trade/trade-flows-tariffs"]],
    ["Ports", "port|ports|port traffic|container ports", ["d:trade/ports-trade-volumes"]],
    ["Housing and consumers", "housing|housing market|consumer|consumers|real estate market", ["d:macro-us/consumers-housing"]],
    ["U.S. public debt", "debt|us debt|national debt|public debt|government debt|debt ceiling", ["d:govfin/debt-cash", "d:macro-country/snapshot#x_imf_fiscal|debt"]],
    ["Treasury auctions", "auction|auctions|treasury auctions|bond auctions|auction results", ["d:govfin/auctions"]],
    ["Bills in Congress", "congress|bills|legislation|new laws|bills in congress", ["d:congress/legislation", "d:congress/this-week"]],
    ["Federal contracts", "federal contracts|government contracts|federal spending|government spending|defense contracts|pentagon contracts", ["d:spending/awards-agencies#x_spending_new", "d:spending/awards-agencies"]],
    ["Market news", "news|market news|headlines|top news|breaking news|latest news|financial news", ["d:news/markets", "d:news/company"]],
    ["World stock markets", "stock market|stock markets|world markets|global markets|global stocks|world indices|equities|stocks|indices", ["d:indices/world-indices", "d:markets/equities"]],
    ["U.S. sectors", "sector|sectors|sector performance|industries|tech stocks|technology stocks|energy stocks|health care stocks|utility stocks|consumer stocks", ["d:eq-screen/sectors-industries"]],
    ["Movers and screener", "movers|gainers|losers|top gainers|top losers|biggest movers|market movers|most active|screener|stock screener|find stocks|screen stocks", ["d:eq-screen/screener-movers"]],
    ["Themes", "themes|ai stocks|artificial intelligence|artificial intelligence stocks|thematic|investment themes|semiconductor|semiconductor stocks|chip stocks|chips|bank stocks|defense stocks|data center stocks|hyperscaler", ["d:eq-screen/themes"]],
    ["Economic calendar", "calendar|economic calendar|data releases|macro calendar|economic releases|release calendar", ["d:eq-calendar/economic"]],
    ["Earnings calendar", "earnings calendar|earnings this week|who reports this week|upcoming earnings|earnings dates|reporting this week", ["d:eq-calendar/corporate#x_earnings_calendar", "d:eq-calendar/corporate"]],
    ["ETFs", "etf|etfs|funds|exchange traded funds", ["d:etfs/etf-profile", "d:etfs/etf-search-movers"]],
    ["Mutual funds", "mutual fund|mutual funds", ["d:etfs/mutual-funds"]],
    ["S&P 500 valuation", "market valuation|sp500 pe|s and p 500 pe|sp 500 pe|cape|cape ratio|shiller pe|is the market expensive|sp500 valuation", ["d:indices/valuation#x_sp500_multiples", "d:indices/valuation"]],
    ["Factors and styles", "factors|momentum|value vs growth|growth vs value|style|factor returns", ["d:factors/live"]],
    ["Geopolitical risk", "geopolitics|geopolitical risk|war|war risk|geopolitical tension", ["d:macro-country/geopolitical-risk", "d:markets/risk-geopolitics"]],
    ["Business surveys", "pmi|ism|manufacturing survey|business survey|empire state", ["d:macro-us/business-surveys"]],
    ["SEC filings", "sec|filings|sec filings|edgar|10 k|10 q", ["d:filings/search-read"]],
    ["Watchlist", "watchlist|my watchlist|my stocks|my list", ["d:markets/overview#x_watchlist"]],
    ["Data status", "data status|what is broken|source status|missing keys|is a source down", ["d:explorers/data-status#x_data_status"]],
    ["FRED series", "fred|fred series|fred search", ["d:explorers/fred-bls"]]
  ];

  /* What a card shows, in the words of someone who does not know its name. Applies wherever the card is placed. */
  W.means = {
    "x_macro|charge_offs": "bank losses|loan losses|bad loans|write offs|charge offs|losses on loans|loans written off",
    "x_macro|problem_loans": "non performing loans|npl|noncurrent loans|troubled loans",
    "x_macro|delinquencies": "late payments|missed payments|credit card delinquencies|people behind on loans|loan defaults|default rates",
    "ny_household_debt_federal_reserve_obb": "household debt|auto loan delinquencies|student loan delinquencies",
    "x_bank_failures": "failed banks|bank collapses|bank closures|banks that failed",
    "x_bank_stress_board": "unrealized losses|unrealised losses at banks|weak banks|bank stress|banks at risk",
    "x_bank_ndfi_leaders": "banks exposed to private credit|bank lending to private credit",
    "x_ndfi_loans": "shadow bank lending|loans to private credit funds",
    "x_sofr_spreads": "funding stress|sofr vs iorb|sofr against iorb|sofr iorb|repo stress|repo market stress|money market stress",
    "x_fed_operations": "reverse repo|rrp|standing repo facility|overnight reverse repo",
    "x_macro|curve_spreads": "2s10s|10s2s|yield curve inversion|inverted yield curve|curve slope|10 year minus 2 year|2 year 10 year spread|curve steepening",
    "x_macro|treasury_yields": "treasury yields history|us 10 year yield history",
    "x_macro|breakevens": "inflation expectations|expected inflation|breakeven inflation",
    "x_macro|real_yields": "real yield|real yields|real rates|10 year real yield",
    "x_macro|cb_balance_sheets": "central bank balance sheets|ecb balance sheet|boj balance sheet",
    "x_macro|fed_balance_sheet": "fed balance sheet|quantitative tightening|qt|quantitative easing|qe|fed assets",
    "x_macro|fed_liquidity": "liquidity|dollar liquidity|bank reserves|net liquidity|fed liquidity",
    "x_macro|money_supply": "m2|money supply|money printing",
    "x_macro|euro_spreads": "btp bund spread|italy germany spread|bund spread|italian spread|peripheral spreads",
    "x_macro|mortgage_basis": "mortgage spread|mortgage rate vs treasury",
    "x_macro|lending_standards": "banks tightening|credit tightening|lending standards|harder to get a loan",
    "x_macro|consumer_sentiment": "consumer confidence|michigan sentiment|consumer mood",
    "x_macro|consumer_health": "savings rate|household savings|household finances",
    "x_macro|retail_sales": "consumer spending|shopping|retail spending",
    "x_macro|home_prices": "case shiller|house prices|home price growth|property prices",
    "x_macro|housing_activity": "housing starts|building permits|new home construction",
    "x_macro|mortgage_rates": "30 year mortgage|mortgage rate|cost of a mortgage",
    "x_macro|cre_prices": "commercial real estate|office prices|commercial property prices|cre",
    "x_macro|unemployment": "jobless rate history",
    "x_macro|jobless_claims": "initial claims|layoffs|new claims for unemployment|people losing their jobs",
    "x_macro|job_openings": "jolts|job vacancies|open jobs",
    "x_macro|wage_tracker": "wages|wage growth|pay growth|salaries",
    "x_macro|gdpnow": "gdp nowcast|gdp forecast|growth nowcast|atlanta fed gdp",
    "x_macro|industry": "factory output|industrial output",
    "x_macro|corporate_profits": "company profits|us profits|profits of us companies",
    "x_macro|policy_uncertainty": "policy uncertainty|economic uncertainty",
    "x_macro|tech_investment": "ai capex|tech capex|spending on data centers and software",
    "x_macro|construction": "data center construction|factory construction|construction spending",
    "x_macro|crack_spreads": "refining margins|refinery profits|crack spread|refiner margins",
    "x_macro|brent_wti": "brent wti spread|brent vs wti|brent minus wti",
    "x_macro|oil_demand": "gasoline demand|fuel demand|oil consumption",
    "x_macro|oil_producers": "opec production|who produces oil|oil output by country|biggest oil producers",
    "x_macro|world_oil_balance": "oil surplus|oil glut|oil deficit|oil market balance",
    "x_macro|pump_prices": "gasoline price|gas price|gas prices|price at the pump|diesel price|petrol price",
    "x_macro|refinery_utilization": "refinery runs|refinery capacity",
    "x_macro|crude_stocks": "crude inventories history",
    "x_macro|crude_stocks_seasonal": "crude oil stocks 5 year|crude stocks 5 year range|oil inventories vs normal|crude inventories vs 5 year average",
    "x_macro|cushing_seasonal": "cushing|cushing storage",
    "x_macro|gasoline_stocks_seasonal": "gasoline inventories|gasoline stocks",
    "x_macro|distillate_stocks_seasonal": "diesel inventories|distillate stocks",
    "x_macro|natgas_storage_seasonal": "gas storage|natural gas storage|gas inventories",
    "x_macro|natgas_price": "henry hub price",
    "x_macro|lng_exports": "gas exports|us lng exports",
    "x_macro|gas_europe_us": "european gas price|gas price in europe|ttf vs henry hub",
    "x_macro|electricity_prices": "power prices|electricity bill|electricity price",
    "x_macro|uranium": "uranium price",
    "x_macro|red_sea_diversion": "ships avoiding the red sea|cape of good hope|suez vs cape|ships going around africa",
    "x_macro|chokepoint_tankers": "tankers through hormuz|tanker traffic|oil tankers|tanker transits",
    "x_macro|gpr_daily": "geopolitical risk index",
    "x_macro|federal_deficit": "budget deficit|us deficit|interest on the debt|deficit",
    "x_macro|federal_debt": "us debt to gdp|federal debt history",
    "x_macro|federal_interest_tariffs": "tariff revenue vs interest|interest payments on the debt",
    "x_customs_duties": "tariff revenue|customs revenue|tariff income",
    "x_macro|dollar": "dollar index|broad dollar|dollar strength",
    "x_macro|trade_balance": "trade deficit|us trade deficit",
    "x_macro|fx_reserves": "currency reserves|foreign reserves",
    "x_macro|defense_spending": "military spending|defense budget",
    "x_macro|financial_conditions": "financial conditions|how tight is money",
    "x_macro|distressed_spreads": "ccc spreads|distressed debt|distressed credit",
    "x_macro|corporate_debt": "how much do companies owe|company debt",
    "x_macro|corporate_yields": "corporate bond yields|aaa yield|baa yield",
    "x_macro|sticky_cpi": "sticky inflation|flexible inflation",
    "x_macro|global_activity": "global growth|world activity index|kilian index",
    "x_mct_inflation": "underlying inflation|trend inflation|persistent inflation",
    "x_debt_maturity_wall": "maturity wall|debt coming due|refinancing wall|when does the debt mature",
    "x_treasury_maturity_wall": "treasury maturity wall|treasury debt coming due|when us debt matures",
    "x_auction_stress": "weak auctions|auction tails|auction demand|bid to cover",
    "x_tic_foreign_holders": "who owns treasuries|who holds us debt|who owns us debt|china treasury holdings|foreign holders|japan treasury holdings|foreign buying of treasuries",
    "x_ust_leveraged_funds": "basis trade|treasury basis trade|hedge funds short treasuries",
    "x_gex_strike": "gamma|gex|gamma exposure|dealer gamma|options gamma exposure",
    "x_vol_cone": "volatility cone|realized volatility|historical volatility",
    "x_vol_regime": "vix term structure|volatility regime|contango in vix",
    "x_ofr_fsi": "financial stress|financial stress index|stress index",
    "x_credit_cycle": "excess bond premium|credit cycle|gilchrist zakrajsek",
    "x_cds_indices": "cdx|itraxx|credit default swaps|cds spreads",
    "x_policy_path": "how many cuts are priced in|priced in cuts|market implied fed path",
    "atlanta_taylor_rule_federal_reserve_obb": "taylor rule",
    "atlanta_market_probability_federal_reserve_obb": "probability of a rate cut|odds of a rate cut|rate cut odds",
    "kc_natural_rate_federal_reserve_obb": "neutral rate|r star|natural rate of interest",
    "sf_term_premium_federal_reserve_obb": "term premium",
    "fixedincome_rate_effr_forecast_fred_obb": "fed dots|fomc projections",
    "cleveland_inflation_nowcast_federal_reserve_obb": "inflation nowcast|cpi forecast|next cpi",
    "x_fx_carry": "carry trade|fx carry",
    "x_fx_matrix": "cross rates|currency matrix",
    "x_fx_moves": "strongest currency|currency strength|weakest currency",
    "x_heatmap": "heatmap|heat map|market map|map of the market",
    "x_market_scatter": "scatter plot of stocks|compare stocks on two measures",
    "x_holders_13f": "13f holders|13f history|which funds hold it",
    "x_insider_buys": "insider buying|insiders buying|insider purchases|ceo buying stock",
    "x_deals_activism": "activist investors|takeovers|mergers|m and a|deals|activists",
    "x_late_filings": "late filers|companies that missed their filing",
    "x_offerings": "share sales|new stock offerings|dilution offerings|secondary offerings",
    "x_filer_13f": "what does buffett own|berkshire portfolio|hedge fund holdings|manager holdings|fund manager portfolio",
    "x_stablecoin_supply": "stablecoins|usdt supply|usdc supply|tether supply",
    "x_crypto_perps": "crypto funding rates|funding rate|perpetuals",
    "x_onchain_history": "active addresses|bitcoin network",
    "x_food_price_index": "food prices|world food prices|fao index",
    "x_crop_stocks_use": "stocks to use|grain stocks",
    "x_crop_balances": "wasde|world crop supply",
    "x_bis_global_liquidity": "offshore dollars|global liquidity|eurodollar",
    "x_bis_credit_cycle": "credit to gdp|property cycle|credit gap",
    "x_country_monitor": "compare countries|countries side by side",
    "x_gpr_table": "risk by country",
    "x_etf_overlap": "etf overlap|do my etfs hold the same stocks",
    "x_futures_term_structure": "contango|backwardation|commodity curves|roll yield",
    "x_mbs_pricer": "mortgage bond pricer",
    "x_abs_pipeline": "new abs deals|securitization pipeline",
    "x_congress_votes": "how did congress vote|roll call",
    "yfinance_private_companies_obb": "private company valuations|unicorns",
    "yfinance_rrg_obb": "relative rotation"
  };

  /* What one can ask about a company: words -> place. "fund" and "market" say where the same question goes for an ETF or for an index, currency, future or coin. */
  W.company = [
    ["price|chart|quote|stock price|share price|price chart|stock chart|performance|stock|shares|price history", "d:eq-company/price-peers#x_chart|pct", { fund: "d:etfs/etf-profile#etf_historical_yfinance_obb_chart", market: "d:markets/chart#x_chart|pct" }],
    ["peers|competitors|comps|comparables|rivals|comparable companies", "d:eq-company/price-peers#x_comps"],
    ["risk|beta|volatility vs peers", "d:eq-company/price-peers#x_peer_risk", { fund: "d:etfs/etf-profile#yfinance_funds_risk_yfinance_obb" }],
    ["overview|profile|about|summary|company|snapshot", "d:eq-company/overview#x_snapshot", { fund: "d:etfs/etf-profile#etf_info_yfinance_obb" }],
    ["news|headlines|latest news", "d:news/company#x_news|symbol", { fund: "d:news/company#x_news|symbol" }],
    ["income statement|revenue|revenues|sales|profit|margins|margin|net income|p and l|financials|statements|financial statements|gross margin|operating income|ebitda", "d:eq-company/financials#x_financials"],
    ["balance sheet|assets|liabilities|cash|net debt|equity|cash and debt", "d:eq-company/financials#x_financials_balance"],
    ["cash flow|free cash flow|fcf|capex|capital spending|cash flow statement", "d:eq-company/financials#x_financials_cash"],
    ["segments|segment|revenue by segment|business lines|kpis|kpi|revenue by region|geographic revenue|divisions", "d:eq-company/segments#x_segments"],
    ["valuation|pe|p e|multiple|multiples|pe ratio|valuation bands|ev ebitda|price to earnings|is it expensive", "d:eq-company/growth-ratios#x_valuation_bands"],
    ["ratios|financial ratios", "d:eq-company/growth-ratios#x_ratios"],
    ["roe|roic|return on equity|return on capital|dupont", "d:eq-company/growth-ratios#x_roic_dupont"],
    ["buyback|buybacks|share repurchases|dilution|share count|capital allocation|shares outstanding", "d:eq-company/growth-ratios#x_capital_alloc"],
    ["market cap|market value|market capitalization", "d:eq-company/growth-ratios#equity_historical_market_cap_yfinance_obb"],
    ["growth", "d:eq-company/growth-ratios"],
    ["earnings|eps|results|quarterly results|earnings report|beat|earnings surprise", "d:eq-company/estimates#x_earnings"],
    ["earnings release|press release", "d:eq-company/estimates#x_earnings_release"],
    ["estimates|consensus|forecast|forecasts|guidance|outlook|revisions", "d:eq-company/estimates#x_consensus"],
    ["transcript|call|earnings call|conference call|call transcript|earnings transcript|earnings call transcript|prepared remarks|q and a|what did management say", "d:eq-company/estimates#x_earnings_transcript"],
    ["analyst|analysts|price target|target|target price|rating|ratings|upgrades|downgrades|recommendation|price targets", "d:eq-company/estimates#equity_estimates_price_target_yfinance_obb"],
    ["holders|ownership|shareholders|owners|who owns it|institutional holders|top holders", "d:eq-company/ownership-insiders#x_top_holders"],
    ["13f|13f holders|13f history|institutional ownership history", "d:eq-company/ownership-insiders#x_holders_13f"],
    ["insider|insiders|insider trades|insider selling|insider buying|form 4|insider transactions", "d:eq-company/ownership-insiders#x_insider_trades"],
    ["management|executives|ceo|officers|board", "d:eq-company/ownership-insiders#equity_fundamental_management_yfinance_obb"],
    ["executive pay|ceo pay|compensation|executive compensation", "d:eq-company/ownership-insiders#sec_executive_compensation_sec_obb"],
    ["activist|13d|13g|5 percent holders", "d:eq-company/ownership-insiders#x_schedule_13d"],
    ["short interest|shorts|short sellers|days to cover|how shorted", "d:eq-company/shorts-dark-pool#x_short_interest_chart"],
    ["short volume", "d:eq-company/shorts-dark-pool#x_short_volume"],
    ["dark pool|dark pools|off exchange|ats volume", "d:eq-company/shorts-dark-pool#x_darkpool_ats"],
    ["ftd|fails to deliver", "d:eq-company/shorts-dark-pool#x_sec_ftd"],
    ["dividend|dividends|dividend history|yield|dividend yield|payout|ex dividend", "d:eq-company/dividends-events#equity_fundamental_dividends_yfinance_obb"],
    ["split|splits|stock split", "d:eq-company/dividends-events#equity_fundamental_historical_splits_yfinance_obb"],
    ["8 k|8k|key developments|events", "d:eq-company/dividends-events#x_key_developments"],
    ["next earnings|earnings date|calendar", "d:eq-company/dividends-events#yfinance_company_calendar_yfinance_obb"],
    ["filing|filings|sec filings|10 k|10 q|10k|10q|annual report", "d:eq-company/filings-sec-data#sec_company_filings_sec_obb"],
    ["risk factors", "d:eq-company/filings-sec-data#lib|sec_risk_factors_sec_obb"],
    ["mdna|md and a|management discussion", "d:eq-company/filings-sec-data#equity_fundamental_management_discussion_analysis_sec_obb"],
    ["options|option chain|calls|puts|option prices|options chain", "d:options/chain#derivatives_options_chains_yfinance_obb", { fund: "d:options/chain#derivatives_options_chains_yfinance_obb" }],
    ["gamma|gex|gamma exposure", "d:options/volatility#x_gex_strike", { fund: "d:options/volatility#x_gex_strike" }],
    ["volatility|implied volatility|iv|vol|smile|skew", "d:options/volatility#cboe_options_smile_custom_obb", { fund: "d:options/volatility#cboe_options_smile_custom_obb" }],
    ["bonds|bond|corporate bonds|bond prices|trace|debt", "d:credit/bond-lookup-trace#x_bond_lookup"],
    ["maturity wall|debt maturity wall|debt maturities|maturities|debt maturity", "d:credit/bond-lookup-trace#x_debt_maturity_wall"],
    ["bank ratios|ubpr|capital ratio|cet1|bank quality|charge offs|loan losses", "d:banking/bank-lookup#x_bank_quality"],
    ["holdings|constituents|what is in it|top holdings", null, { fund: "d:etfs/etf-profile#etf_holdings_tmx_obb" }],
    ["sectors|sector weights", null, { fund: "d:etfs/etf-profile#etf_sectors_tmx_obb" }],
    ["expense ratio|fee|fees|cost|aum", null, { fund: "d:etfs/etf-profile#etf_info_yfinance_obb" }]
  ];

  /* What one can ask about a country. */
  W.country = [
    ["inflation|cpi|consumer prices|prices", "d:macro-country/snapshot#economy_cpi_oecd_obb"],
    ["gdp|growth|economic growth|recession", "d:macro-country/snapshot#economy_gdp_real_oecd_obb"],
    ["economy|snapshot|overview|macro", "d:macro-country/snapshot"],
    ["unemployment|unemployment rate|jobs|labor market|labour market", "d:macro-country/snapshot#economy_unemployment_oecd_obb"],
    ["rates|interest rates|interest rate|short rates", "d:macro-country/snapshot#economy_interest_rates_oecd_obb"],
    ["policy rate|central bank|central bank rate|rate cuts|rate hikes", "d:rates/by-country#x_policy_rate_history"],
    ["yield curve|curve|bond yields|yields|bonds|government bonds|sovereign yields", "d:rates/by-country#x_yield_curves"],
    ["10 year yield|10 year|long rates|10y", "d:rates/by-country#x_rate_history"],
    ["house prices|home prices|housing|property prices", "d:macro-country/snapshot#economy_house_price_index_oecd_obb"],
    ["debt|government debt|public debt|debt to gdp|fiscal", "d:macro-country/snapshot#x_imf_fiscal|debt"],
    ["deficit|budget|budget deficit|budget balance|surplus", "d:macro-country/snapshot#x_imf_fiscal|balance"],
    ["credit|credit cycle|credit to gdp", "d:macro-country/snapshot#x_bis_credit_cycle|gap"],
    ["leading indicator|cli", "d:macro-country/snapshot#economy_composite_leading_indicator_oecd_obb"],
    ["share prices|stock market|stocks", "d:macro-country/snapshot#economy_share_price_index_oecd_obb"],
    ["trade|exports|imports|trade partners|trading partners", "d:macro-country/external-accounts#economy_direction_of_trade_imf_obb"],
    ["news|headlines", "d:macro-country/country-monitor#x_news|country"]
  ];

  /* Country: key the cards use, ISO code of its yields, names and adjectives. */
  W.countries = [
    "united_states|US|United States|us|usa|america|american|united states of america", "euro_area|EU|Euro area|eurozone|euro zone|eu|europe|european union", "germany|DE|Germany|german|deutschland",
    "united_kingdom|UK|United Kingdom|uk|britain|great britain|british|england|gb", "japan|JP|Japan|japanese", "canada|CA|Canada|canadian", "france|FR|France|french", "italy|IT|Italy|italian",
    "spain|ES|Spain|spanish", "netherlands|NL|Netherlands|dutch|holland", "belgium||Belgium|belgian", "austria||Austria|austrian", "portugal||Portugal|portuguese", "ireland||Ireland|irish", "greece||Greece|greek",
    "finland||Finland|finnish", "sweden|SE|Sweden|swedish", "norway|NO|Norway|norwegian", "denmark||Denmark|danish", "switzerland|CH|Switzerland|swiss", "poland||Poland|polish", "czech_republic||Czechia|czech republic|czech",
    "hungary||Hungary|hungarian", "australia|AU|Australia|australian", "new_zealand|NZ|New Zealand|nz", "south_korea|KR|South Korea|korea|korean", "china|CN|China|chinese", "singapore|SG|Singapore",
    "india||India|indian", "brazil|BR|Brazil|brazilian", "mexico||Mexico|mexican", "chile||Chile|chilean", "colombia||Colombia|colombian", "israel||Israel|israeli", "south_africa||South Africa|south african",
    "turkey||Türkiye|turkey|turkish", "indonesia||Indonesia|indonesian", "russia||Russia|russian", "saudi_arabia||Saudi Arabia|saudi", "argentina||Argentina|argentine|argentinian", "taiwan||Taiwan|taiwanese",
    "thailand||Thailand|thai", "malaysia||Malaysia|malaysian", "philippines||Philippines|philippine", "hong_kong||Hong Kong", "peru||Peru|peruvian", "romania||Romania|romanian", "bulgaria||Bulgaria|bulgarian",
    "croatia||Croatia|croatian", "iceland||Iceland|icelandic", "luxembourg||Luxembourg", "estonia||Estonia|estonian", "latvia||Latvia|latvian", "lithuania||Lithuania|lithuanian", "slovenia||Slovenia|slovenian",
    "slovakia||Slovakia|slovak", "united_arab_emirates||United Arab Emirates|uae|emirates"
  ];

  /* The same country under the names the sources use (the page's cards translate them the same way). */
  W.countryNames = { south_korea: ["korea"], turkey: ["turkiye"], czech_republic: ["czechia"], slovakia: ["slovak_republic"], euro_area: ["euro_area_20_countries", "euro_area_19_countries", "euro_area20", "ea20"], united_states: ["united_states_of_america"] };

  /* Actions: [id, title, where it lives in the page, words, needs a second Enter]. */
  W.actions = [
    ["pages", "Choose which pages you see", "Sidebar › Choose", "my pages|choose pages|hide pages|show pages|start|first steps|setup|who am i|simplify|customize"],
    ["all-pages", "Show every page", "Sidebar › Show all", "show all|show everything|all pages|all dashboards|unhide"],
    ["restart", "Restart data services", "Sidebar › Restart", "restart|restart services|restart data|reload services|fix charts not loading", true],
    ["stop", "Stop Libre Terminal", "Sidebar › Stop", "stop|quit|exit|close terminal|shut down|shutdown", true],
    ["new-dashboard", "Create a new dashboard", "Sidebar › My dashboards", "new dashboard|create dashboard|add dashboard|new desk|my own dashboard"],
    ["add-widget", "Add a widget to this tab", "Top bar › Add widget", "add widget|add card|widget library|new card|add a chart"],
    ["refresh", "Refresh this tab", "Top bar › Refresh", "refresh|reload|refresh tab|update data"],
    ["export", "Export layouts to a file", "Settings › Data", "export|export dashboard|export dashboards|export layout|export layouts|save layout|backup|back up"],
    ["import", "Import layouts from a file", "Settings › Data", "import|import dashboard|import dashboards|import layout|import layouts|restore layout|load layout"],
    ["keys", "Settings: keys (EIA, BLS, FRED, Congress.gov)", "Settings › Keys", "add key|api key|api keys|keys|add keys|settings|preferences|setup keys|key settings"],
    ["key-eia", "Add a free EIA key", "Settings › Keys", "eia key|add eia key|energy key"],
    ["key-bls", "Add a free BLS key", "Settings › Keys", "bls key|add bls key"],
    ["key-fred", "Add a free FRED key", "Settings › Keys", "fred key|add fred key"],
    ["ai-settings", "Settings: AI connection", "Settings › AI", "ai settings|ai connection|connect ai|ai provider|ai key"],
    ["ai-chat", "Open AI Chat", "Top bar › AI Chat", "ai chat|ask ai|open ai chat"],
    ["chat", "Open Libre Chat", "Top bar › Chat", "libre chat|community|community chat|chat room"],
    ["data", "Back up, restore, services", "Settings › Data", "backup data|private backup|restore backup|restore saved work|undo import"],
    ["report", "Report a wrong number or a fault", "Settings › Help", "report|report bug|wrong number|report a wrong number|bug|feedback"],
    ["help", "Shortcut keys and help", "Settings › Help", "help|guide|quick guide|shortcuts|keyboard shortcuts|keyboard|hotkeys|how to"]
  ];

  /* Ordinary words that are also tickers, or that begin many company names: with another word after them the phrase is meant. */
  W.plain = ("a all am an and any are as at be big by can car cash cat city coal compare cost data day deal do driver dollar down eat edit east eu fast fed find flow for free fun fund futures gain gas go gold good global grid growth has he high home hope "
    + "i if in income index inflation insider into is it job jobs key land law life line list live long loan love low main man many market me mind money move my net new news next nice no now of oil old on one open option or out over own pay peak plan play post power price pure "
    + "rate raw real rent risk roof run safe sale save sea see sell short show silver site size so star stock sun swap tax team time to top trade trend tree true uk up us use value via vs wall war was water we wealth well west what when who why will with work world yield you "
    + "american united national first general international capital financial trust bank banks credit energy real estate treasury bond bonds corn crude copper wheat sugar corporate government central company consumer country currency commodity crypto dividend debt earnings economic equity federal private public sector "
    + "cboe nasdaq cme ice moody moodys morningstar msci block target gap square match unity visual global european africa asia pacific atlantic china japan canada india korea mexico brazil germany france israel").split(" ");

  /* Finance terms and abbreviations that are also tickers or begin company names, and have no page of their own: a ticker spelled like one waits for the reader. */
  W.terms = ("adr ads aca agi agm alpha apr apy arbitrage arr aum auto bear bid bbb boom bps bust bull bullion bund buy buyer seller trader investor cagr call carry cd cdo ccc cef cfd churn cio clearing coin collar commodity contract core coupon cusip custody cycle dcf default delta dip dma drip "
    + "duration ebit ebitda epu esg escrow etn euro exit fairness factor fee fico fiduciary fintech float forward franc gamma gilt gig halal hedge heloc hft hold hour index insurance insurer ira iron irr isin issue junk laddering lease lend lender lending leverage libor lien limit lion liquid litigation loan loss lot ltv "
    + "macro margin mega merger micro mid mill mine mining mlp momentum moat mortgage muni nav nim noi note npv ntm oas occ offer ore otc par payment peg penny pip pipe pivot pnl pool portfolio position pound premium prime principal profit put quant quote rally ratio rebate recovery refi rebound reit repo reserve return rho rich ride roa roce roe roi roic "
    + "rotation rule safety scalp scan score screen sector security senior service settle sga ship skew small solar space spac spot spread squeeze steel sterling strike strong style surge swing tail tank tax tech term theta thrift tick tier till travel treasury ttm turn turnover underwriter unit upside var vega venture vest volume warrant wash whale whip wind yen yoy ytd ytm yuan zero").split(" ");

  /* Everyday words that are tickers of listed companies or funds. In small letters they wait for the reader, in capitals they are the ticker. */
  W.common = ("act ago aim air amp ant apt arm ash atom aura ball band bar bark beam beat beep bird bit bolt boot bot box brag cake calm camp cane caps care cars cask cast cent chef chow cold con cook cop cub cube cue cull curb dare dash deck "
    + "deft dole dorm drug earn ears echo eco egg ego elf ever eye fact fate feed fit five fix flex fly foil form four fox frog fury fuse game gel gift glad glue golf grow gut guts hawk help here hit hive holo hood host hum hut icon inn "
    + "jack jets keel kids lad lake lark lens less lime link lode loop luck lung mama mane maps mars mask mass mat math max maze med mesh miss mist mob morn moss nano neon newt nine odd opal oust owl pack pal park path pen pets pew pine "
    + "plow plug plus poet pole pony prim prop pump purr quad race rail rain rare rave reed ref rely rig rime riot rite road rock root rum sail seat seed self shoe shoo shop shot shy silo skin sky slab snap snow soar son song soul "
    + "sand stag stem step stew stub swag swim tags tap task ten tile tip tops tour trip tusk twin vet watt wave way wing wink wolf wrap zip zone").split(" ");

  /* Words that begin or stand in many titles and name none of them. */
  W.vague = "average weekly monthly daily annual quarterly total new number level levels change changes rate rates index percent share type all other median real nominal net gross top main selected series summary detail details key".split(" ");

  /* A title with one of these is about what is expected, or about a distance between two figures: it comes after the figure itself unless the reader asks for it. */
  W.ahead = "projection projections forecast forecasts outlook nowcast expected expectations estimate estimates prediction minus versus vs less spread gap".split(" ");

  /* Words that carry no meaning of their own in a question: dropped when the whole phrase names nothing. */
  W.filler = ("chart charts graph graphs plot plots card cards widget table tables page tab dashboard show shows showing shown that which with the a an of for in on at to from by and is are was be do does did how much many me my i you want need find see look looking where what who when "
    + "latest current today now please give get about data number numbers figure figures history over time per versus vs against between it its there any some all there's whats").split(" ");

  /* Codes that are ordinary words: after a word of W.plain they do not make a command ("gold etf", "corporate debt", "oil news"). */
  W.wordCodes = "NEWS VOL CHART DEBT SHORT BANK HOLD CAL COMP OPT SEC DEV OWN ETF TRACE INS".split(" ");
})(window.T = window.T || {});
