"""Built-in cards that a release moved or dropped, so saved per-card preferences follow the card or are dropped.

A built-in card's id (uid) is "{tab-id}-{n}": its tab and its place in that tab's definition. The page keeps per-card
preferences under that id (view, source pick, chart strip, columns, library choice: state.cardview, srcsel, viewsel,
colsel, libsel) and hidden cards as id lists (dashboards[id].overrides[tab].hidden). When a release reorders, moves or
removes cards, the same id names a different card, and those preferences would land on it. MOVED_UIDS says, per
release, where each old id went (or None: the card is gone, its preferences are dropped). The generator writes the
last release key as "layoutRev" and each dashboard's entries as "moved"; the page (app.js applyUidMoves) remaps saved
preferences once per release and records the release it applied in state.uidrev.

Release workflow (layout changes only; nothing to do when no card moved):
1. scripts/dashboards/uid_baseline.json is the layout of the previous release ({"rev": <next release>, "dashboards":
   {dashboard id: {uid: signature}}}). Its "rev" is the key the moves away from that layout go under.
2. After changing layouts, run local/tools/derive_uid_moves.py: it builds the current layout offline from the recorded
   backend catalog, compares it to the baseline and prints a proposed MOVED_UIDS[rev] (ambiguous duplicates flagged).
3. Review the proposal and paste it below under that rev (keys in release order; never edit a released rev).
4. scripts/tests/test_uid_moves.py fails until every baseline card either kept its id or is mapped here.
5. After the release, regenerate the baseline at the release tag with the next rev:
   local/tools/derive_uid_moves.py --baseline <checkout of the tag> --rev <next release>.
A layout that ran on somebody's computer between two releases is a baseline too: then "earlier" in uid_baseline.json holds the
layouts before it ({<rev its moves start at>: dashboards}), and the tests follow a saved state from each of them.
"""

from __future__ import annotations

import hashlib
import json

# rev -> {dashboard id: {old uid: new uid, or None when the card was removed}}; ordered by release
MOVED_UIDS = {
    "1.3": {
        "d:credit": {
            "spreads-0": "spreads-6",
            "spreads-1": "spreads-7",
            "spreads-2": "spreads-0",
            "spreads-3": "spreads-1",
            "spreads-4": "spreads-2",
            "spreads-5": "spreads-3",
            "spreads-6": "spreads-4",
            "spreads-7": "spreads-5",
        },
        "d:energy": {
            "global-supply-geopolitics-0": "global-supply-geopolitics-3",
            "global-supply-geopolitics-1": "global-supply-geopolitics-2",
            "global-supply-geopolitics-2": "global-supply-geopolitics-0",
            "global-supply-geopolitics-3": "global-supply-geopolitics-1",
            "global-supply-geopolitics-5": "global-supply-geopolitics-9",
            "global-supply-geopolitics-6": "global-supply-geopolitics-5",
            "global-supply-geopolitics-7": "global-supply-geopolitics-6",
            "global-supply-geopolitics-8": "global-supply-geopolitics-7",
            "global-supply-geopolitics-9": "global-supply-geopolitics-8",
        },
        "d:eq-company": {  # Analyst consensus replaced in place by Extended EPS consensus (estimates-5); Segments -> Financials; Reported EPS history moved into More estimates library
            "dividends-events-2": None,
            "dividends-events-3": "dividends-events-2",
            "estimates-5": None,
            "segments-kpis-0": "financials-3",
        },
        "d:eq-nordic": {
            "reference-0": "market-5",
            "reference-1": "market-6",
        },
        "d:eq-screen": {
            "movers-0": "screener-movers-0",
            "movers-1": "screener-movers-1",
            "movers-2": "screener-movers-2",
            "screener-0": "screener-movers-3",
            "screener-1": "screener-movers-4",
        },
        "d:factors": {
            "correlation-risk-0": "live-5",
            "correlation-risk-1": "live-6",
        },
        "d:govfin": {
            "debt-cash-6": None,
            "debt-cash-7": "debt-cash-6",
            "fed-balance-sheet-dealers-0": "fed-holdings-primary-dealers-0",
            "fed-balance-sheet-dealers-1": "fed-holdings-primary-dealers-1",
            "fed-balance-sheet-dealers-2": "fed-holdings-primary-dealers-2",
            "fed-balance-sheet-dealers-3": "fed-holdings-primary-dealers-3",
        },
        "d:indices": {
            "valuation-0": "valuation-1",
            "valuation-1": "valuation-2",
            "valuation-2": "valuation-0",
            "valuation-3": None,
        },
        "d:macro-us": {
            "business-surveys-2": None,
            "business-surveys-3": None,
            "business-surveys-4": "business-surveys-2",
            "business-surveys-5": "business-surveys-3",
            "business-surveys-6": "business-surveys-4",
            "business-surveys-7": "business-surveys-5",
        },
        "d:markets": {  # Markets Summary diet; overview-3 (Fixed income ETFs) dropped, its twin lives on rates-credit
            "equities-1": "equities-3",
            "equities-2": "equities-1",
            "equities-3": "equities-5",
            "equities-4": "equities-6",
            "equities-5": None,
            "equities-6": None,
            "equities-7": "equities-2",
            "equities-8": "equities-4",
            "equities-9": "equities-7",
            "equities-10": None,
            "equities-11": None,
            "equities-12": None,
            "fx-commodities-crypto-2": None,
            "fx-commodities-crypto-3": "fx-commodities-crypto-2",
            "fx-commodities-crypto-4": "fx-commodities-crypto-3",
            "fx-commodities-crypto-5": "fx-commodities-crypto-4",
            "fx-commodities-crypto-6": "fx-commodities-crypto-5",
            "fx-commodities-crypto-7": "fx-commodities-crypto-6",
            "fx-commodities-crypto-8": None,
            "news-calendar-2": None,
            "news-calendar-3": None,
            "overview-3": None,
            "overview-6": None,
            "overview-7": "overview-6",
            "overview-8": "overview-7",
            "overview-9": "overview-8",
            "overview-10": "overview-9",
            "overview-11": "overview-3",
            "overview-12": "overview-10",
            "overview-13": "overview-11",
            "rates-credit-1": None,
            "rates-credit-2": "rates-credit-1",
            "rates-credit-3": None,
            "rates-credit-4": "rates-credit-2",
            "rates-credit-5": "rates-credit-3",
            "rates-credit-6": "rates-credit-4",
            "rates-credit-7": None,
            "rates-credit-8": None,
            "rates-credit-9": "rates-credit-5",
            "risk-geopolitics-3": "risk-geopolitics-4",
            "risk-geopolitics-4": None,
            "risk-geopolitics-5": "risk-geopolitics-3",
            "risk-geopolitics-6": None,
        },
        "d:news": {
            "company-world-0": "company-regional-0",
            "company-world-1": "company-regional-1",
            "regional-0": "company-regional-2",
            "regional-1": "company-regional-3",
        },
        "d:rates": {
            "euro-area-6": None,
        },
    },
    # economic calendar -> Investing.com; 18 Federal Reserve cards restored from Data status; Market Heatmap replaces duplicate volatility chart
    "1.4": {
        "d:eq-calendar": {
            "economic-0": None,
        },
        "d:explorers": {
            "data-status-5": None,
            "data-status-6": None,
            "data-status-7": None,
            "data-status-8": "data-status-5",
            "data-status-9": "data-status-6",
            "data-status-10": "data-status-7",
            "data-status-11": "data-status-8",
            "data-status-12": "data-status-9",
            "data-status-13": None,
            "data-status-14": None,
            "data-status-15": None,
            "data-status-16": None,
            "data-status-17": None,
            "data-status-18": None,
            "data-status-19": None,
            "data-status-20": None,
            "data-status-21": "data-status-10",
            "data-status-22": None,
            "data-status-23": None,
            "data-status-24": None,
            "data-status-25": None,
            "data-status-26": None,
            "data-status-27": None,
            "data-status-28": None,
            "data-status-29": "data-status-11",
        },
        "d:macro-us": {
            "business-surveys-0": None,
            "business-surveys-1": None,
            "growth-activity-4": None,
            "jobs-6": None,
            "regional-feds-5": None,
            "regional-feds-13": None,
        },
        "d:markets": {
            "equities-4": None,
            "news-calendar-1": None,
        },
        "d:rates": {
            "policy-expectations-5": "policy-expectations-7",
            "policy-expectations-6": "policy-expectations-8",
            "policy-expectations-7": "policy-expectations-9",
            "policy-expectations-8": "policy-expectations-10",
        },
    },
    # Company > Financials: the three statements are the Terminal's own /x/financials cards (SEC / Yahoo with LTM or MRQ);
    # settings saved on the former backend statement cards do not carry over. Company > Shorts & Dark Pool: the FINRA
    # short volume and weekly ATS/OTC charts open the tab, so the backend cards move two places down
    "1.6": {
        "d:eq-company": {
            "financials-0": None,
            "financials-1": None,
            "financials-2": None,
            "shorts-dark-pool-0": "shorts-dark-pool-2",
            "shorts-dark-pool-1": "shorts-dark-pool-3",
            "shorts-dark-pool-2": "shorts-dark-pool-4",
        },
    },
    # layout review 2.3-2.5 (cards moved between tabs and dashboards, tabs trimmed)
    "1.6.9": {
        "d:banking": {  # Money and ECB tabs removed: Money Measures -> Rates > Money Markets, ECB Eligible Assets and Release Viewer -> Data Explorers > ECB, the rest were duplicates
            "ecb-0": None,
            "ecb-1": None,
            "ecb-2": None,
            "ecb-3": None,
            "ecb-4": None,
            "money-0": None,
            "money-1": None,
            "money-2": None,
            "money-3": None,
            "money-4": None,
            "money-5": None,
            "money-6": None,
            "money-7": None,
        },
        "d:commodities": {  # Prices & Curves: crude spot, gas Europe vs U.S. and uranium are in Energy
            "prices-curves-4": None,
            "prices-curves-5": None,
            "prices-curves-6": None,
            "prices-curves-7": "prices-curves-4",
        },
        "d:credit": {  # bank-lending duplicates out of Lending & Stress and Private Credit; HQM and spot rates -> Corporate Debt; buybacks -> Screeners > Themes; profits -> U.S. Economy
            "corporate-debt-4": None,
            "corporate-debt-5": None,
            "lending-stress-0": None,
            "lending-stress-1": None,
            "lending-stress-2": None,
            "lending-stress-3": "lending-stress-0",
            "lending-stress-4": "lending-stress-1",
            "lending-stress-5": "lending-stress-2",
            "lending-stress-6": "lending-stress-3",
            "private-credit-loans-2": None,
            "private-credit-loans-3": "private-credit-loans-2",
            "private-credit-loans-4": "private-credit-loans-3",
            "private-credit-loans-5": "private-credit-loans-4",
            "private-credit-loans-6": "private-credit-loans-5",
            "spreads-9": "corporate-debt-4",
            "spreads-10": "corporate-debt-5",
            "spreads-11": "spreads-9",
            "spreads-12": "spreads-10",
        },
        "d:energy": {  # Global Supply & Geopolitics (now Global Supply & Flows) keeps oil supply and tanker transits
            "global-supply-geopolitics-0": "global-supply-flows-0",
            "global-supply-geopolitics-1": "global-supply-flows-1",
            "global-supply-geopolitics-2": "global-supply-flows-2",
            "global-supply-geopolitics-3": None,
            "global-supply-geopolitics-4": None,
            "global-supply-geopolitics-5": None,
            "global-supply-geopolitics-6": None,
            "global-supply-geopolitics-7": "global-supply-flows-3",
            "global-supply-geopolitics-8": "global-supply-flows-4",
            "global-supply-geopolitics-9": None,
        },
        "d:eq-company": {  # Filings & SEC Data: the SEC statements are the Source menu of Financials; Price & Peers: profile and Asset Info last
            "filings-sec-data-7": None,
            "filings-sec-data-8": None,
            "filings-sec-data-9": None,
            "filings-sec-data-10": "filings-sec-data-7",
            "filings-sec-data-11": "filings-sec-data-8",
            "filings-sec-data-12": "filings-sec-data-9",
            "price-peers-4": "price-peers-6",
            "price-peers-5": "price-peers-4",
            "price-peers-6": "price-peers-7",
            "price-peers-7": "price-peers-5",
        },
        "d:eq-screen": {  # Themes: defense spending and tech investment are macro charts; megacap buybacks added
            "themes-7": "themes-8",
            "themes-8": "themes-9",
            "themes-9": "themes-10",
            "themes-10": "themes-11",
            "themes-11": None,
            "themes-13": None,
        },
        "d:macro-us": {  # Regional Feds gauges moved to Inflation, Jobs, Business Surveys and Growth & Activity
            "business-surveys-0": "business-surveys-1",
            "business-surveys-1": "business-surveys-2",
            "business-surveys-2": "business-surveys-3",
            "business-surveys-3": "business-surveys-4",
            "business-surveys-4": "business-surveys-5",
            "business-surveys-5": "business-surveys-6",
            "growth-activity-2": "growth-activity-3",
            "growth-activity-3": "growth-activity-4",
            "growth-activity-4": "growth-activity-5",
            "inflation-2": "inflation-3",
            "inflation-3": "inflation-4",
            "inflation-4": "inflation-5",
            "inflation-5": "inflation-6",
            "jobs-2": "jobs-3",
            "jobs-3": "jobs-4",
            "jobs-4": "jobs-5",
            "jobs-5": "jobs-6",
            "jobs-6": "jobs-7",
            "jobs-7": "jobs-8",
            "regional-feds-0": "inflation-2",
            "regional-feds-1": "jobs-2",
            "regional-feds-2": "business-surveys-0",
            "regional-feds-3": "growth-activity-2",
            "regional-feds-4": "regional-feds-0",
            "regional-feds-5": "regional-feds-1",
            "regional-feds-6": "regional-feds-2",
            "regional-feds-7": "regional-feds-3",
            "regional-feds-8": "regional-feds-4",
            "regional-feds-9": "regional-feds-5",
            "regional-feds-10": "regional-feds-6",
            "regional-feds-11": "regional-feds-7",
            "regional-feds-12": "regional-feds-8",
            "regional-feds-13": "regional-feds-9",
        },
    },
    # Calendars & Events > Corporate: the Nasdaq earnings calendar replaced in place by the Terminal's own (Investing.com,
    # Nasdaq in its Source menu); settings saved on the former card do not carry over
    "1.6.11": {
        "d:eq-calendar": {
            "corporate-0": None,
        },
    },
    "1.7.1": {
        # Company: tabs laid out again for a 1440 px window
        "d:eq-company": {
            # price-peers: peer risk up beside the multiples; metrics, quote and profile in one row
            "price-peers-2": "price-peers-3",
            "price-peers-3": "price-peers-4",
            "price-peers-4": "price-peers-2",
            "price-peers-5": "price-peers-6",
            "price-peers-6": "price-peers-5",
            # financials: the text of the 10-K's segment note replaced in place by the segment figures (the text is a source of the new card), their history beside them
            "financials-3": None,
            "financials-4": "financials-5",
            # growth-ratios: opens on the ratio grid; the sources' own growth and ratio tables moved into one library; market cap beside the valuation bands
            "growth-ratios-0": "growth-ratios-1",
            "growth-ratios-1": "growth-ratios-3",
            "growth-ratios-2": None,
            "growth-ratios-3": None,
            "growth-ratios-4": None,
            "growth-ratios-5": None,
            "growth-ratios-6": "growth-ratios-2",
            # estimates: consensus beside the record of surprises, the call transcript after them, then analyst actions and the drift of the consensus
            "estimates-2": "estimates-3",
            "estimates-3": "estimates-2",
            "estimates-4": "estimates-5",
            "estimates-5": "estimates-7",
            "estimates-6": "estimates-8",
            "estimates-7": "estimates-9",
            # ownership-insiders: holders, then stakes over 5%, then insiders, then management and pay
            "ownership-insiders-1": "ownership-insiders-2",
            "ownership-insiders-2": "ownership-insiders-4",
            "ownership-insiders-3": "ownership-insiders-7",
            "ownership-insiders-4": "ownership-insiders-1",
            "ownership-insiders-5": "ownership-insiders-8",
            "ownership-insiders-6": "ownership-insiders-10",
            "ownership-insiders-7": "ownership-insiders-5",
            "ownership-insiders-8": "ownership-insiders-11",
            "ownership-insiders-9": "ownership-insiders-12",
            "ownership-insiders-10": "ownership-insiders-14",
            "ownership-insiders-11": "ownership-insiders-13",
            "ownership-insiders-12": "ownership-insiders-6",
            # shorts-dark-pool: the four charts first, the tables after them
            "shorts-dark-pool-2": "shorts-dark-pool-6",
            "shorts-dark-pool-3": "shorts-dark-pool-4",
            "shorts-dark-pool-4": "shorts-dark-pool-5",
            # dividends-events: Key Developments first
            "dividends-events-0": "dividends-events-1",
            "dividends-events-1": "dividends-events-2",
            "dividends-events-2": "dividends-events-3",
            "dividends-events-3": "dividends-events-0",
            # filings-sec-data: Company Facts opens on net income: another default, so a saved view of the old card is dropped
            "filings-sec-data-9": None,
        },
        # the term structure above the spot prices, which take a full row
        "d:commodities": {
            "prices-curves-4": "prices-curves-5",
        },
        # the credit cycle beside the spreads by region; no half-empty row
        "d:credit": {
            "spreads-6": "spreads-7",
            "spreads-7": "spreads-8",
            "spreads-8": "spreads-9",
            "spreads-9": "spreads-10",
            "spreads-10": "spreads-11",
        },
        # funding beside implied and realised volatility, then the three histories as charts
        "d:crypto": {
            "board-5": "board-6",
            "board-6": "board-7",
            "board-7": "board-8",
            "board-8": "board-5",
        },
        # GDP forecasts and the Snapshot open as charts since 2010 (new parameters), nominal GDP and the forecast in one card
        "d:macro-country": {
            "country-monitor-5": None,
            "snapshot-0": None,
            "snapshot-1": None,
            "snapshot-2": None,
            "snapshot-3": None,
            "snapshot-4": None,
            "snapshot-5": None,
            "snapshot-6": None,
            "snapshot-7": None,
            "snapshot-8": None,
        },
        # GDPNow, jobless claims and retail sales open in 2022
        "d:macro-us": {
            "overview-0": None,
            "overview-3": None,
            "overview-4": None,
        },
        # the three Treasury spreads open as charts since 2015
        "d:rates": {
            "united-states-7": None,
            "united-states-8": None,
            "united-states-9": None,
        },
        # the style box and the coins change places, so the three columns end together
        "d:markets": {
            "overview-7": "overview-11",
            "overview-11": "overview-7",
        },
        # Data status: three USDA data sets work again and left the list of broken functions, so the cards after them move up
        "d:explorers": {
            "data-status-6": None,
            "data-status-7": None,
            "data-status-8": "data-status-6",
            "data-status-9": None,
            "data-status-10": "data-status-7",
            "data-status-11": "data-status-8",
        },
        # Currencies > History & Reference: the seven real effective rates from FRED replaced in place by the BIS broad rates of
        # 64 economies; settings saved on the former card do not carry over
        "d:fx": {
            "history-reference-2": None,
        },
    },
    "1.9.2": {
        # Company > Financials -> Segments (own first-screen tab) and Ownership & Insiders
        "d:eq-company": {
            "financials-3": "segments-0",
            "financials-4": "segments-1",
            "financials-5": "financials-3",
            "ownership-insiders-0": None,
            "ownership-insiders-1": None,
            "ownership-insiders-2": None,
            "ownership-insiders-3": "ownership-insiders-5",
            "ownership-insiders-4": "ownership-insiders-6",
            "ownership-insiders-5": None,
            "ownership-insiders-6": "ownership-insiders-7",
            "ownership-insiders-7": None,
            "ownership-insiders-8": None,
            "ownership-insiders-9": None,
            "ownership-insiders-10": None,
            "ownership-insiders-11": "ownership-insiders-9",
            "ownership-insiders-12": "ownership-insiders-10",
            "ownership-insiders-13": None,
            "ownership-insiders-14": None,
        },
        # News: a morning tab (by theme, my list, newest first, official), a company tab with its price and days, the regions on their own
        "d:news": {
            "markets-0": "markets-2",
            "markets-1": "markets-3",
            "markets-2": "markets-1",
            "markets-3": None,              # the wires: a choice of the monitor's Feeds menu
            "company-regional-0": "company-1",
            "company-regional-1": "company-3",
            "company-regional-2": "regions-0",
            "company-regional-3": "regions-1",
        },
        # Congress: a tab for each step (this week, one bill, votes, a member and a committee, laws). The source's own lists of bills, bill info,
        # committee info and members of a committee are choices of one library card; the vote and bill lists in plain words are new cards
        "d:congress": {
            "legislation-0": None,
            "legislation-1": None,
            "legislation-2": None,
            "legislation-3": "laws-amendments-2",
            "legislation-4": "calendars-reports-2",
            "legislation-5": None,
            "legislation-6": "legislation-7",
            "legislation-7": "laws-amendments-3",
            "legislation-8": "laws-amendments-4",
            "members-committees-0": "members-committees-7",
            "members-committees-1": "members-committees-0",
            "members-committees-3": None,
            "members-committees-4": None,
            "members-committees-5": None,
        },
        # Federal Spending: cards in plain words, linked by a click; the explorer and the award search open on other settings, the source's other lists
        # are choices of one library card
        "d:spending": {
            "spending-awards-0": None,
            "spending-awards-1": None,
            "spending-awards-2": None,
            "spending-awards-3": None,
            "spending-awards-4": None,
            "spending-awards-5": None,
            "spending-awards-6": None,
        },
    },
    "2.0": {
        # Global search takes the prominent slot. Preserve picks with the Canadian ETF search.
        "d:etfs": {"etf-search-movers-2": "etf-search-movers-4"},
        # Overview: a strip of the main markets on top; index futures and world ETFs stand on Equities, the U.S. and crypto boards already had a tab of their own
        "d:markets": {
            "overview-0": "overview-1",
            "overview-1": None,
            "overview-3": "equities-6",
            "overview-5": "overview-6",
            "overview-6": "overview-5",
            "overview-7": None,
            "overview-8": "equities-5",
            "overview-9": "overview-3",
            "overview-10": "overview-9",
            "overview-11": None,
            "equities-5": None,
            "equities-6": "equities-7",
            "equities-7": "equities-8",
            "equities-8": "equities-9",
        },
        # Company: the snapshot leads and holds the consensus; the record cards of Price & Peers are one card with a picker
        "d:eq-company": {
            "overview-0": "overview-1",
            "overview-1": "overview-0",
            "overview-2": "overview-3",
            "overview-3": None,
            "overview-4": None,
            "overview-5": "overview-4",
            "price-peers-1": "price-peers-2",
            "price-peers-2": "price-peers-1",
            "price-peers-3": None,
            "price-peers-4": None,
            "price-peers-5": None,
            "price-peers-6": None,
            "price-peers-7": None,
            "ownership-insiders-7": "ownership-insiders-8",
            "ownership-insiders-8": "ownership-insiders-9",
            "ownership-insiders-9": "ownership-insiders-10",
            "ownership-insiders-10": "ownership-insiders-11",
            "ownership-insiders-11": "ownership-insiders-12",
            # Filings: the list and the reader; the single SEC tools share one card
            "filings-sec-data-0": None,
            "filings-sec-data-1": None,
            "filings-sec-data-2": None,
            "filings-sec-data-3": None,
            "filings-sec-data-4": None,
            "filings-sec-data-5": None,
            "filings-sec-data-6": None,
            "filings-sec-data-7": "filings-sec-data-2",
            "filings-sec-data-8": None,
            "filings-sec-data-9": "filings-sec-data-3",
        },
        # Search & Read: the ways to find a filing share the card beside the same reader
        "d:filings": {
            "search-read-0": None,
            "search-read-1": None,
            "search-read-2": None,
            "search-read-3": None,
            "search-read-4": None,
            "search-read-5": None,
            "search-read-6": None,
            "search-read-7": None,
            "search-read-8": "search-read-2",
            "search-read-9": None,
            "search-read-10": None,
        },
    },
}


def layout_rev():
    """The last release key: the page records it once its saved preferences match this layout."""
    return list(MOVED_UIDS)[-1] if MOVED_UIDS else ""


def moved_for(dash_id):
    """[[rev, {old: new}], ...] for one dashboard, only the releases that moved one of its cards."""
    return [[rev, dict(m[dash_id])] for rev, m in MOVED_UIDS.items() if m.get(dash_id)]


def follow(dash_id, uid, rev):
    """Where a card of the layout before `rev` is now: its id after the moves of `rev` and every later release, None when it is gone."""
    first = tuple(int(x) for x in rev.split("."))
    for r, m in MOVED_UIDS.items():
        if uid is not None and tuple(int(x) for x in r.split(".")) >= first:
            uid = m.get(dash_id, {}).get(uid, uid)
    return uid


def card_sig(item):
    """Short signature of what a built-in card shows: backend, widget, parameters, first library choice."""
    choices = item.get("choices") or []
    first = choices[0].get("w") if choices else None
    raw = json.dumps([item.get("backend"), item.get("widgetId"), item.get("params") or {}, first], sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]


def layout_sigs(dashboards):
    """{dashboard id: {uid: sig}} for the built-in dashboards ("d:*") of a generated dashboards list."""
    out = {}
    for d in dashboards:
        if not str(d.get("id", "")).startswith("d:"):
            continue
        out[d["id"]] = {it["uid"]: card_sig(it) for t in d.get("tabs") or [] for it in t.get("items") or []}
    return out


def uid_tab(uid):
    """The tab part of a built-in uid ("overview-3" -> "overview")."""
    return uid.rsplit("-", 1)[0] if "-" in uid else ""


def propose(baseline, current, renamed=None):
    """Proposed moves from `baseline` to `current` (both {dash: {uid: sig}}) and the ambiguous cases.

    A baseline uid whose card is still there keeps its id. Otherwise its card is looked up by signature among current
    cards not already explained: same tab (or the tab it was renamed/merged into) first, then anywhere on the
    dashboard; only a unique match counts. No match: None (preferences dropped). Two equal signatures that cannot be
    told apart are flagged and left out (the owner decides).
    Returns ({dash: {old: new or None}}, [ambiguity messages]).
    """
    renamed = renamed or {}
    moves, flags = {}, []
    for did, old in baseline.items():
        cur = current.get(did, {})
        ren = renamed.get(did[2:] if did.startswith("d:") else did, {})
        stay = {u for u, s in old.items() if cur.get(u) == s}
        free = {u: s for u, s in cur.items() if u not in stay}       # current cards not keeping a baseline card
        gone = sorted((u for u in old if u not in stay), key=_uid_key)
        dm = {}
        for u in gone:
            s = old[u]
            cands = sorted((v for v, vs in free.items() if vs == s), key=_uid_key)
            if not cands:
                dm[u] = None
                continue
            srcs = [x for x in gone if old[x] == s]
            near = lambda a, b: uid_tab(b) in (uid_tab(a), ren.get(uid_tab(a)))  # noqa: E731
            pref = [v for v in cands if near(u, v)]
            if len(srcs) == 1 and len(cands) == 1:
                dm[u] = cands[0]
            elif len(pref) == 1 and [x for x in srcs if near(x, pref[0])] == [u]:
                dm[u] = pref[0]                                        # the only one of its kind in its own tab
            else:
                flags.append(f"{did}: {u} ({s}) matches {cands} (old cards with this signature: {srcs}): pick by hand")
        if dm:
            moves[did] = dm
    return moves, flags


def problems(baseline, current, moves):
    """Why `moves` ({dash: {old: new or None}}) does not explain the change from `baseline` to `current` (empty = ok)."""
    out = []
    for did, dm in moves.items():
        old, cur = baseline.get(did), current.get(did, {})
        if old is None:
            out.append(f"{did}: not a baseline dashboard")
            continue
        targets = [t for t in dm.values() if t is not None]
        if len(targets) != len(set(targets)):
            out.append(f"{did}: two cards moved to the same id")
        for u, t in dm.items():
            if u not in old:
                out.append(f"{did}: {u} is not a baseline card")
                continue
            if t is None:
                continue
            if t not in cur:
                out.append(f"{did}: {u} -> {t}, which is not a current card")
            elif cur[t] != old[u]:
                out.append(f"{did}: {u} -> {t}, which shows a different card")
            if t in old and t not in dm:
                out.append(f"{did}: {u} -> {t}, which still holds its own baseline card (move or drop it too)")
    for did, old in baseline.items():
        cur, dm = current.get(did, {}), moves.get(did, {})
        for u, s in old.items():
            if u in dm:
                continue
            if cur.get(u) != s:
                out.append(f"{did}: {u} {'shows a different card' if u in cur else 'is gone'}, and is not in MOVED_UIDS")
    return out


def _uid_key(u):
    tab, _, n = u.rpartition("-")
    return (tab, int(n)) if n.isdigit() else (u, -1)
