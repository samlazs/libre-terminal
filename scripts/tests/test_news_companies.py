"""terminal/news_companies.py: the companies a headline names (offline). Headlines of the live feeds, 2026-12-22/23, and made-up traps."""

from unittest.mock import patch

from _common import check, done

import composite as C
import news_companies as N

FILERS = {"HUBG": "Hub Group, Inc.", "PBF": "PBF Energy Inc.", "FISI": "FINANCIAL INSTITUTIONS INC", "WPC": "W. P. Carey Inc.", "ONON": "On Holding AG", "CLYM": "Climb Bio, Inc.", "DJT": "Trump Media",
          "MSTR": "Strategy Inc", "GOOG": "Alphabet Inc.", "AAPL": "Apple Inc.", "GEVO": "Gevo, Inc.", "CLNE": "Clean Energy Fuels Corp.", "UUUU": "Energy Fuels Inc", "CRML": "Critical Metals Corp.", "NDAQ": "NASDAQ, INC.", "PDI": "PIMCO Dynamic Income Fund", "PRU": "PRUDENTIAL FINANCIAL INC",
          "AI": "C3.ai, Inc.", "IT": "Gartner, Inc.", "NOW": "ServiceNow, Inc.", "ON": "ON Semiconductor Corp.", "ALL": "Allstate Corp.", "ARE": "Alexandria Real Estate Equities, Inc.", "WELL": "Welltower Inc.", "GDP": "Goodrich Petroleum Corp."}
N._INDEX.update(at=N.index(FILERS), names=FILERS)

NAMED = [
    ("JPMorgan's bankers for the ultra rich are getting a small army of AI agents", ["JPM"]),
    ("US judge blocks New York City delivery driver protection law in win for Amazon, Uber", ["AMZN", "UBER"]),
    ("Stocks making the biggest moves Wednesday: Hub Group, Disney, SpaceX, rare earth miners & more", ["HUBG", "DIS"]),
    ("Alphabet Just Changed AI Forever (NASDAQ:GOOG)", ["GOOGL"]),
    ("Gevo (GEVO) shares jump", ["GEVO"]), ("$HUBG falls", ["HUBG"]),
    ("Target shares rise 7% as retailer posts best sales growth in five years", ["TGT"]),
    ("P&G Is Watching Store Shelves to Keep Products in Stock", ["PG"]),
    ("Macy's stock drops 15%", ["M"]), ("Massive AT&T data breach to cost carrier $371M", ["T"]),
    ("Altria and Japan Tobacco raise Imperial Brands bid", ["MO", "2914.T", "IMB.L"]),
    ("SAP targets French AI start-up", ["SAP.DE"]), ("Société Générale cuts jobs", ["GLE.PA"]), ("LVMH and L'Oréal gain", ["MC.PA", "OR.PA"]),
    ("Nomura hikes Tesla target price", ["TSLA", "8604.T"]),                       # the broker is only the voice
    ("Clean Energy Fuels Announces New Station Deals", ["CLNE"]), ("Energy Fuels raises output", ["UUUU"]),      # the longer name is the one meant
    ("Intel shares jump", ["INTC"]), ("Block shares fall", ["XYZ"]), ("Visa profit rises", ["V"]), ("Freeport cuts copper guidance", ["FCX"]),
    ("Visa stock rises", ["V"]), ("Block stock falls after earnings", ["XYZ"]), ("Intel Chairman Yeary to Step Down", ["INTC"]), ("Trump says U.S. Intel stake is worth $50 billion", ["INTC"]),
    ("Critical Metals Corp. shares surge", ["CRML"]), ("Critical Metals stock doubles", ["CRML"]), ("Why Critical Metals stock doubled", ["CRML"]), ("Miners: Critical Metals shares jump", ["CRML"]), ("Visa cuts 1,400 jobs", ["V"]), ("Visa Cuts Outlook as Spending Slows", ["V"]), ("Block Cuts Nearly Half Its Staff", ["XYZ"]), ("Trump Eyes Critical Metals Stock", ["CRML"]),
    ("What's Going On With Critical Metals Stock?", ["CRML"]), ("Visa Cuts Interchange Fees", ["V"]), ("Visa cuts 400 jobs", ["V"]), ("Block cuts $300mn of costs", ["XYZ"]), ("Visa cuts revenue forecast", ["V"]), ("Block Cuts Profit Forecast", ["XYZ"]),
    ("Payments: Visa cuts 5% of staff", ["V"]), ("Jack Dorsey's Block cuts nearly half its staff", ["XYZ"]), ("Intel Director Lip-Bu Tan Quits Board", ["INTC"]), ("Intel Chief Executive Lip-Bu Tan speaks", ["INTC"]), ("Freeport-McMoRan cuts guidance", ["FCX"]),
    ("Shell to Exit Silicon Ranch", ["SHEL"]), ("BP, Gabon Sign Preliminary Deal", ["BP"]),
    ("C3.ai shares rise on enterprise software demand", ["AI"]),
    ("C3.ai (NYSE: AI) beats estimates", ["AI"]),
    ("$AI jumps after contract win", ["AI"]),
    ("ServiceNow (NYSE: NOW) raises outlook", ["NOW"]),
    ("ON Semiconductor (NASDAQ: ON) cuts forecast", ["ON"]),
]
for title, want in NAMED:
    check(N.named(title) == want, f"{title!r}: {N.named(title)} is not {want}")

NOBODY = ["Trump says tariffs stay", "On Wednesday, stocks climb", "Nasdaq slips 1%", "Fed strategy review ends", "Climb in yields unsettles bonds", "Amazon rainforest fires reach a record",
          "Apple pie recipe", "US visa rules tighten", "Inflation target missed again", "Roadblock at the border: block by block", "Doug Ford to meet Carney", "Michelin stars for Lyon",
          "Principal Figures of Financial Institutions (Nov.)", "How W. P. Carey scholarship reaches decision-makers", "ADP payrolls rise by 40,000", "S&P Global PMI falls to 49", "Lloyds Metals signs term sheet",
          "FERC authorizes Freeport LNG to raise output", "Warner plans AI focus as Senate Intel Committee chair", "House Intel Chair Seeks Briefing", "Iceland Eyes Greenland's Critical Metals", "H-1B Visa Workers Face New Fee",
          "Intel Chief Gabbard Testifies", "Core Critical Metals Corp. Announces Drilling", "US Critical Metals Corp. Completes Survey", "GOP Intel chair Burr under fire", "Intel Chairman Adam Schiff: no deal", "Arrivals Tumble After Visa Cuts", "U.S. Visa Cuts Spark Questions", "Student Arrivals Tumble After Visa Cuts in US", "Trump Visa Cuts Hurt Universities", "UK Visa Cuts Hit Care Homes", "U.S. Critical Metals Corp. Completes Survey",
          "Intel Vice Chair Warner Demands Answers", "Intel Vice Chairman Rubio Warns on China", "Intel Director Gabbard Fires Two", "Intel Ranking Member Himes Objects", "Intel Chair Resigns Over Leak", "Former Intel Chairman Retires From Congress",
          "Intel Vice-Chair Warner Demands Answers", "Top Intel Democrat Himes Objects", "Intel Democrats Demand Answers", "Intel Republicans Split", "UK Visa Cuts Target Students",
          "Trump Visa Cuts Over Gaza Protests Spark Lawsuit", "UK Visa Cuts Fees for Scientists", "Visa Cuts Threaten Jobs", "Trump's Visa Cuts Over 1,000 Students",
          "Golden Miner Critical Metals Corp. Starts Drilling", "Japan to Buy Critical Metals Stock for Emergencies", "US Intel Shows Troop Moves", "US Raises Visa Bond Requirement", "Freeport, Texas chemical fire kills two", "Democrats Block Dividend Tax", "Judge to Block Sales of Seized Oil", "Court Could Block Stock Sale", "Fuel shell companies fined", "intel agencies warn", "hub group of cities meets", "GEVO", "Pimco Dynamic Income Fund pays", "3M Treasury yield falls", "CEO (CEO) named",
          "Speech by Governor UEDA at the Meeting of Councillors of Keidanren (AI and Japan's Economy)",
          "Artificial Intelligence (AI) and productivity growth",
          "Information Technology (IT) spending slows across Europe",
          "Central bank policy (ALL) review published",
          "Inflation outlook (NOW) faces renewed pressure",
          "Gross Domestic Product (GDP) revised higher",
          "Onshore wind capacity (ON) expands in Q3",
          "Commercial real estate (ARE) vacancy rises",
          "Sovereign wealth outlook (WELL) for 2027",
          "European Union (EU) trade talks resume",
          "United Kingdom (UK) gilts steady",
          "Prime Minister (PM) outlines budget",
          "Personal computer (PC) shipments fall",
          "Washington (DC) budget impasse deepens",
          "Intellectual property (IP) rules tighten",
          "Human resources (HR) software slows",
          "Trade talks with United States (USA) resume",
          ""]
check("USA" in N.PAREN_SKIP, "USA excluded from bare parenthesized ticker matching")
for title in NOBODY:
    check(N.named(title) == [], f"{title!r} names nobody, got {N.named(title)}")

check(len(N.named("Apple, Microsoft, Nvidia, Tesla, Netflix, Boeing, Walmart and Pfizer rise")) == N.MOST, "a list of movers stops at the limit")
check(N.named("Results are in", extra=["GOOG"]) == ["GOOGL"], "a symbol already known is kept, as its main share class")
check(N.company_name("AAPL") == "Apple" and N.company_name("HUBG") == "Hub Group, Inc." and N.company_name("ZZZ") == "", "shown names")
blank = [e for e in N.re.split(r"[|\n]", N.NAMED.strip()) if not e.partition("=")[2]]
check(not blank, f"every hand-checked symbol has a name: {blank}")

# The SEC's list loads beside the request; when it fails, the hand-checked names go on and the SEC is not asked at every card
N._INDEX.update(at={}, names={})
N._LOADED[:] = [0.0, 0.0]
calls = []
with patch.object(N, "_filers", side_effect=lambda: calls.append(1) or (_ for _ in ()).throw(C.CompositeError("down"))):
    N.load()
check(N.named("Nvidia and Hub Group rise") == ["NVDA"] and calls == [1], "without the SEC list")
started = []
with patch.object(N.threading, "Thread", side_effect=lambda **kw: started.append(kw) or type("T", (), {"start": lambda self: None})()):
    N.warm(), N.warm()
check(len(started) == 1, "one try in ten minutes")

done("test_news_companies")
