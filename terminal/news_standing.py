"""Whether a headline is news about the company it names.

A search for a company brings quote pages, warrants with its name, traders' winnings, stolen cars and tickets. A list of what
is junk never ends, so the question is asked the other way round: a story stands among the news only on proof. Something
happened (an event word, the press, an authority, or two publishers with the same story), and it happened to this company.
Everything else keeps its place below, and a line that says nothing of the company at all is left out.
"""

import re

NEWS, BESIDE = 1, 0

# ------------------------------------------------------------------ lines that say nothing: left out
# what a page about a listing is made of, once the company's own name is taken away
PAGE_WORDS = set("""
    stock stocks share shares aktie aktien action actions accion acciones azione azioni aandeel aktier quote quotes kurs kurse chart charts price prices news
    latest profile company companies people overview statistics stats financials financial statements statement summary history historical data information sec filing filings form
    guarantor issuer guaranteed technical fundamental analysis analysen analyse investor relations holdings today live real time key ratios ratio dividend dividends calendar
    options option chain call put calls puts strike expiry expiration etn etf adr ads ord ordinary preferred pfd dep rep series common class the and for from with von und der die das
    inc corp co ltd plc llc sa se ag nv ab as usd eur gbp cad jpy chf nyse nasdaq lse tsx xetra otc market markets stockholders updates update
    im blick auf einen was gibt es neues das wichtigste ueberblick nachrichtenlage nachrichten schlagzeilen neue bei zu
    jan feb mar apr may jun jul aug sep oct nov dec january february march april june july august september october november december
    marketscreener bloomberg reuters yahoo finance wsj performance return returns statistic score scores rating ratings
""".split())
# a security that only carries the company's name: warrants, certificates, structured notes, single bonds, option contracts, coins and tokens
SECURITY = re.compile(
    r"\b[A-Z]{2}[A-Z0-9]{9}\d\b|\b[A-Z]{1,6}\d{6}[CP]\d{8}\b|"                                              # ISIN, option contract
    r"\b(?:\w+-)?(?:Optionsschein\w*|Turbo\w*|Knock-?out\w*|Zertifikat\w*|Faktor-?Zert\w*|Aktienanleihe\w*|Discount-?Zert\w*|Mini-?Future\w*|warrants? (?:on|auf|from)|turbos?|sprinters?)\b|"
    r"\b(?:notes?|ETNs?|certificates?|CDs?)\b.{0,30}\b(?:tied|linked|due|maturing|based) ?(?:to|on)?\b|\b(?:linked|structured|buffer(?:ed)?|barrier|autocallable|callable|contingent|protected|digital) (?:\w+ ){0,3}(?:notes?|ETNs?|securities)\b|"
    r"\b(?:stock forum|bond pool|index fund)\b|\bpoint to point\b|\bprincipal protected\b|\bagency agreement\b.{0,60}\bprogramme\b|\b(?:cash|capital gains) distributions\b|\bsavings account\b|\bmortgage rates\b|\banalyst research\b|\bETF\b.{0,30}\([A-Z-]+\)|\b(?:Pfd|Dep\. ?Shs?)\b|"
    r"\b\d+[/.,]\d+ ?(?:MTN|EMTN|FRN)\b|\bMTN\b.{0,20}\|", re.I)
BOARD = re.compile(r"\bcompany (?:&|and) people\b|\bstock news and headlines\b|[|–—-]\s*[A-Z]{2,12}:[A-Z0-9._]+\s*$|\([A-Z]+:[A-Z0-9]*(?:USD|USDT)(?:\.P)?\)|(?:\b[A-Z.]{1,6},){3}|\bETF\b.{0,40}\b(?:statistics|earnings|holdings|dividend history)\b|\bstrike price\b|\bhistorical prices?\b|\b(?:stock|share) (?:price|quote)s? (?:today|and data|&)|"
                   r"\binteractive chart\b|\b(?:stats|statistics) (?:and|&) head-to-head\b", re.I)
# somebody's trade, a give-away, a shop's offer: the company's name is only what was traded, won or sold
AD = re.compile(r"\b0DTE\b|\b(?:puts?|calls?|straddle|strangle|iron condor|credit spread)\b.{0,40}\b(?:profit|return|trade|opened|bought|sold)\b|[$€£][\d,.]+k?\b.{0,12}\bprofit\b.{0,30}\b(?:min(?:ute)?s?|day|hours?)\b|"
                r"\boptions? (?:whale|spot-on|flow)\b|\bopen interest\b|\bwhale alert\b|\b(?:enter to win|win (?:a |free )?(?:pair|tickets?)|tickets? (?:on sale|giveaway)|giveaway|promo code|coupon|"
                r"best price yet|obituary|(?:current |all-time )?low price|lead plaintiff|class action (?:deadline|reminder)|(?:reminds?|encourages?|alerts?|urges?|notif(?:ies|y)) .{0,80}(?:investors|shareholders|stockholders)|law (?:firm|offices) .{0,60}investors|price drop|lowest price|saves? (?:you )?[$€£]\d+|[$€£]\d+ off|\d+% off|convert \d*\.?\d* ?[A-Z]{3,}|[A-Z]{3,5} to [A-Z]{3,5}:)\b", re.I)

# ------------------------------------------------------------------ lines that are no news of the company: kept below
WEEKDAY = (r"(?:mon|tues|wednes|thurs|fri)day|(?:mon|diens|donners|frei)tag\w*|mittwoch\w*|vormittag\w*|nachmittag\w*|mittag\w*|(?:lun|mar|mercre|jeu|vendre)di|"
           r"(?:premarket|pre-market|after-hours|overnight|session|intraday|today|heute)")
# the share moved, nothing else is said. The price stands on the page
PRICE_MOVE = re.compile(
    r"\b(?:stock|shares?|Aktien?|Aktienkurs|Kurs|titre|action|acciones|azioni|aandeel)\b.{0,60}\b(?:outperforms?|underperforms?|" + WEEKDAY + r"|\d+[- ]Tage-Linie|Kaufsignal|Verkaufssignal|Kursplus|Kursminus|"
    r"ohne Ver(?:ä|ae)nderung|(?:erster|zweiter|dritter|vierter|f(?:ü|ue)nfter) Tag|legt? (?:zu|nach)|gibt nach|gewinnt|verliert|gesucht|gefragt|s(?:ü|ue)dw(?:ä|ae)rts|gest(?:ä|ae)rkt|52[- ]week|"
    r"moving average|trending|gaps? (?:up|down)|gains as|dips?|slips?|rises?|falls?|climbs?|drops?|gestiegen|gefallen|im (?:Plus|Minus)|unver(?:ä|ae)ndert)\b|"
    r"\b(?:rises?|falls?|slides?|slips?|climbs?|drops?|gains?|dips?|jumps?|sinks?|advances?|edges?|inches|closes)\b(?: \w+){0,3} (?:mon|tues|wednes|thurs|fri)day\b|\b(?:bergauf|bergab|Achterbahnfahrt|rutscht ab)\b|\bon Wall Street\b|"
    r"\b(?:top |biggest )?(?:gainers|losers|gap ups?|movers|Fr(?:ü|ue)hmover|Verlierer|Gewinner)\b|\bB(?:ö|oe)rsen-Ticker\b", re.I)
# the line a machine writes of every share every evening: "X slides Wednesday, still outperforms market"
DAILY = re.compile(r"\b(?:mon|tues|wednes|thurs|fri)day, (?:still )?(?:out|under)performs (?:the )?(?:market|competitors|peers)\b", re.I)
CAUSE = re.compile(r"\b(?:after|as|on(?! \w+day)|amid|following|because|due to|nach|wegen|apr(?:è|e)s|tras|dopo|na)\b", re.I)
# a view, a question, a guide, a comparison: written about the share, not reported
VIEW = re.compile(
    r"\?\s*(?:$|[A-Z])|\b(?:here'?s|here are|what (?:it|that|this|you|to|does|we|the)\b|how (?:to|i|much|you|it)|why|should|could|would|might|can you|if you|i'?d|i'?m|my|your|you)\b|"
    r"\b(?:bull|bear|bullish|bearish)\b|\b(?:elliott wave|technical analysis|trading idea|trading idee|forecasting|price target prediction|fair value|valuation|undervalued|overvalued|premium (?:price|business|valuation)|"
    r"turning point|long-term (?:prospects|earnings|growth|investors?)|growth stor(?:y|ies)|investment case|investment thesis|dividend investors|income investors|screen(?:er|s)?\b|momentum|doubters|contrarian|millionaire|"
    r"stands out|in focus|earnings call transcript|don'?t[- ]miss|\d+ (?:things|features|ways|charts)|questions (?:if|whether)|predictions|predicts|isn'?t (?:so )?sure|tipped to|rumou?r(?:s|ed)?|everything .{0,20} (?:is|we)|inside .{0,60}:|breaks down|makes money|turned \$|Kursziel|worth a|worth today|stocks? to|picks?\b|(?:best|top|better) .{0,30}\b(?:stocks?|buys?|shares)|ranked|(?<!strategic )(?<!under )review|test drive|first drive|hands-on|vs\.?|versus|how .{0,20} works|explained|takeaways?|"
    r"lessons?|recap|roundup|round-up|year in review|the story of|from the archives|opinion|editorial|column|podcast|interview|q&a|watch:|video:|photos?:|gallery|"
    r"Einzeltest|Fahrbericht|im Test|Fotostrecke|Analystenstimmen|Kommentar|Meinung|was .{0,30} (?:jetzt|bedeutet)|so viel|warum|wie sich|darauf kommt es|kaufen oder|Kaufkurse|Jahresr(?:ü|ue)ckblick)\b|"
    r"^[\"'\u201c].{30,}[\"'\u201d]|^how\b|\bwarren buffett'?s\b|\bbuffett'?s\b|^(?:analysis|opinion|exclusive interview|watch|video|listen|live)\b|\bset(?:s)? up\b.{0,60}\btest\b", re.I)
# a position or a small dealing in the share: who holds it, not what it does
POSITION = re.compile(
    r"\b(?:holdings?|stakes?|position|shares|stock)\b.{0,40}\b(?:boosted|trimmed|lowered|raised|increased|decreased|reduced|acquired|sold|bought|purchased|cut|lifted|grown) by\b|\b(?:buys?|sells?|acquires?|purchases?|received?|holds?|disposes of) (?:\d[\d,.]*k?|new|additional) (?:shares|stake|position)\b|"
    r"\b(?:acquired|received|sold|bought|purchased) \d[\d,.]*k? shares\b|\b(?:LLC|LP|Advisors?|Wealth|Asset Management|Capital Management|Partners|Trust|Pension|Retirement)\b.{0,50}\b(?:shares|stake|position|holdings?) (?:in|of)\b|"
    r"\bform (?:3|4|144|13[FGD])\b|\bholding\(s\)|\bsubstantial (?:share)?holder\b|\bdirector/PDMR\b|\breports? \d+(?:\.\d+)?% .{0,40}\b(?:holding|stake)\b|\bETF (?:in|out)flow\b|: (?:Buy|Sell|Hold) by\b|\btransaction in own shares\b|\bWpHG\b|\bStimmrechte\b|\bEQS-PVR\b|\bvoting (?:stake|rights)\b|\b(?:CEO|CFO|executive|director|insider|officer)\b.{0,30}\b(?:sold|sells|bought|buys)\b.{0,30}\b(?:stock|shares)\b", re.I)
SHOP = re.compile(r"\b(?:laptop|console|bundle|deal of|for sale|used car|gebraucht\w*|weniger|gestohlen|Unfall\w*|Autodiebe|zerkratzt|besch(?:ä|ae)digt|stehlen|besoffen|recipes?|horoscope|ticket\w*|concert|arena|stadium|saddledome|cent(?:re|er) stage|theatre|marathon|festival|"
                  r"Arena|Konzert|Halle|match report|lineups?|league|playoffs?|scholarships?|club shirt|chance to win|sponsorship|headphones|earbuds|keyboard|scam|smishing|giveaway|contest|stolen|gas station|petrol station|crash(?:es|ed)? into|police|arrested|Polizei|Feuerwehr)\b", re.I)
# the company speaks about others: a bank's call on a stock, its view of the market
OTHERS_VOICE = r"(?: (?:analysts?|strategists?|research|capital(?: markets)?|economists?|desk))?(?:'s \w+)? (?:sees?|says?|expects?|raises?|cuts?|lifts?|lowers?|trims?|hikes?|slash(?:es)?|initiates?|starts?|launches?|upgrades?|downgrades?|reiterates?|maintains?|keeps?|names?|picks?|shakes up|recommends?|predicts?|warns?|forecasts?)\b"
OF_OTHERS = re.compile(r"\b(?:targets?|ratings?|coverage|top picks?|S&P 500|outlook for|forecasts?|to (?:buy|sell|neutral|overweight|underweight|outperform|underperform)|overweight|underweight|stocks?|shares of|economy|GDP|recession|yields?|dollar|gold|oil)\b", re.I)

# ------------------------------------------------------------------ proof that something happened
ACT = re.compile(
    # English
    r"\b(?:acquir\w+|merg\w+|takeover|buyout|bid for|divest\w*|spin[- ]?off|stake|joint venture|partner(?:s|ed|ship)?|agree(?:s|d|ment)|contracts?|orders?|deal|deals|signs?|signed|award(?:s|ed)|wins?|won|"
    r"launch\w*|unveil\w*|introduc\w+|releas\w+|rolls? out|debuts?|announc\w+|reveal\w*|present(?:s|ed)|expand\w*|expansion|opens?|opened|clos(?:es|ed|ure|ures)|builds?|building|to build|invest(?:s|ed|ment|ments|ing)|plants?|factory|factories|"
    r"production|produc(?:es|ed)|deliver(?:s|ed|ies)|shipments?|output|capacity|discover\w*|drill\w*|licen[cs]\w+|approv\w+|clear(?:s|ed|ance)|reject(?:s|ed)|FDA|EMA|trial|phase [123I]+|patent\w*|"
    r"recall\w*|outage|hack\w*|breach\w*|cyber\w*|leak\w*|spill\w*|fire|explosion|accident|strikes?|union|walkout|halts?|halted|suspend\w*|delay\w*|resum\w*|shut\w*|bans?|banned|sanction\w*|tariffs?|probe\w*|investigat\w+|"
    r"lawsuits?|sues?|sued|court|judge|jury|ruling|appeals?|settl\w+|fine[sd]?|penalt\w+|charged|antitrust|regulators?|complaint|"
    r"appoint\w*|names|named|hires?|hired|resign\w*|steps? down|retires|succe(?:ed|ssor)\w*|promot\w+|chief|CEO|CFO|chairman|board|layoffs?|job cuts|cuts? .{0,20}\bjobs|restructur\w+|reorgani[sz]\w+|"
    r"reports?|reported|posts?|posted|results|earnings|profits?|revenues?|sales|guidance|forecasts?|outlook|beats?|misses|warns?|warned|quarter|"
    r"dividends?|buybacks?|repurchas\w+|cancell\w+|bonds?|notes offering|offering|raises?|raised|borrow\w*|refinanc\w+|redeem\w*|IPO|listing|delist\w*|credit rating|upgrad\w+|downgrad\w+|price target|receives a|"
    r"files|filed|plans?|planned|pledg\w+|commits?|targets?|exits?|sells?|sold|to buy|buys|bought|pays?|paid|payments?|secur(?:es|ed)|complet\w+|start(?:s|ed)|begins?|ends?|ended|scraps?|drops? plan|pulls?|withdraw\w*|surpass\w*|record|tops|ramps?|teams? up|joins?|"
    r"amends?|extends?|extension|renew\w*|unit|subsidiary|division|supplier|customers?)\b|"
    # German
    r"\b(?:R(?:ü|ue)ckruf\w*|(?:ü|ue)bern(?:immt|ahme\w*|ehmen)|kauft|verkauft|Verkauf|investiert|Investition\w*|Auftrag|Auftr(?:ä|ae)ge\w*|Gro(?:ß|ss)auftrag|Vertrag|Kooperation|Partnerschaft|Milliarden\w*|Stellen(?:abbau|streich\w*)?|streicht|baut|Werk\w*|"
    r"Produktion\w*|er(?:ö|oe)ffnet|schlie(?:ß|ss)t|schliessung|startet|stoppt|beendet|k(?:ü|ue)ndigt|plant|stellt .{0,40} vor|Vorstand\w*|Aufsichtsrat\w*|Chef\w*|CEO|Finanzchef\w*|ernennt|tritt zur(?:ü|ue)ck|Klage|klagt|Gericht|Urteil|Kartellamt|Ermittl\w*|Strafe|Bu(?:ß|ss)geld|"
    r"Quartal\w*|Umsatz\w*|Gewinn(?!e(?:n|r)?\b)\w*|Verlust|Absatz\w*|Prognose\w*|Ergebnis\w*|Bilanz|Dividende\w*|Aktienr(?:ü|ue)ckkauf\w*|Anleihe\w*|B(?:ö|oe)rsengang|Streik\w*|Warnstreik\w*|Hacker\w*|Cyber\w*|Datenleck|Zulassung|Studie|Zoll|Z(?:ö|oe)lle)\b|"
    # French, Italian, Spanish, Portuguese, Dutch, the Nordic languages
    r"\b(?:acqui(?:ert|sition|re)|rach(?:è|e)te|rachat|c(?:è|e)de|cession|vend|accord|contrat|partenariat|nomme|nomination|d(?:é|e)missionne|r(?:é|e)sultats?|b(?:é|e)n(?:é|e)fice|chiffre d'affaires|ventes|usine|licenciements|suppressions? de postes|plainte|enqu(?:ê|e)te|amende|rappel|gr(?:è|e)ve|lance|ouvre|ferme|investit|OPA|"
    r"acquis(?:isce|ta|izione|ici(?:ó|o)n|i(?:ç|c)(?:ã|a)o)|accordo|contratto|utile|ricavi|risultati|nomina|stabilimento|sciopero|multa|indagine|lancia|investe|cede|compra|adquiere|acuerdo|contrato|beneficios?|ingresos|resultados|f(?:á|a)brica|huelga|demanda|dimite|lanza|invierte|vende|"
    r"lucro|receita|greve|investe|overname|neemt over|winst|omzet|kwartaalcijfers|fabriek|staking|benoemt|k(?:ö|o)per|f(?:ö|o)rv(?:ä|a)rv\w*|s(?:ä|a)ljer|avtal|order|resultat|rapport|vinst|varsel|varslar|utser|k(?:ø|o)ber|opk(?:ø|o)b|aftale|overskud|regnskab|fyrer|kj(?:ø|o)per|kontrakt|tilaus|kauppa|tulos|irtisano\w*)\b", re.I)

LEAD = 60            # a headline names its subject first: later than this the company is a mention


def _bare(title, subj):
    """What a headline says once the company's names, symbols and the words of a quote page are taken away."""
    for rx in (subj.verified, subj.rx, subj.rx_case, subj.rx_phrase, subj.amb):
        if rx:
            title = rx.sub(" ", title)
    title = re.sub(r"\$[^$]{2,60}\$|\([^)]*\)|\[[^\]]*\]|\b[A-Z]{2,12}:[A-Z0-9.]+", " ", title)
    return [w for w in re.findall(r"[^\W\d_]{2,}", title.casefold()) if w not in PAGE_WORDS]


def says_nothing(title, tier, subj):
    """A quote page, a security with the company's name, somebody's trade or an offer: no line of a company's news."""
    if SECURITY.search(title) or BOARD.search(title) or AD.search(title) or DAILY.search(title):
        return True
    said = _bare(title, subj)
    return not said or len(said) == 1 and tier > 2 and not ACT.search(said[0])


def _start(title, subj):
    found = [m.start() for rx in (subj.verified, subj.rx, subj.rx_case, subj.rx_phrase, subj.amb) if rx for m in [rx.search(title)] if m]
    return min(found, default=len(title))


RATES = r"(?: (?:capital(?: markets)?|securities|research|analysts?))? (?:adjusts?|sticks|reiterates?|initiates?|(?:down|up)grades?|assumes|resumes|sets|boosts|maintains|starts)\b"
RATED_BY = re.compile(r"\b(?:ratings?|hold|buy|sell|neutral|overweight|underweight|outperform|underperform|targets?|coverage|(?:up|down)graded|cut|raised)\b.{0,30}\b(?:from|by|at) $", re.I)
# another company that carries the name (a listed bottler or local arm), or somebody who once worked there
OTHER_ONE = re.compile(r"(?: Motor)? (?:India|Pakistan|Nigeria|Ghana|Kenya|Malaysia|Indonesia|Bangladesh|Lanka|Philippines|Vietnam|HBC|Europacific|Consolidated|FEMSA|Bottl\w+|Tsusho|Boshoku|Industries)\b")


def _speaks_of_others(title, subj):
    """'JPMorgan raises Nvidia target': the company is the voice, another one the news."""
    for rx in (subj.rx, subj.rx_case, subj.amb):
        m = rx.search(title) if rx else None
        if m and (OTHER_ONE.match(title[m.end():]) or re.search(r"\b(?:ex|former)[- ]$", title[:m.start()], re.I)):
            return True
    for rx in (subj.rx, subj.rx_case, subj.amb):
        m = rx.search(title) if rx else None
        if m:
            rest = title[m.end():]
            if re.match(RATES, rest, re.I) or RATED_BY.search(title[:m.start()]):
                return True
            if re.match(OTHERS_VOICE, rest, re.I) and OF_OTHERS.search(rest):
                return True
            if re.search(r"\b(?:says?|sees|according to|warns)[: ]\W*$", title[:m.start()], re.I) or re.match(r"(?: Capital(?: Markets)?)?(?:'s)? [A-Z]\w+ (?:says?|sees)\b|(?:'s [A-Z]\w+)\s*$", rest):
                return True
    return False


def standing(title, tier, stage, publishers, subj):
    """NEWS on proof that something happened to this company, BESIDE for everything else. title: folded (news_entities.fold)."""
    if stage in ("preview", "commentary") or VIEW.search(title) or POSITION.search(title) or SHOP.search(title) or _speaks_of_others(title, subj):
        return BESIDE
    if re.search(r"\bAktie\b", title) and not ACT.search(title):
        return BESIDE                                # "SAP-Aktie: ...": the share, unless an event stands beside it
    if PRICE_MOVE.search(title) and not (tier <= 2 and CAUSE.search(title)):
        return BESIDE
    if tier > 2 and _start(title, subj) > min(LEAD, 0.6 * len(title)):
        return BESIDE
    return NEWS if tier <= 2 or publishers >= 2 or ACT.search(title) else BESIDE
