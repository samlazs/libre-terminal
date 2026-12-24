"""Themes the news cards can follow (rates, macro data, credit, technology, energy, geopolitics) and the words a
regional monitor accepts from feeds in its own language. Data only: matching and ranking stay in news.py."""

import re

# feeds written in another language than English (their headlines are also read with LOCAL_TERMS)
FEED_LANG = {"handelsblatt": "de", "tagesschau": "de", "destatis": "de"}

# An ambiguous word counts only next to a context word, and never confirms itself (no word is in both lists).
_OIL_CONTEXT = ["price", "prices", "market", "markets", "supply", "demand", "output", "Saudi", "Russia", "Russian", "Iran", "Iranian", "Gulf",
                "futures", "producers", "exports", "falls", "rises", "jumps", "tanker", "tankers", "drilling"]
TOPIC_DEF = {
    "rates": dict(
        name="Rates & central banks",
        terms=["Federal Reserve", "central bank", "central banks", "central banker", "central bankers", "interest rate", "interest rates", "rate hike",
               "rate hikes", "rate cut", "rate cuts", "rate increase", "rate increases", "rate decision", "policy rate", "key rate", "monetary policy",
               "Treasury yields", "Treasury yield", "Treasuries", "Treasury bonds", "Treasury notes", "Treasury auction", "bond yields", "bond yield",
               "bond market", "government bonds", "government bond", "sovereign bonds", "sovereign debt", "yield curve", "gilts", "gilt yields", "Bunds",
               "Bund yields", "JGB", "JGBs", "quantitative tightening", "quantitative easing", "mortgage rates", "European Central Bank",
               "Bank of England", "Bank of Japan", "Bank of Canada", "Reserve Bank of Australia", "Reserve Bank of India", "People's Bank of China",
               "Swiss National Bank", "Riksbank", "Norges Bank", "Bank Rate", "Lagarde", "Ueda", "Macklem"],
        case_terms=["Fed", "FOMC", "ECB", "BOJ", "BoJ", "BoE", "BoC", "PBOC", "PBoC", "RBA", "RBNZ", "SNB"],
        ambiguous=["RBI"], context=["rupee", "repo", "India", "Indian", "rate", "rates", "liquidity", "governor"],      # also a restaurant group
        feeds=["fed", "fed_speech", "ecb", "boe", "boj", "boc", "snb", "riksbank", "bloomberg_econ", "bloomberg", "wsj_econ", "wsj_markets",
               "cnbc_econ", "ft_markets", "ft", "economist", "investinglive", "mw"],
        query="central bank rates OR Treasury yields OR bond yields",
        # a central bank names itself in every release (enforcement, mergers, appointments): only a policy item counts
        official_kind="policy"),
    "macro": dict(
        name="Macro data",
        terms=["inflation", "deflation", "consumer prices", "producer prices", "payrolls", "jobs report", "jobless claims", "unemployment", "retail sales",
               "industrial production", "industrial output", "factory orders", "factory activity", "durable goods", "housing starts", "home sales",
               "trade balance", "trade deficit", "trade surplus", "current account", "consumer confidence", "consumer sentiment", "business confidence",
               "economic growth", "growth forecast", "growth forecasts", "recession", "wage growth", "job openings", "personal income", "consumer spending",
               "gross domestic product", "Tankan", "balance of payments", "international trade in goods", "international transactions",
               "construction spending", "new residential construction", "retail and food services", "wholesale inventories", "retail inventories",
               "trade inventories", "shipments, inventories", "monetary developments"],
        case_terms=["CPI", "PCE", "PPI", "GDP", "PMI", "ISM", "JOLTS", "HICP", "Ifo", "ZEW"],
        ambiguous=["exports", "imports", "economy", "hiring"],
        context=["growth", "grew", "shrank", "shrinks", "contracted", "expands", "expanded", "slows", "slowed", "surged", "slumps", "estimates",
                 "forecast", "quarter", "annual", "November", "December", "January", "October"],
        exclude=[r"current account balances by sector"],
        feeds=["bea", "census", "ons", "destatis", "ecb_stats", "fed", "bloomberg_econ", "wsj_econ", "cnbc_econ", "ft", "ft_markets", "economist",
               "investinglive", "mw", "nyt"],
        query="inflation data OR GDP OR payrolls OR PMI"),
    "credit": dict(
        name="Credit",
        terms=["credit spread", "credit spreads", "credit market", "credit markets", "credit quality", "corporate bond", "corporate bonds",
               "high-yield bond", "high-yield bonds", "junk bond", "junk bonds", "junk-rated", "investment-grade",
               "leveraged loan", "leveraged loans", "leveraged buyout", "private credit", "direct lending",
               "debt", "bond sale", "bond sales", "bond deal", "bond deals", "bond offering", "bond offerings", "bond issuance", "convertible bonds",
               "collateralized loan", "asset-backed", "credit default swap", "credit default swaps", "S&P Global Ratings", "credit rating", "credit ratings", "bankruptcy",
               "Chapter 11", "insolvency", "creditors", "bondholders", "loan losses", "delinquencies"],
        case_terms=["CLO", "CLOs", "CDS", "BDC", "BDCs", "CMBS", "LBO"],
        ambiguous=["Moody's", "Fitch", "default", "defaults", "defaulted", "downgrade", "downgrades", "downgraded"],
        context=["credit", "bond", "bonds", "junk", "loan", "loans", "lender", "lenders", "sovereign", "rating"],
        exclude=[r"credit cards?\b.{0,30}\b(rewards|points|cash back|offers?)", r"default (settings?|browser|search engine)",
                 r"\b(debt ceiling|national debt|student debt|medical debt|credit card debt)\b",
                 r"\b(I|my|we|our|your)\b.{0,40}\bdebts?\b", r"\bdebt[- ]free\b"],
        feeds=["bloomberg", "bloomberg_econ", "wsj_markets", "ft_markets", "ft_companies", "ft", "cnbc_fin", "mw", "investinglive", "nyt", "prn_fin"],
        query="corporate bonds OR private credit OR credit spreads OR leveraged loans"),
    "tech": dict(
        name="Technology & AI",
        terms=["artificial intelligence", "generative AI", "semiconductor", "semiconductors", "chipmaker", "chipmakers", "chip maker", "chip makers",
               "chip stocks", "chip exports", "chip curbs", "chip export", "data center", "data centers", "data centre", "data centres", "cloud computing",
               "software stocks", "software maker", "cybersecurity", "cyberattack", "cyberattacks", "cyber attack", "cyber attacks", "ransomware",
               "Big Tech", "tech stocks", "quantum computing", "Nvidia", "TSMC", "ASML", "Broadcom", "Micron", "Qualcomm", "SK Hynix",
               "Samsung", "DeepSeek", "Microsoft", "Google", "Alphabet", "Palantir", "CoreWeave", "SoftBank"],
        case_terms=["AI", "GPU", "GPUs", "HBM", "LLM", "LLMs", "AMD", "SaaS"],
        ambiguous=["Apple", "Amazon", "Meta", "Oracle", "Intel", "chips", "chip"],
        context=["iPhone", "iPhones", "cloud", "software", "apps", "app", "devices", "antitrust", "servers", "platform", "platforms", "export", "factory",
                 "shortage", "memory", "smartphone", "smartphones", "earnings", "shares", "jobs", "layoffs", "profit", "deal", "CEO", "data"],
        feeds=["bloomberg_tech", "wsj_tech", "ft_tech", "cnbc_tech", "bloomberg", "wsj_markets", "ft_companies", "cnbc", "nyt", "mw", "scmp", "prn_tech"],
        query="semiconductors OR artificial intelligence OR data centers"),
    "energy": dict(
        name="Energy & power",
        terms=["crude", "crude oil", "oil price", "oil prices", "Brent", "OPEC", "OPEC+", "oil output", "oil production", "oil exports", "oil supply",
               "oil demand", "oil and gas", "natural gas", "gas prices", "gas storage", "gas supplies", "Henry Hub", "liquefied natural gas", "refinery",
               "refineries", "refiners", "gasoline", "diesel", "shale", "electricity", "power grid", "power grids", "power plant", "power plants",
               "power prices", "power demand", "power generation", "blackout", "blackouts", "nuclear power", "nuclear plant", "nuclear reactor",
               "nuclear reactors", "uranium", "solar", "wind farm", "wind farms", "offshore wind", "renewables", "renewable energy", "battery storage",
               "energy prices", "energy bills", "energy crisis", "energy security", "energy stocks", "coal", "Strait of Hormuz", "Hormuz"],
        case_terms=["WTI", "EIA", "IEA", "LNG", "SPR", "TTF", "FERC", "ERCOT", "PJM"],
        ambiguous=["oil"], context=_OIL_CONTEXT,
        exclude=[r"palm oil", r"olive oil", r"cooking oil", r"oil paint", r"essential oils?\b", r"cod liver", r"blackout (period|dates?)", r"Vin Diesel",
                 r"solar (eclipse|system|flares?|storms?)"],
        feeds=["eia", "eia_press", "oilprice", "rigzone", "bloomberg", "wsj_markets", "ft_markets", "ft_companies", "cnbc", "investinglive", "mw"],
        query="oil prices OR natural gas OR electricity grid OR nuclear power"),
    "geopolitics": dict(
        name="Geopolitics & trade",
        terms=["tariff", "tariffs", "sanctions", "sanctioned", "embargo", "export controls", "export control", "export curbs", "export ban", "export bans",
               "export restrictions", "chip curbs", "trade war", "trade deal", "trade deals", "trade talks", "trade agreement", "trade pact", "trade dispute",
               "trade tensions", "trade ties", "trade policy", "trade policies", "World Trade Organization", "Section 301", "Section 232", "ceasefire",
               "airstrike", "airstrikes", "air strikes", "missile", "missiles", "invasion", "naval blockade", "geopolitical", "geopolitics", "Ukraine",
               "Taiwan Strait", "Red Sea", "Strait of Hormuz", "Houthi", "Houthis", "Hezbollah", "Hamas", "Gaza", "West Bank", "Kremlin"],
        case_terms=["NATO", "USMCA", "WTO", "G7", "G20"],
        ambiguous=["China", "Russia", "Iran", "Taiwan", "Israel", "North Korea", "Venezuela", "war"],
        context=["curbs", "military", "troops", "attack", "attacks", "strikes", "drone", "drones", "summit", "retaliate", "retaliation",
                 "restrictions", "nuclear", "peace", "truce", "tensions", "defense", "defence", "export", "exports"],
        exclude=[r"\b(energy|electricity|water|feed-in|roaming|mobile|broadband) tariffs?\b", r"\bhome invasion\b",
                 r"\b(NBA|NFL|MLB|NHL|pitcher|quarterback|striker|midfielder|goalkeeper|outfielder|shortstop)\b"],
        feeds=["bloomberg_politics", "bloomberg", "bloomberg_econ", "wsj_econ", "ft", "cnbc", "cnbc_econ", "nyt", "bbc", "euronews", "scmp", "economist"],
        query="tariffs OR sanctions OR export controls OR trade talks"),
}

# Word starts, so compounds count (Zins -> Zinsentscheid, Zinsen). They are read only in headlines of a German feed:
# "Chip" would otherwise find "Chipotle". The second list holds whole words and compound ends.
_DE = {
    "rates": (["Zins", "Leitzins", "Bauzins", "Notenbank", "Zentralbank", "Geldpolitik", "Staatsanleihe", "Bundesanleihe", "Bundesbank", "Renditen"], ["EZB", "Fed"]),
    "macro": (["Inflation", "Erzeugerpreis", "Verbraucherpreis", "Großhandelspreis", "Einfuhrpreis", "Importpreis", "Konjunktur", "Rezession", "Wirtschaftswachstum", "Wirtschaft schrumpf", "Wirtschaft wächst",
               "Bruttoinlandsprodukt", "Arbeitslos", "Arbeitsmarkt", "Erwerbstätig", "Reallöhne", "Außenhandel", "Exporte", "Importe", "Auftragseing",
               "Industrieproduktion", "Produktion im", "Einzelhandelsumsatz", "Baugenehmigung", "Gastgewerbeumsatz", "Insolvenzen im"],
              ["BIP", "Ifo", "ZEW"]),
    "credit": (["Unternehmensanleihe", "Anleihe", "Insolvenz", "Gläubiger", "Kreditausf", "Kreditmarkt", "Kreditw", "Ramsch", "Umschuldung", "Ratingagentur"], []),
    "tech": (["Künstliche Intelligenz", "Künstlicher Intelligenz", "Halbleiter", "Chip", "Rechenzentr", "Cyberangriff", "Softwarekonzern", "Softwareaktie", "KI-"], ["KI", "Software", "Nvidia"]),
    "energy": (["Ölpreis", "Rohöl", "Erdgas", "Gaspreis", "Strompreis", "Stromkosten", "Stromnetz", "Energiepreis", "Energiekosten", "Kernkraft",
                "Atomkraft", "Windkraft", "Solar", "Spritpreis", "Wasserstoff"], ["Strom", "Benzin", "Diesel", "OPEC"]),
    "geopolitics": (["Zölle", "Zollstreit", "Sanktion", "Handelsstreit", "Handelskrieg", "Handelsabkommen", "Exportkontroll", "Exportbeschränk",
                     "Ukraine", "Waffenruhe", "Geopolit"], ["Nato"]),
}
_DE["market"] = ([s for stems, _ in _DE.values() for s in stems]
                 + ["Börse", "Aktie", "Goldpreis", "Anleger", "Marktbericht", "Kursgewinn", "Kursverlust", "Kurssturz", "Quartalszahl", "Gewinnwarnung",
                    "Umsatz", "Übernahme", "Fusion", "Vorstandschef", "Warnstreik", "Stellenabbau", "Investoren", "Bankenaufsicht", "Dividende"],
                 [w for _, words in _DE.values() for w in words] + ["Kurse", "Wall Street"])


def _de_rx(stems, words):
    parts = ["(?:" + "|".join(sorted(map(re.escape, stems), key=len, reverse=True)) + r")\w*"]
    if words:
        parts.append("(?:" + "|".join(map(re.escape, words)) + r")(?!\w)")
    return re.compile(r"(?<!\w)(?:" + "|".join(parts) + ")")


# region (the monitor's feeds choice) -> what its English-language feeds call market news and the world list does not
_EN_REGION = {
    "ca": ["Bank of Canada", "loonie", "Canadian dollar", "Statistics Canada", "StatCan", "Canadian economy", "Canada's economy", "CUSMA", "oilsands",
           "Trans Mountain", "Keystone XL", "housing market", "home sales", "mortgage rates", "debt restructuring", "big banks"],
    "uk": ["Bank of England", "Bank Rate", "Monetary Policy Committee", "UK economy", "house prices", "mortgage rates", "pound", "Ofgem", "energy price cap",
           "retail sales", "business investment", "foreign direct investment", "public sector finances", "labour market"],
    "jp": ["Tankan", "Corporate Goods Price Index", "Services Producer Price Index", "Flow of Funds", "Money Market Operations", "Real Exports",
           "Consumption Activity Index", "Outlook for Economic Activity"],
    "asia": ["Nifty", "Nifty 50", "Bank Nifty", "rupee", "Reserve Bank of India", "PBOC", "renminbi", "home prices", "property developers", "private debt",
             "HKMA", "Kosdaq", "ringgit", "rupiah", "baht", "offshore yuan"],
}
_EN_REGION["asia"] += _EN_REGION["jp"]


def local_terms(subject, region=""):
    """{language: regex} read besides the subject's own terms. A theme always reads its German words in the German feeds;
    the whole market reads local words only on a regional monitor, so they do not fill the world one."""
    out = {}
    if subject in TOPIC_DEF or subject in _DE and region == "ea":
        out["de"] = _de_rx(*_DE[subject])
    if subject == "market" and region in _EN_REGION:
        words = sorted((re.escape(t).replace(r"\ ", r"[\s-]") for t in _EN_REGION[region]), key=len, reverse=True)
        out["en"] = re.compile(r"(?<!\w)(?:" + "|".join(words) + r")(?!\w)", re.I)
    return out
