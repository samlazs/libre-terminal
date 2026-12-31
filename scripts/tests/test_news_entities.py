"""Offline equity identity checks, including ambiguous words and foreign listings."""

from unittest.mock import patch

from _common import check, done

import composite
import news


def equity(symbol, name, sector=""):
    with patch.object(composite, "_profiles", return_value={symbol: {"name": name, "sector": sector}}):
        return news.equity_subject(symbol)


corz = equity("CORZ", "Core Scientific, Inc.")
check(news.aliases_from_name("Core Scientific, Inc.") == ["Core Scientific"], "no generic first-word alias")
check(all(corz.match(t)[0] == 0 for t in ("Core CPI surprises investors", "Core PCE results", "Core inflation forecast")),
      "macro data is unrelated to CORZ")
check(all(corz.match(t)[0] == 2 for t in ("Core Scientific opens new site", "CORZ reports earnings")), "CORZ name and symbol")
check(not equity("XYZ", "Northern Data AG").match("Northern rail strike")[0], "arbitrary name prefixes are unsafe")

for sym, name in (("APP", "AppLovin"), ("NOW", "ServiceNow"), ("NET", "Cloudflare"), ("KEY", "KeyCorp"),
                  ("ARM", "Arm Holdings"), ("LOW", "Lowe's"), ("IT", "Gartner"), ("ON", "ON Semiconductor"), ("AI", "C3.ai")):
    subject = equity(sym, name)
    check(not subject.match(f"{sym} is trending")[0] and not subject.match(f"Investors discuss {sym} trends")[0],
          f"{sym} is not a standalone ticker, even with financial vocabulary")
    check(all(subject.match(t)[0] == 2 for t in (f"${sym}", f"({sym})", f"NASDAQ:{sym}", f"NYSE:{sym}", f"TSX:{sym}")),
          f"explicit {sym} ticker syntax")
    check(subject.match(name + " reports earnings")[0] >= 2, f"{sym} full name retained")

ry = equity("RY.TO", "Royal Bank of Canada")
check(not any(ry.match(t)[0] for t in ("Rayonier announces dividend", "Rayonier (RYN) shares jump", "Rayonier upgraded by RBC", "Royal Caribbean results")),
      "foreign ticker feed membership and partial names cannot establish company identity")
check(all(ry.match(t)[0] == 2 for t in ("Royal Bank of Canada raises dividend", "TSX:RY gains", "RY.TO climbs")), "Canadian issuer")
for sym, ticker in (("BRK-B", "BRK.B"), ("BRK.B", "BRK-B"), ("BBD-B.TO", "TSX:BBD.B")):
    share = equity(sym, "")
    check(share.match(ticker)[0] == 2 and not share.match(ticker[:-1] + "A")[0], f"{sym} class punctuation")
check(equity("7203.T", "Toyota Motor Corporation").match("Toyota Motor raises guidance")[0] == 2, "international name")

for sym, name, expected in (("ARM", "Arm Holdings plc", "Arm Holdings"), ("BOX", "Box, Inc.", "Box, Inc."),
                            ("V", "Visa Inc.", "Visa Inc"), ("LOW", "Lowe's Companies, Inc.", "Lowe's")):
    subject = equity(sym, name)
    check(f'intitle:"{expected.removesuffix(" Inc")}"' in subject.queries[0][0] and subject.match(expected + " reports results")[0] == 2,
          f"{sym} distinctive query and shortened legal name")
check(not equity("ARM", "Arm Holdings plc").match("Arm strength exercises")[0], "no bare Arm")
check(equity("7203.T", "Toyota Motor Corporation").match("Toyota raises guidance")[0] == 2, "distinctive first word")
for first in "Core First United National American General Royal Global Capital Standard Digital Northern".split():
    check(not equity("EXM", first + " Industries").match(first + " shares rise")[0], f"no generic {first} alias")
sap = equity("SAP.DE", "SAP SE")
check(not sap.match("Higher rates sap investor confidence")[0] and sap.match("SAP reports results")[0] == 2,
      "short ticker alias requires capitals")

apple = equity("AAPL", "Apple Inc.")
oil = equity("XOM", "Exxon Mobil", "Energy")
check(apple.confidence("$AAPL")[0] > apple.confidence("Apple Inc")[0] > apple.confidence("Apple iPhone")[0]
      > oil.confidence("Brent surges")[0] > apple.confidence("Apple pie")[0], "verified > strong > contextual > driver > reject")
# ---- the press's name for a company, from the legal name Yahoo gives; and headlines that only look like it
PRESS = [
    ("WFC", "Wells Fargo & Company", "Wells Fargo cuts 1,000 jobs"),
    ("WBD", "Warner Bros. Discovery, Inc.", "Paramount raises its bid for Warner Bros"),
    ("WBD", "Warner Bros. Discovery, Inc.", "Warner Bros. Discovery splits"),
    ("CBA.AX", "Commonwealth Bank of Australia", "Commonwealth Bank posts record profit"),
    ("ALK", "Alaska Air Group, Inc.", "Alaska Airlines grounds fleet"), ("LUV", "Southwest Airlines Co.", "Southwest to cut routes"),
    ("CHTR", "Charter Communications, Inc.", "Charter loses broadband customers"),
    ("RELIANCE.NS", "Reliance Industries Limited", "Reliance to list Jio in 2027"),
    ("SMCI", "Super Micro Computer, Inc.", "Super Micro cuts forecast"), ("SONY", "Sony Group Corporation", "Sony raises PlayStation prices"),
    ("DIS", "The Walt Disney Company", "Disney to raise park prices"), ("F", "Ford Motor Company", "Ford recalls trucks"),
    ("UBER", "Uber Technologies, Inc.", "Uber to buy a rival"), ("LLY", "Eli Lilly and Company", "Lilly wins approval"),
    ("DELL", "Dell Technologies Inc.", "Dell lifts its forecast"),
    ("MC.PA", "LVMH Moët Hennessy - Louis Vuitton, Société Européenne", "LVMH sales slip"), ("NESN.SW", "Nestlé S.A.", "Nestle cuts jobs"),
    ("NESN.SW", "Nestle S.A.", "Nestlé streicht Stellen"), ("OR.PA", "L'Oréal S.A.", "L’Oreal buys a brand"),
    ("MCD", "McDonald's Corporation", "McDonald’s cuts prices"), ("LOW", "Lowe's Companies, Inc.", "Lowe’s lifts outlook"),
    ("EBAY", "eBay Inc.", "eBay to buy Depop"), ("ROKU", "Roku, Inc.", "Roku shares jump"), ("ENEL.MI", "Enel SpA", "Enel sells a unit"),
    ("ETSY", "Etsy, Inc.", "Etsy names CEO"), ("TSM", "Taiwan Semiconductor Manufacturing Company Limited", "TSMC raises capex"),
    ("EL", "The Estée Lauder Companies Inc.", "Estee Lauder cuts outlook"), ("NVDA", "NVIDIA Corporation", "Nvidia falls"),
    ("LMT", "Lockheed Martin Corporation", "Lockheed wins"), ("AMD", "Advanced Micro Devices, Inc.", "AMD gains"),
    ("BA", "The Boeing Company", "Boeing halts"), ("GS", "The Goldman Sachs Group, Inc.", "Goldman cuts jobs"),
    ("NYT", "The New York Times Company", "New York Times adds subscribers"), ("BMO.TO", "Bank of Montreal", "Bank of Montreal profit rises"),
    ("RCL", "Royal Caribbean Cruises Ltd.", "Royal Caribbean cuts its outlook"),
    ("DTE.DE", "Deutsche Telekom AG", "Deutsche Telekom hebt Prognose an"), ("NOVO-B.CO", "Novo Nordisk A/S", "Novo Nordisk cuts jobs"),
    ("MUV2.DE", "Münchener Rückversicherungs-Gesellschaft Aktiengesellschaft in München", "Munich Re raises dividend"),
    ("AIR.PA", "Airbus SE", "Airbus delivers"), ("005930.KS", "Samsung Electronics Co., Ltd.", "Samsung unveils chip"),
]
OTHERS = [
    ("NYT", "The New York Times Company", "New York rents climb"), ("BMO.TO", "Bank of Montreal", "Bank of Japan holds"),
    ("UBER", "Uber Technologies, Inc.", "Über 500 Firmen melden Insolvenz an"), ("BILL", "BILL Holdings, Inc.", "Bill Ackman buys stake"),
    ("GAP", "The Gap, Inc.", "Pay gap widens"), ("AXP", "American Express Company", "American consumers spend"),
    ("RY.TO", "Royal Bank of Canada", "Royal Bank of Scotland pays a fine"),
    ("PEG", "Public Service Enterprise Group Incorporated", "public service cuts"), ("DAL", "Delta Air Lines, Inc.", "Mekong delta floods"),
    ("DE", "Deere & Company", "deer hunting"), ("TGT", "Target Corporation", "Fed inflation target"),
    ("SO", "The Southern Company", "Southern Europe heat"), ("CAT", "Caterpillar Inc.", "Cat videos"),
    ("ALL", "The Allstate Corporation", "All eyes on Fed"), ("DUK", "Duke Energy Corporation", "Duke University"),
    ("NEE", "NextEra Energy, Inc.", "Next era"), ("MA", "Mastercard Incorporated", "MA debt"), ("SHOP", "Shopify Inc.", "Shop owners"),
    ("SNAP", "Snap Inc.", "Snap election called"), ("NBR", "North American Construction Group Ltd.", "North American stocks fall"),
]
PRESS += [
    ("TMUS", "T-Mobile US, Inc.", "T-Mobile adds subscribers"), ("PM", "Philip Morris International Inc.", "Philip Morris raises outlook"),
    ("RJF", "Raymond James Financial, Inc.", "Raymond James upgrades Nvidia"), ("WMB", "The Williams Companies, Inc.", "Williams Cos to build a pipeline"),
    ("DOW", "Dow Inc.", "Dow Inc cuts its dividend"), ("AMX", "América Móvil, S.A.B. de C.V.", "América Móvil profit rises"), ("LVS", "Las Vegas Sands Corp.", "Las Vegas Sands beats estimates"),
    ("ACA.PA", "Crédit Agricole S.A.", "Credit Agricole lifts its stake"), ("0388.HK", "Hong Kong Exchanges and Clearing Limited", "HKEX profit hits a record"),
    ("HDB", "HDFC Bank Limited", "HDFC Bank profit rises"), ("MTN", "Vail Resorts, Inc.", "Vail Resorts cuts guidance"), ("BNS.TO", "The Bank of Nova Scotia", "Scotiabank profit rises"),
    ("BATS.L", "British American Tobacco p.l.c.", "British American Tobacco raises its dividend"), ("ALLY", "Ally Financial Inc.", "Ally Financial names CEO")]
PRESS += [
    ("7011.T", "Mitsubishi Heavy Industries, Ltd.", "Mitsubishi Heavy raises profit forecast"), ("8316.T", "Sumitomo Mitsui Financial Group, Inc.", "Sumitomo Mitsui to buy stake in Yes Bank"),
    ("FITB", "Fifth Third Bancorp", "Fifth Third to buy Comerica"), ("HDFCLIFE.NS", "HDFC Life Insurance Company Limited", "HDFC Life profit rises"), ("2388.HK", "BOC Hong Kong (Holdings) Limited", "BOC Hong Kong lifts dividend"),
    ("CNR.TO", "Canadian National Railway Company", "CN Rail strike ends"), ("ML.PA", "Compagnie Générale des Établissements Michelin Société en commandite par actions", "Michelin cuts its outlook"),
    ("MUV2.DE", "Münchener Rückversicherungs-Gesellschaft Aktiengesellschaft in München", "Munich Re raises its target"), ("TOL", "Toll Brothers, Inc.", "Toll Brothers orders fall"),
    ("SHEL.L", "Shell plc", "Shell plc buys back shares"), ("TD.TO", "The Toronto-Dominion Bank", "TD Bank names a CEO"), ("PZZA", "Papa John's International, Inc.", "Papa Johns gets a bid")]
OTHERS += [
    ("CNR.TO", "Canadian National Railway Company", "Canadian National Arrested in China on Spying Charge"), ("ML.PA", "Compagnie Générale des Établissements Michelin", "Michelin-starred chef opens London restaurant"),
    ("F", "Ford Motor Company", "Doug Ford says Ontario will hit back at U.S. tariffs"), ("F", "Ford Motor Company", "Harrison Ford to receive award"), ("TOL", "Toll Brothers, Inc.", "Death Toll Rises to 40"),
    ("DOW.AX", "Downer EDI Limited", "Dow Chemical shuts a plant"), ("COF.AX", "Centuria Office REIT", "Capital One cuts jobs"), ("MUV2.DE", "Münchener Rück AG", "Munich re-opens airport after drone sightings"),
    ("0388.HK", "Hong Kong Exchanges and Clearing Limited", "Hong Kong luxury home prices set to rise 8%"), ("LVS", "Las Vegas Sands Corp.", "Las Vegas tourism slumps"),
    ("AMX", "América Móvil, S.A.B. de C.V.", "America's adversaries are building an economy"), ("ACA.PA", "Crédit Agricole S.A.", "Private Credit Funds Face Redemptions"),
    ("DOW", "Dow Inc.", "Dow ends up 220 points, S&P 500 and Nasdaq gain"), ("DOW", "Dow Inc.", "Dow Jones futures rise"), ("ALLY", "Ally Financial Inc.", "Trump Ally Wins Race"),
    ("PLUG", "Plug Power Inc.", "Hochul Vetoes Plug-In Solar Bill"), ("TCS.NS", "Tata Consultancy Services Limited", "Tata Steel to cut 2,800 jobs"),
    ("HDB", "HDFC Bank Limited", "HDFC Life profit rises"), ("WMB", "The Williams Companies, Inc.", "New York Fed President Williams says rates are fine"),
    ("CBG.L", "Close Brothers Group plc", "Stocks Close Higher"), ("CHKP", "Check Point Software Technologies Ltd.", "Check Fraud Rises"), ("MTN", "Vail Resorts, Inc.", "Skier dies in Vail")]
for sym, name, headline in PRESS + OTHERS:
    confidence = news.equity_subject(sym, prof={"name": name}).confidence(headline)[0]
    check((confidence >= 3) == ((sym, name, headline) in PRESS), f"{sym} ({name}): {headline!r} -> {confidence}")
check(news.equity_subject("WFC", prof={"name": "Wells Fargo & Company"}).queries[0][0] == 'intitle:"Wells Fargo" when:7d', "the search asks for the name without its tail")
done("test_news_entities")
