"""Company names, symbol syntax and the evidence needed to match a news headline."""

import re
from enum import IntEnum


class Confidence(IntEnum):
    REJECT = 0
    DRIVER = 1
    CONTEXTUAL = 2
    STRONG = 3
    VERIFIED = 4


# Even capitals are weak evidence in headlines. Explicit ticker notation is still valid.
WORD_TICKERS = set("""
    ALL APP ARE ARM BIG BILL BOX CAR CAT CEO COST DAY DIS FAST FIVE FOR FREE GAS GOOD HAS HIGH HOME
    ICE KEY LIFE LINE LIVE LOW MAIN MAN MORE NET NEW NEXT NICE NOW OFF ONE OPEN OUT PATH PAY PEAK
    PLAY PLUS POST REAL RUN SAFE SAVE SEE SHOP SITE SNOW STAR STEP TEAM TECH TIME TRUE TWO UNIT
    VIEW WAY WELL WIDE WORK YEAR YOU
""".split())

NAME_SUFFIX = re.compile(r"[,.]?\s+(inc|incorporated|corp|corporation|co|company|companies|ltd|limited|plc|ag|se|sa|nv|n\.v|s\.a|spa|s\.p\.a|ab|asa|oyj|a/s|"
                         r"holdings?|group|kgaa|& co|class [a-z]|the)\.?$", re.I)
COMMON_WORDS = {"apple", "shell", "target", "visa", "gap", "block", "snap", "match", "oracle", "alphabet", "meta", "square", "coach", "progressive",
                "southern", "general", "american", "united", "first", "national", "energy", "international", "global", "sun", "amazon", "next", "via",
                "best", "home", "dollar", "public", "carnival", "corning", "ball", "booking", "chevron", "intuitive", "insight", "unity", "zoom", "uber",
                "toast", "celsius"}
GENERIC_PREFIXES = COMMON_WORDS | set("""
    core royal capital standard digital northern eastern western central great new financial consolidated
    advanced allied applied national federal natural enterprise future universal modern public liberty green
    blue black white gold silver red world bank trust industrial commercial british canadian china united
    union regional strategic real star premier principal prime pacific atlantic community technology
    waste management quantum computing solar buy storage electric motors foods steel health care water data software systems services media power
    resources materials
""".split()) | {w.lower() for w in WORD_TICKERS}
# extra aliases and context words a name alone does not give (kept small: the mega-caps with a common-word name)
KNOWN = {
    "AAPL": (["Apple Inc", "Apple's", "Tim Cook", "Apple"], ["iPhone", "iPhones", "iPad", "Mac", "MacBook", "App Store", "Cupertino", "Vision Pro", "Siri", "iOS", "AirPods",
                                                     "Apple Intelligence", "Apple Watch", "Apple TV", "Apple Pay", "Apple Music"]),
    "ARM": (["Arm Holdings"], []),
    "BOX": (["Box Inc"], []),
    "CORZ": (["Core Scientific"], []),
    "CRWV": (["CoreWeave"], []),
    "RY.TO": (["Royal Bank of Canada", "RBC Royal Bank"], []),
    "XOM": (["ExxonMobil", "Exxon Mobil", "Exxon"], []),
    "SHEL": (["Shell plc"], ["oil", "gas", "LNG", "refinery", "Sawan", "BP"]),
    "SAP": (["SAP SE"], []),
    "GOOGL": (["Google", "Alphabet"], []), "GOOG": (["Google", "Alphabet"], []),
    "META": (["Meta Platforms", "Facebook", "Instagram", "WhatsApp", "Zuckerberg"], []),
    "TGT": (["Target Corp"], ["retailer", "stores"]),
    "V": (["Visa Inc"], ["payments", "card"]),
}
GENERIC_CONTEXT = ["shares", "stock", "stocks", "earnings", "revenue", "profit", "CEO", "investors", "analyst", "analysts", "quarter", "results", "guidance",
                   "market cap", "valuation", "deal", "acquisition", "lawsuit", "antitrust", "Aktie", "Aktien", "Konzern", "company"]


# "Quantum Computing Stocks Slide": in a headline with every word in capitals only what follows tells the trade from the company
TRADE = r"(?! (?i:stocks|companies|firms|industry|sector|startups?|makers|providers|costs|prices)\b)"


def plain_phrase(name):
    """Whether a name of several words holds ordinary words only (First Solar, Waste Management, Best Buy)."""
    words = name.casefold().split()
    return len(words) > 1 and all(w in GENERIC_PREFIXES for w in words)


def aliases_from_name(name):
    """'Exxon Mobil Corporation' -> ['Exxon Mobil', 'Exxon']; 'Suncor Energy Inc.' -> ['Suncor Energy', 'Suncor']."""
    n = re.sub(r"\s+", " ", (name or "").replace(" ", " ")).strip()
    n = re.sub(r"^The (?=\S)", "", n)                # "The Home Depot, Inc." is Home Depot in a headline
    prev = None
    while n and n != prev:
        prev = n
        shorter = NAME_SUFFIX.sub("", n).strip(" ,.")
        if shorter.casefold() in GENERIC_PREFIXES and re.search(r"\b(holdings?|group)$", n, re.I):
            break
        n = shorter
    if not n:
        return []
    first = n.split()[0]
    if first != n and len(first) >= 5 and first.casefold() not in GENERIC_PREFIXES:
        return [n, first]
    return [n]


def company_terms(base, full, name, names):
    """Keep legal names and explicit listings distinct from bare uppercase symbols."""
    extra, context = KNOWN.get(full, KNOWN.get(base, ([], [])))
    terms, ambiguous, phrases = [], [], []
    for alias in names + extra:
        if alias.upper() == base and (len(base) < 3 or base in WORD_TICKERS):
            # Stripping a suffix can turn a distinctive name into the blocked ticker (Arm Holdings).
            if name and name.strip().upper() != base:
                terms.append(name.strip())
        elif alias.upper() == base and len(base) <= 4:
            continue  # matched only by the case-sensitive ticker pattern below
        elif plain_phrase(alias):
            phrases.extend(dict.fromkeys([alias, " ".join(w[:1].upper() + w[1:] for w in alias.lower().split()), alias.upper()]))
        elif alias.lower() in GENERIC_PREFIXES - COMMON_WORDS:
            if name and name.strip().casefold() != alias.casefold():
                terms.append(name.strip())
        elif alias.lower() in COMMON_WORDS:
            ambiguous.append(alias)
        else:
            terms.append(alias)

    symbols = {base}
    if re.fullmatch(r"[A-Z0-9]+[.-][A-Z]", base):
        symbols.update((base.replace("-", "."), base.replace(".", "-")))
    verified, bare = [], []
    for symbol in sorted(symbols):
        verified.extend([f"${symbol}", f"({symbol})", f"NASDAQ:{symbol}", f"NYSE:{symbol}", f"TSX:{symbol}"])
        if full != base:
            verified.append(symbol + full[len(base):])
        if len(symbol) >= 3 and symbol not in WORD_TICKERS and not symbol.isdigit():
            bare.append(symbol)
    return dict(terms=terms, ambiguous=ambiguous, context=context + GENERIC_CONTEXT, verified=verified, case_terms=bare, phrases=phrases)
