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

NAME_SUFFIX = re.compile(r"[,.]?\s+(inc|incorporated|aktiengesellschaft|corp|corporation|co|company|companies|ltd|limited|plc|ag|se|sa|nv|n\.v|s\.a|spa|s\.p\.a|ab|asa|oyj|a/s|"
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
# A longer name's first word that names something else in a headline (Texas Democrats, Tokyo stocks, Deutsche Aktien, Morgan Freeman)
# or several listed companies (Siemens Energy, Mitsubishi Heavy): the whole name is needed.
FIRST_WORDS = GENERIC_PREFIXES | set("""
    africa african alabama alaska america arabian argentina arizona arkansas asian athens atlanta austin australia australian austria austrian
    baltic bangkok barcelona beijing belgian belgium berlin bombay boston brazil brazilian bristol britain brussels buffalo calgary california
    cambridge canada carolina charleston chicago chile chinese cincinnati cleveland colombia colorado columbia columbus copenhagen dallas danish
    delaware delhi denver detroit deutsche deutscher deutsches devon dover dubai dublin dutch edinburgh england english essex europe european finland
    finnish florida france frankfurt french geneva georgia german germany greece greek hamburg hartford hawaii hawaiian helsinki houston idaho
    illinois india indian indiana indonesia ireland irish israel israeli istanbul italian italy japan japanese jersey kansas kentucky korea korean
    kuwait lisbon london louisiana luxembourg macau madrid maine malaysia manila maryland melbourne memphis mexican mexico miami michigan milan
    minnesota mississippi missouri montana montreal mumbai munich nebraska netherlands nevada nippon nordic norfolk norway norwegian oklahoma
    ontario oregon osaka ottawa oxford paris pennsylvania philadelphia phoenix pittsburgh poland polish portland portugal prague quebec
    richmond russia russian saudi scottish seattle seoul shanghai shenzhen singapore spain spanish stockholm sweden swedish swiss sydney taipei
    taiwan tampa tennessee texas thailand tokyo toronto turkey turkish utah vancouver vienna vietnam virginia warsaw washington wisconsin wyoming
    york yorkshire zurich
    alexander allen andrew anthony arthur avery baker blake brown bruce butler campbell carter charles clark clarke cohen collins cooper craig
    daniel david davis douglas duncan edison edwards elliott ferguson fisher foster francis franklin frank fraser george gibson gordon graham grant
    hamilton harris harrison harvey henry howard hughes hunter jackson jacob jacobs james johnson jones joseph kelly kennedy lawrence leonard lewis
    lincoln louis lucas marcus martin mason matthews maxwell michael miller mitchell morgan morris murphy murray nelson newman nicholas oliver oscar
    owens parker patrick peter philip philips phillips pierce porter powell ralph raymond reynolds richard robert roberts robinson roger rogers russell
    ryder samuel sanders scott shaw simon simpson smith spencer stanley stephens steven stevens stewart stuart taylor thomas thompson tyler vincent
    walker wallace walter warner warren watson wells wesley weston william williams willis wilson wright
    mitsubishi mitsui siemens sumitomo
    academy access active advance agricultural airport analog artificial asset associated automatic aviation bancorp banco bankers banking banque beach
    better beyond bridge bright broad brothers builders building business carbon cardinal career casino castle center central century charter chemical
    children choice church citizens clean clear clinical cloud coffee college commerce common commonwealth computer construction consumer container
    corporate country county court credit cross crown daily defense delivery design direct discount double dragon dream drive early earth eight
    electronic emergency emerging empire employers energy engine entertainment equity every exchange express extra family federated field fifth film final
    finance first flight flood focus force foreign forest forward foundation founders fourth freedom fresh frontier funding fusion gaming genuine giant glass
    globe golden grand green ground growth guardian heart heavy heritage high historic holiday horizon hotel house human ideal impact imperial income independence
    independent industries information infrastructure innovative inside insurance integrated intelligent interactive internet investment investors iron island
    justice king kings labor laboratory lake lakes lamb land large laser leading learning legal leisure level light lighting little local logic long lucky
    luxury machine magic major marathon marine market markets master material medical merchants metal metals metro micro microchip middle military mineral mining
    mobile model modern money monster morning mortgage mother motor mountain movie mutual nation native natural network networks nine north northeast northwest novel
    nuclear ocean office online optical options orange organic original outdoor parent partners party patient patriot payment peoples perfect performance
    permanent personal petroleum philippine physical pilot pioneer planet plastic police policy popular power precision preferred prescription president price pride private
    professional profit progress property public quality quantum quest quick radio rail railroad rainbow range rapid ready realty record red regency
    regional regions reliance remote renewable rental republic reserve resource restaurant restaurants retail revolution right river rocket royal rural safety sales
    savings school science scientific search season second secure security select semiconductor senior series service seven share ship short sierra signal
    simple simply sister small smart social society société solid sound source south southeast southwest space spark special speed spirit sport
    sports spring staff standard state states steel stock stone store storm strategy stream street strong student studio sugar summer summit super superior
    supply support surgery sustainable switch system table talent target taxes teacher technologies telephone third thousand three tiger timber title
    tobacco today total touch tower tractor trade trading train training transport travel travelers treasury triple truck trucks trust twelve twenty ultra
    union unique university upper urban utility valley value vehicle venture victory video vision visual vital voice waste watch water waters wealth weather
    wedding weekly welcome west whole window winter wireless women wonder wood woods world worldwide young youth zero
""".split())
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


def written(name):
    """A name as headlines write it: as listed, with capitals, or all in capitals."""
    return list(dict.fromkeys([name, " ".join(w[:1].upper() + w[1:] for w in name.lower().split()), name.upper()]))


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
    if first != n and len(first) >= 5 and first.casefold() not in FIRST_WORDS:
        return [n, first]
    return [n]


def company_terms(base, full, name, names):
    """Keep legal names and explicit listings distinct from bare uppercase symbols."""
    extra, context = KNOWN.get(full, KNOWN.get(base, ([], [])))
    terms, ambiguous, phrases = [], [], []
    for alias in names[:1] + extra:
        if alias.upper() == base and (len(base) < 3 or base in WORD_TICKERS):
            # Stripping a suffix can turn a distinctive name into the blocked ticker (Arm Holdings).
            if name and name.strip().upper() != base:
                terms.append(name.strip())
        elif alias.upper() == base and len(base) <= 4:
            continue  # matched only by the case-sensitive ticker pattern below
        elif plain_phrase(alias):
            phrases.extend(written(alias))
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
    for first in names[1:]:                    # a first word is the company only as a name is written (Cadence, not the cadence of cuts)
        bare.extend(written(first))
    return dict(terms=terms, ambiguous=ambiguous, context=context + GENERIC_CONTEXT, verified=verified, case_terms=bare, phrases=phrases)
