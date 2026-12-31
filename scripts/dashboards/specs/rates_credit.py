from ..dsl import (
    W,
    M,
    C,
    LIB,
    METRICS,
    X,
    T,
    D,
    P,
    COUNTRY,
    PERF,
)

DASHBOARDS = [
    # ============================================================ RATES & CREDIT
    D("rates", "Rates & Curves", "rates", "Government yield curves by country, policy rates, money markets, swaps and policy expectations.", [
        T("Global", rows=[[X("global_yields", 24, 22), X("yield_curves", 16, 22)],
                          [X("policy_rates", 14, 20), X("policy_rate_history", 13, 20), X("rates_by_country", 13, 20)],
                          [X("curve_butterflies", 18, 14), X("curve_carry", 22, 14)], [X("curve_rv_history", 40, 18)]], groups=[]),
        T("By Country", rows=[[X("yield_curves", 24, 20, compare="1M,1Y", title="Yield curve: now and earlier"), X("yield_curve_table", 16, 20)],
                              [W("x:policy_rate_history", 20, 16, params={"start": "2005"}, compact=True, title="Policy rate history"), X("rate_history", 20, 16, duration="long", title="10-Year Yield History")],
                              [X("rate_history", 20, 14, duration="short", title="3-Month Rate History (monthly)"),
                               X("cpi_history", 20, 14, start="2015", title="Consumer Prices (year over year, IMF)")]], groups=["Country"]),
        T("United States", rows=[[W("fixedincome/government/yield_curve", 22, 18, chart=True, provider="federal_reserve"), W("fixedincome/government/treasury_rates", 18, 18)],
                                 [M("treasury_yields", 14, 16), M("curve_spreads", 13, 16), M("real_yields", 13, 16)],
                                 [X("board", 20, 14, preset="us_rates"), W("fixedincome/government/tips_yields", 20, 14)]],
          # auctions live once, in Government Finance > Auctions
          auto=["fixedincome/government/treasury_prices", "fixedincome/government/svensson_yield_curve",
                *(W(f"fixedincome/spreads/{s}", w, 16, params={"start_date": "2015-01-01"}, plot={"x": "date", "ys": ["rate"], "split": "", "type": "line"})
                  for s, w in (("tcm", 14), ("tcm_effr", 13), ("treasury_effr", 13))), "fixedincome/spreads/*",
                X("tff_positions", 40, 14, group="rates"), X("tips_curve", 40, 18)], groups=[]),
        T("Euro Area", rows=[[W("fixedincome/government/yield_curve", 22, 18, chart=True, provider="ecb"), W("ecb/key_interest_rates", 18, 18)],
                             [X("rate_history", 20, 18, country="germany,france,italy,spain", duration="long", start="2015", title="Euro-area 10-year yields", groups=[]),
                              M("euro_spreads", 20, 18, since="2015")]],
          auto=["fixedincome/rate/estr", "fixedincome/rate/ecb", W("ecb/mfi_interest_rates", params={"symbol": "household_loans_for_house_purchase"})], groups=[]),
        # SOFR and fed funds as cards; every other money-market and policy rate in one library card
        # backlog 7: funding stress (SOFR tail over IORB, percentile width) and repo by segment (OFR), after the existing cards (ids kept)
        T("Money Markets", rows=[[M("policy_corridor", 20, 16, since="2022"), M("fed_liquidity", 20, 16)], [M("fed_balance_sheet", 13, 16), M("cb_balance_sheets", 14, 16, since="2019"), M("money_supply", 13, 16)],
                                 [W("fixedincome/rate/sofr", 13, 18), W("fixedincome/rate/effr", 13, 18),
                                  LIB("Money-market and policy rates", ["fixedincome/rate/*"], 14, 18, first="fixedincome/rate/iorb")]],
          auto=["fixedincome/corporate/commercial_paper", W("federal_reserve/money_market_funds", title="Money market fund holdings (USD)"),
                X("sofr_spreads", 20, 16), X("ofr_repo", 20, 16), "economy/money_measures", X("fed_operations", 40, 16)], groups=[]),      # Money Measures: from Money & Banking (layout review 2.3)
        # review G2: the curves open as curves (rate in percent by tenor in years), not as dense tables
        T("Swaps & OIS", auto=[W("cftc/ois_curve", plot={"x": "tenor_years", "ys": ["rate"], "split": "", "type": "line"}),
                               W("cftc/ois_forward_curve", plot={"x": "start_years", "ys": ["forward_rate"], "split": "", "type": "line"}), "cftc/ois_curve_history", W("cftc/ois_policy_path", sort="start_date:asc"), "cftc/swap_summary", "cftc/swap_valuation", "cftc/swap_trades", "cftc/historical_fixings"], groups=[]),
        # WIRP: the OIS-implied policy path first (keyless, CFTC swap reports), then market inflation and curve shape
        # HANDOFF P3-3: six central banks, today vs 1W / 1M ago, BIS policy rate as anchor (terminal/policy_path.py)
        # owner 2026-11-19: the FOMC documents (statements, minutes, projections, newest first) beside the market-implied path
        T("Policy Expectations", rows=[[X("policy_path", 22, 18), X("policy_path_table", 18, 18)],
                                        [W("federal_reserve/fomc_documents_download", 40, 26, title="FOMC documents: statements, minutes, projections (newest first)")],
                                        [W("federal_reserve/sf/term_premium", 20, 16, params={"start_date": "2015-01-01"}, title="10-year yield, expected short rate and term premium (SF Fed model, %)",
                                           plot={"x": "date", "ys": ["yield_zero_coupon", "expected_short_rate", "term_premium"], "split": "", "type": "line"}),
                                         W("federal_reserve/sf/proxy_funds_rate", 20, 16, params={"start_date": "2015-01-01"}, title="Proxy funds rate vs effective fed funds (SF Fed, %)",
                                           plot={"x": "date", "ys": ["proxy_funds_rate", "effective_funds_rate"], "split": "", "type": "line"})]],
          auto=["federal_reserve/atlanta/market_probability", "federal_reserve/atlanta/taylor_rule",
                                        "federal_reserve/sf/short_rate_path", "federal_reserve/kc/natural_rate", "federal_reserve/kc/policy_rate_uncertainty",
                                        "fixedincome/rate/effr_forecast"], groups=[]),
    ], groups=[COUNTRY], more=["fixedincome/government/*", "fixedincome/rate/*"],
      about={
          "Global": P("bonds 1, fx 2, economy 2, shares 3 research", "What governments pay to borrow, country beside country."),
          "By Country": P("bonds 2, economy 2", "One country's yields now and earlier, with its central bank rate and prices."),
          "United States": P("bonds 1, economy 3", "U.S. Treasury yields and what they say about inflation.", where="us"),
          "Euro Area": P("bonds 1, economy 2", "Euro-area yields, the ECB's rates and the gaps between countries.", where="euro"),
          "Money Markets": P("bonds 2, economy 3", "Overnight rates, the Fed's balance sheet and cash in the system.", where="us"),
          "Swaps & OIS": P("bonds 3", "Swap rates and what trades in them."),
          "Policy Expectations": P("bonds 2, fx 2, economy 2", "Which rate moves markets expect from central banks."),
      }),

    D("credit", "Credit", "rates", "Credit spreads by rating and region, sovereign spreads, private credit and loans, corporate debt, bank lending, stress, CDS index trades and bond lookup.", [
        # Spreads first: ICE BofA option-adjusted spreads (FRED) by rating and region, CDS indices, then the credit ETFs (layout review 1.5)
        T("Spreads", groups=[], rows=[[M("credit_spreads", 14, 16, since="2019"), M("ig_by_rating", 13, 16, since="2023"), M("hy_by_rating", 13, 16, since="2023")],
                           [X("cds_indices", 20, 15), X("cds_history", 20, 15)],
                           [M("credit_regions", 20, 18, since="2023"), X("credit_cycle", 20, 18)],
                           [X("board", 14, 18, preset="fixed_income"), PERF("LQD,HYG,EMB,BKLN,TLT", "1Y", w=26, h=18, title="Normalized Performance: credit vs Treasuries")],
                           [W("fixedincome/bond_indices", 20, 14), W("fixedincome/mortgage_indices", 20, 14)],
                           [W("cftc/cds_index_trades", 40, 14)]]),
        T("Private Credit & Loans", groups=[], rows=[[X("board", 15, 26, preset="private_markets"), PERF("BIZD,BKLN,JAAA,HYG,PSP", "3Y", w=25, h=26, title="Normalized Performance: BDCs, loans, CLOs, high yield, listed PE")],
                                          [C("alt_managers", "revenue", 20, 18, period="annual"), METRICS("ARCC,OBDC,BXSL,FSK,MAIN,GBDC", "Valuation and yield: BDCs", 20, 18)],      # bank lending: Money & Banking > Loans & Deposits (layout review 2.3)
                                          [METRICS("BX,KKR,APO,ARES,OWL,CG", "Valuation and margins: alternative managers", 20, 16), M("distressed_spreads", 20, 16)],
                                          [X("ndfi_loans", 40, 16)],       # backlog 7: bank loans to nonbank lenders, level and YoY
                                          [X("bank_ndfi_leaders", 40, 18)],
                                          [X("bdc_soi", 40, 20)]]),     # structured credit: the banks behind those loans (FDIC)
        # structured credit: who holds it, dealer inventories, survey and spread gauges, the new-issue pipeline and a pool pricer
        T("Structured Credit", groups=[], rows=[[X("credit_holders", 22, 18), X("dealer_securitized", 18, 18)],
                                     [M("mortgage_basis", 14, 16, since="2015"), M("scoos_structured_demand", 13, 16), M("scoos_structured_liquidity", 13, 16)],
                                     [X("abs_pipeline", 24, 18), X("mbs_pricer", 16, 18)],
                                     [X("dealer_transactions", 40, 16)]]),
        T("Corporate Debt", groups=[], rows=[[M("corporate_yields", 14, 18), M("corporate_debt", 13, 18, since="2000"), C("hyperscalers", "debt", 13, 18)],
                                  [C("megacaps", "interest_expense", 14, 16, period="annual"), W("fixedincome/corporate/hqm", 13, 16, plot={"x": "maturity", "ys": ["rate"], "split": "", "type": "line"}),
                                   W("fixedincome/corporate/spot_rates", 13, 16)]]),     # HQM and spot rates from Spreads; buybacks: Screeners > Themes; profits: U.S. Economy (layout review 2.5)
        # financial stress on one tab: charts first, the source tables in two library cards
        # bank lending, lending standards and delinquencies are Money & Banking's; this tab is the stress side (layout review 2.3)
        T("Lending & Stress", groups=[], rows=[[M("financial_conditions", 20, 16), W("federal_reserve/ny/corporate_bond_distress", 20, 16, params={"start_date": "2000-01-01"}, title="Corporate bond distress index (NY Fed; 0-1, percentile of history)",
                                                                         plot={"x": "date", "ys": ["market", "investment_grade", "high_yield"], "split": "", "type": "line"})],
                                    [LIB("Bank lending surveys and conditions", ["economy/survey/sloos", "federal_reserve/ny/consumer_credit_access", "federal_reserve/dallas/banking_conditions",
                                                                                  "ecb/mfi_interest_rates"], 20, 22),
                                     LIB("Financial stress indices (regional Feds)", ["federal_reserve/kc/financial_stress_index", "federal_reserve/chicago/financial_conditions",
                                                                                       "federal_reserve/cleveland/systemic_risk", "federal_reserve/ny/corporate_bond_distress",
                                                                                       "federal_reserve/kc/risk_index", "federal_reserve/stl/national_index"], 20, 22)],
                                    [M("scoos_dealer_terms", 40, 16)]]),       # structured credit: dealer financing terms to nonbanks (SCOOS)
        # HANDOFF P3-1: company -> FINRA issuer name, filtered and typed (terminal/bonds.py); the raw TRACE card stays last
        # Issuer drives the table and the curve together; clicking a CUSIP (table row or curve point) sets Bond, which drives
        # the trade history; a new issuer clears Bond so the history never shows the previous issuer's bond
        T("Bond Lookup (TRACE)", rows=[[X("bond_lookup", 24, 18, groups=["Issuer"]), X("bond_curve", 16, 18, groups=["Issuer"])],
                                       [X("bond_pricer", 20, 16, groups=["Bond"]), X("debt_maturity_wall", 20, 16, groups=["Issuer"])]], cols=1, h=18, auto=[
            W("finra/fixedincome/bond_historical", groups=["Bond"], plot={"x": "date", "ys": ["price"], "split": "", "type": "line"}, sort="date:desc", title="Bond price history (TRACE, the bond clicked above)"),
            W("fixedincome/corporate/bond_prices", provider="finra", only=["finra"], groups=[], params={"issuer_name": "APPLE INC", "limit": 1000}, title="TRACE bond prices (raw, by issuer name)"),
            W("finra/fixedincome/bonds", groups=[], manual="The full FINRA bond list is about 150 MB (300,000 bonds) and cannot be filtered. Use the issuer filter in the card above, or load everything:")],
          groups=["Issuer", "Bond"]),
    ], groups=[{"name": "Issuer", "paramName": "company", "value": "AAPL"},
               {"name": "Bond", "paramName": "cusip", "value": None, "resetWith": "Issuer",
                "prompt": "Click a CUSIP in the bonds table, or a point on the issuer yield curve, to load that bond's trade history."}],
       more=["fixedincome/*", "finra/fixedincome/*"],
      about={
          "Spreads": P("bonds 2, shares 3 research", "How much more companies pay to borrow than governments."),
          "Private Credit & Loans": P("bonds 3", "Lending outside banks and the bond market, through listed funds.", where="us"),
          "Structured Credit": P("bonds 3", "Loans packed into securities: who holds and deals them.", where="us"),
          "Corporate Debt": P("bonds 2, shares 3 research", "How much companies owe, and what they pay on it.", where="us"),
          "Lending & Stress": P("bonds 2 picture, bonds 3, economy 3", "Whether money is getting tight: financial conditions, defaults, stress.", where="us"),
          "Bond Lookup (TRACE)": P("bonds 3, shares 3 research", "Every traded bond of one company, with prices and dates it falls due.", where="us"),
      }),

    # layout review 2.6 (option B): stays with rates (auctions, TGA and dealers are rates-desk data); the two descriptions point to each other
    D("govfin", "Government Finance", "rates", "U.S. public debt and deficit, the Treasury's daily cash position, auctions, the Fed's holdings and primary dealers. "
      "Where federal money goes (agencies, awards, recipients): Federal Spending.", [
        # Treasury's own daily data (keyless) first, then the FRED history charts
        T("Debt & Cash", rows=[[W("ustreasury/debt_to_penny", 20, 14), W("ustreasury/daily_statement", 20, 14, title="Treasury cash (TGA closing balance, Daily Treasury Statement)",
                                                                                     plot={"x": "date", "ys": ["Treasury General Account (TGA) Closing Balance (Open Today)"], "split": "", "type": "line"})],
                               [M("federal_debt", 13, 16, since="1990"), M("federal_deficit", 14, 16, since="1990"), M("federal_interest_tariffs", 13, 16, since="2000")],
                               [M("defense_spending", 20, 16, since="2000"), W("ustreasury/bulletin", 20, 16)],
                               [X("treasury_maturity_wall", 40, 18)]]),      # trade policy uncertainty: Trade & Shipping
        T("Auctions", auto=[W("ustreasury/auction_results", sort="auction_date:desc"), "ustreasury/upcoming_auctions",
                            "ustreasury/weekly_bill_offerings", W("fixedincome/government/treasury_auctions", sort="auction_date:desc"),
                            X("auction_stress", 40, 24)]),        # backlog 7: dealer takedown, bid-to-cover, tail proxy
        # review H1: dealer fails open as the two totals over time (fails to deliver / to receive; the table is a click away)
        # the Fed balance-sheet chart is in Rates & Curves > Money Markets; this tab is the Fed's holdings and the dealers (layout review 1.6)
        T("Fed Holdings & Primary Dealers", auto=["economy/central_bank_holdings", "economy/primary_dealer_positioning",
                                                W("economy/primary_dealer_fails", plot={"x": "date", "ys": ["FTD Total", "FTR Total"], "split": "", "type": "line"}),
                                                # review H1: the newest month, largest holders first
                                                W("federal_reserve/international_portfolio_investment",
                                                  sort="date:desc,Foreign residents' holdings of total U.S. long-term securities:desc"),
                                                X("tic_foreign_holders", 40, 18)]),
    ],
      about={
          "Debt & Cash": P("bonds 2, economy 3, politics 2", "What the U.S. government owes, takes in and spends.", where="us"),
          "Auctions": P("bonds 3", "When the Treasury sells debt, and how the last sales went.", where="us"),
          "Fed Holdings & Primary Dealers": P("bonds 3, economy 3", "What the Federal Reserve and the large dealers hold.", where="us"),
      }),
]
