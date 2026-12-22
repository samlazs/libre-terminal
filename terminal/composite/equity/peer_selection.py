"""Bounded peer discovery and ranking. All evidence is supplied by the caller."""

import datetime as dt
import math
import re
from collections import Counter
from itertools import zip_longest
from urllib.parse import urlsplit

from ..core.num import num

POOL_MAX = 56
FLOOR = .25
WEIGHTS = dict(business=25, classification=20, residual=20, size=15)      # 80 points: what Yahoo can say about any pair
# Evidence only some pairs have. It adds to the score, so that a watched or filed peer never ranks below the same peer without it.
BONUS = dict(affinity=15, filing=5)
STOP = set("""
    a an the of for in at to on and or by as its it is was are with through from also other including
    that which these this their into such well among various formerly known under operates engaged engages
    company companies corporation corp inc limited ltd plc group holdings subsidiaries incorporated founded
    established based headquartered located united states worldwide internationally global markets countries
    provides provide providing offers offer offering products services solutions customers clients business
    businesses segments primarily together develops sells designs delivers across segment operate operates market
    various name names change changed new north america american europe asia country store stores use used uses using
    range related include includes additionally
""".split())
# Yahoo files unrelated businesses together under these labels, so the label alone is weaker evidence.
BROAD = re.compile(r"software|information technology services|internet content|asset management|capital markets|credit services|"
                   r"conglomerates|specialty (?:business|industrial|retail)|biotechnology|shell", re.I)
FAMILIES = {"software", "semiconductor", "semiconductors", "oil", "insurance", "utilities", "drug"}
NON_OPERATING = re.compile(
    r"\b(?:business development compan(?:y|ies)|bdcs?|closed[- ]end(?:ed)? (?:management )?(?:investment )?(?:fund|company)|"
    r"exchange[- ]traded fund|etfs?|spacs?|special purpose acquisition compan(?:y|ies)|blank[- ]check compan(?:y|ies)|"
    r"shell companies|mutual fund)\b", re.I)
# A product list or a past SPAC merger says nothing about the issuer's own mandate.
MANDATE = re.compile(
    r"^\s*(?:(?:\S+\s+){1,12}(?:is|operates as|has elected to be regulated as)\s+)?an?\s+"
    r"(?:(?:externally|internally)\s+managed\s+)?(?:business development company|bdc|"
    r"closed[- ]end(?:ed)? (?:management )?(?:investment )?(?:fund|company)|registered investment company|"
    r"exchange[- ]traded fund|etf|mutual fund|spac|special purpose acquisition company|blank[- ]check company)\b"
    r"(?! (?:manager|provider|sponsor|advis[eo]r|platform|operator)\b)", re.I)
LEGAL_SUFFIX = re.compile(
    r"\b(?:incorporated|inc|corp(?:oration)?|co|company|plc|ag|se|sa|nv|n v|ltd|limited|class [a-z]|ord|"
    r"adr|ads|sponsored|american depositary (?:shares?|receipts?))$")


def is_bank(industry):
    """Yahoo deposit-taking banks, excluding credit services, exchanges and insurers."""
    return bool(re.match(r"\s*banks?\b", str(industry or ""), re.I))


def normalized_name(name):
    name = " ".join(re.findall(r"[^\W_]+", (name or "").casefold()))
    while LEGAL_SUFFIX.search(name):
        name = LEGAL_SUFFIX.sub("", name).strip()
    return name.removeprefix("the ")


GENERIC_NAMES = STOP | set("""
    capital financial trust technology technologies international bank asset management energy resources
    investments investment partners first national american common general industries development systems
    united universal health digital enterprise enterprises network networks power acquisition new york
    apple amazon target visa meta block shell discovery alphabet ford oracle paramount broad
""".split())


def search_name(name):
    """Require at least one distinctive word. A ticker alone is a poor full-text query."""
    phrase = normalized_name(name)
    words = [w for w in phrase.split() if w not in GENERIC_NAMES and w.isalpha()]
    if any(len(w) >= 5 for w in words) or sum(map(len, words)) >= 7:
        return phrase
    return None


def _returns(rows, weekly):
    # Use exactly matching start/end sessions across all three series. A missing
    # session must not pair a two-day stock return with a one-day market move.
    prices = {}
    for day, raw in rows:
        close = num(raw)
        if close is None or close <= 0:
            continue
        try:
            day = dt.date.fromisoformat(day)
        except (TypeError, ValueError):
            continue
        key = day + dt.timedelta(days=(4 - day.weekday()) % 7) if weekly else day
        if key not in prices or day > prices[key][0]:
            prices[key] = day, close
    dates = sorted(prices)
    return {(a, b): prices[b][1] / prices[a][1] - 1 for a, b in zip(dates, dates[1:])
            if not weekly or (b - a).days == 7}


def residual_signal(subject, peer, spy, *, weekly=False):
    """Positive correlation after removing each stock's fitted SPY exposure on the same sample."""
    series = [_returns(rows, weekly) for rows in (subject, peer, spy)]
    periods = sorted(series[0].keys() & series[1].keys() & series[2].keys())[-(52 if weekly else 252):]
    n = len(periods)
    if n < (26 if weekly else 60):
        return None

    def centered(returns):
        mean = sum(returns[p] for p in periods) / n
        return [returns[p] - mean for p in periods]

    def dot(x, y):
        return sum(a * b for a, b in zip(x, y))

    market = centered(series[2])
    variance = dot(market, market)
    if variance < 1e-20:
        return None

    def residuals(returns):
        values = centered(returns)
        beta = dot(values, market) / variance
        return [r - beta * m for r, m in zip(values, market)]

    x, y = map(residuals, series[:2])
    xx, yy = dot(x, x), dot(y, y)
    if min(xx, yy) < 1e-20:
        return None
    rho = dot(x, y) / math.sqrt(xx * yy)
    reliability = min(1, n / (36 if weekly else 180))
    return max(0, min(rho, 1)) * reliability


def issuer_keys(profile):
    cik = str(profile.get("cik") or "").strip().lstrip("0")
    url = (profile.get("company_url") or "").strip()
    try:
        host = (urlsplit(url if "://" in url else "//" + url).hostname or "").removeprefix("www.").rstrip(".")
    except ValueError:
        host = ""
    keys = {"name": normalized_name(profile.get("name")), "host": host, "cik": cik if cik.isdigit() else ""}
    return {(k, v) for k, v in keys.items() if v}


def operating(profile):
    if (profile.get("type") or profile.get("issue_type") or "").upper() not in ("", "EQUITY", "STOCK", "ADR"):
        return False
    name = profile.get("name") or ""
    if re.search(r"\b(?:warrants?|fund|acquisition corp(?:oration)?)\b", name, re.I):
        return False
    return not (NON_OPERATING.search(name) or NON_OPERATING.search(profile.get("industry") or "")
                or MANDATE.match(profile.get("long_description") or ""))


# Yahoo screener region by listing suffix. The U.S. region also carries the ADRs and OTC lines of most large foreign issuers.
REGIONS = dict(TO="ca", V="ca", CN="ca", NE="ca", L="gb", IL="gb", DE="de", F="de", PA="fr", AS="nl", BR="be", SW="ch", MI="it", MC="es",
               LS="pt", VI="at", IR="ie", ST="se", OL="no", CO="dk", HE="fi", WA="pl", T="jp", HK="hk", SS="cn", SZ="cn", KS="kr",
               KQ="kr", TW="tw", TWO="tw", SI="sg", AX="au", NZ="nz", NS="in", BO="in", SA="br", MX="mx", JO="za", TA="il")
PREFERRED = re.compile(r"-P[A-Z]?(?:\.[A-Z]+)?$")
# A depositary product written on another issuer's share: same business, but its cap and currency are not the issuer's own.
RECEIPT = re.compile(r"\b(?:cdr|cedear|drn|bdr)\b", re.I)


def home_region(sym):
    return REGIONS.get(sym.rsplit(".", 1)[1], "us") if "." in sym else "us"


def foreign_receipt(symbol, name="", exchange="", country=""):
    """Canadian Depositary Receipts trade on Cboe Canada (NEO), as do a few genuine Canadian issuers."""
    neo = (exchange or "").upper() == "NEO" or symbol.endswith(".NE")
    return bool(RECEIPT.search(name or "")) or (neo and (country or "") != "Canada")


def screened(sym, base, rows, size, *, limit=24):
    """Issuers of one screened industry, closest in market cap first: {symbol: profile without a description}.

    Rows carry cap_usd and traded_usd (price times volume); size is the subject's cap in USD. One line per issuer: the most traded, with a tenfold preference for the subject's own market, so a Canadian subject
    gets TD.TO and not TD, while a U.S. software company is not taken from its thin Frankfurt line."""
    own, home = normalized_name(base.get("name")), home_region(sym)
    lines = {}
    for r in rows:
        s, name = r.get("symbol") or "", r.get("name") or ""
        cap, issuer = num(r.get("cap_usd")), normalized_name(name)
        if (not s or s == sym or (cap or 0) <= 0 or not issuer or issuer == own or PREFERRED.search(s)
                or s.endswith(".F") or foreign_receipt(s, name, r.get("exchange"))):   # .F: Frankfurt's lines of foreign shares
            continue
        local = home_region(s) == home
        key = (num(r.get("traded_usd")) or 0) * (10 if local else 1), local, s
        if issuer not in lines or key > lines[issuer][0]:
            lines[issuer] = key, cap, r
    order = sorted(lines.values(), key=lambda x: (abs(math.log(x[1] / size)) if size else -x[1], x[0][2]))
    if home != "us":                                  # half the places go to the home market before the global names
        near = [x for x in order if x[0][1] and (not size or abs(math.log(x[1] / size)) < math.log(50))][:limit // 2]
        order = near + [x for x in order if x not in near]
    return {r["symbol"]: dict(name=r.get("name") or "", sector=base.get("sector") or "", industry=r.get("industry") or base.get("industry") or "",
                              market_cap=r.get("market_cap"), currency=r.get("currency"), type="EQUITY", long_description="",
                              company_url=None, exchange=r.get("exchange"), country=None, cik=None)
            for _, _, r in order[:limit]}


def twin(sym, base, rows):
    """The subject's own most traded U.S. line: co-watchers of SAP or SHOP say more about its business than those of SAP.DE."""
    if home_region(sym) == "us":
        return None
    own = normalized_name(base.get("name"))
    lines = [r for r in rows if own and normalized_name(r.get("name")) == own and home_region(r["symbol"]) == "us"
             and not PREFERRED.search(r["symbol"])]
    return max(lines, key=lambda r: (num(r.get("traded_usd")) or 0, r["symbol"]))["symbol"] if lines else None


def candidate_pool(sym, direct, second, lists, filings=None, screen=()):
    """Keep raw edge scores, including return edges. The industry screen comes before filings and both displace list names."""
    pool = {}

    def add(s):
        if s and s != sym and (s in pool or len(pool) < POOL_MAX):
            return pool.setdefault(s, {})
        return None

    for rank, row in enumerate(direct[:10], 1):
        if (edge := add(row["symbol"])) is not None:
            edge.update(rank=rank, raw_score=num(row.get("score")))
    for row in direct[:4]:
        via = row["symbol"]
        if via not in pool:
            continue
        for link in second.get(via, [])[:5]:
            s, score = link["symbol"], num(link.get("score"))
            if s == sym:
                pool[via]["reverse_score"] = score
            elif (edge := add(s)) is not None:
                edge.setdefault("via", {})[via] = score
    for s in screen:
        if (edge := add(s)) is not None:
            edge["industry"] = True
    for s, strength in list((filings or {}).items())[:12]:
        if (edge := add(s)) is not None:
            edge["filing"] = num(strength)
    # Interleave industry and sector lists so a single long response cannot consume all slots.
    listed = set()
    for batch in zip_longest(*lists):
        for s in batch:
            if (edge := add(s)) is not None:
                edge["listed"] = True
                listed.add(s)
                if len(listed) == 20:
                    return pool
    return pool


def _stem(word):
    if len(word) > 4:
        if word.endswith("ies"):
            word = word[:-3] + "y"
        elif word.endswith("s") and not word.endswith(("ss", "us", "is")):
            word = word[:-1]
    if len(word) > 6:
        word = re.sub(r"(?:ing|ed)$", "", word)
    return word.rstrip("e") if len(word) > 4 else word


def _terms(text):
    text = re.sub(r"\bartificial intelligence\b", "ai", text.casefold())
    text = re.sub(r"\bhpc\b", "high performance computing", text)
    text = re.sub(r"\bdata[- ]?cent(?:er|re)s?\b", "datacenter", text)
    words = [_stem(w) for w in re.findall(r"[^\W\d_]{2,}", text) if w not in STOP]
    counts = Counter(words)
    counts.update(a + " " + b for a, b in zip(words, words[1:]))
    return counts


def _vectors(profiles):
    """Sublinear term frequencies and smoothed inverse document frequencies.

    A term only one description uses (a title, a city, a product line) can match nothing. Counting it in the length would
    shrink every cosine: direct competitors with long product lists then scored below .10."""
    docs = {s: _terms(p.get("long_description") or "") for s, p in profiles.items()}
    df = Counter(t for doc in docs.values() for t in doc)
    n = sum(bool(doc) for doc in docs.values())
    vectors = {}
    for s, doc in docs.items():
        weights = {t: (1 + math.log(count)) * (1 + math.log((1 + n) / (1 + df[t]))) for t, count in doc.items() if df[t] > 1}
        norm = math.sqrt(sum(w * w for w in weights.values()))
        vectors[s] = {t: w / norm for t, w in weights.items()}
    return vectors


def _classification(a, b):
    x, y = (re.sub(r"\W+", " ", (p.get("industry") or "").casefold()).strip() for p in (a, b))
    if x and y:
        if x == y or (is_bank(x) and is_bank(y)):
            return .5 if BROAD.match(x) else 1.0
        if x.split()[0].rstrip("s") == y.split()[0].rstrip("s") and x.split()[0] in FAMILIES:
            return .5
        return .2 if a.get("sector") and a["sector"] == b.get("sector") else 0.0
    return None


def _affinity(edge):
    # A direct edge around 0.25 is strong. A two-hop path is weaker even with several intermediaries.
    if edge.get("rank"):
        raw = edge.get("raw_score")
        strength = max(0, raw) / .30 if raw is not None else .5 / math.sqrt(edge["rank"])
        return min(1, strength + (.2 if "reverse_score" in edge else 0))
    if paths := edge.get("via"):
        best = max((v or 0) for v in paths.values())
        return min(.5, .1 * len(paths) + max(0, best))
    return None


def _one_line_each(sym, base, profiles, pool):
    """One listing per issuer with the edges of all its lines, never the subject's own. The subject's market is preferred."""
    own, home, groups, owner = issuer_keys(base), home_region(sym), [], {}
    for s, edge in pool.items():
        keys = issuer_keys(profiles[s]) if profiles.get(s) else set()
        if not keys.isdisjoint(own):
            continue
        group = next((owner[k] for k in keys if k in owner), None)
        if group is None:
            groups.append(group := [])
        group.append((s, edge))
        owner.update((k, group) for k in keys)
    out = {}
    for group in groups:
        best = next((s for s, _ in group if home_region(s) == home), group[0][0])
        merged = {}
        for s, edge in group:
            for k, v in edge.items():
                merged.setdefault(k, v)
        out[best] = merged
    return out


def select(sym, profiles, pool, caps=None, residuals=None, *, limit=10):
    """Rank eligible issuers. Caps use one currency. Optional filing and residual evidence is on [0, 1].

    residuals None means returns are not measured yet: names that shared returns could still qualify are kept, so that they
    get measured. Pass {} when returns are unavailable."""
    base = profiles[sym]
    caps = caps or {}
    bank = is_bank(base.get("industry"))
    eligible = {s: edge for s, edge in pool.items() if (p := profiles.get(s)) and operating(p) and not PREFERRED.search(s)
                and not foreign_receipt(s, p.get("name"), p.get("exchange"), p.get("country"))
                and is_bank(p.get("industry")) == bank}
    pool = _one_line_each(sym, base, profiles, eligible)
    eligible = {s: profiles[s] for s in pool}
    vectors = _vectors({sym: base, **eligible})
    subject = vectors[sym]
    ranked = {}
    for s, p in eligible.items():
        edge, vector = pool[s], vectors[s]
        similarity = None
        if subject and vector:
            shared = [t for t in subject if t in vector]
            similarity = sum(subject[t] * vector[t] for t in shared)
            if sum(" " not in t for t in shared) < 2:
                similarity = 0.0
        classification = _classification(base, p)
        residual = num((residuals or {}).get(s))
        filing = edge.get("filing")
        # A single indirect co-watch path is too weak to corroborate a label or a thin text match.
        watched = "rank" in edge or len(edge.get("via", {})) >= 2
        same = (classification or 0) >= .5
        # Investors also watch unrelated names together, so across industries a one-way link needs returns that do not deny it.
        linked = watched and (same or residual is None or "reverse_score" in edge)
        moves = linked or residuals is None or (residual or 0) >= .4
        apart = not watched and residual is not None and residual < .25
        # Measured returns that go their own way contradict generic wording (cloud, data, platform): the text must then be close.
        business = (similarity or 0) >= (.10 if moves or classification == 1.0 else .22 if apart else .15)
        # A specific industry label stands on its own. Under a broad one, generic wording and returns shared by a whole
        # sector are each too common alone: it takes close text, both together, co-watching, or a filing with returns.
        if not business and not (classification == 1.0 or (same and (watched or ((filing or 0) > 0 and moves)))):
            continue

        affinity = _affinity(edge)
        size, gap = None, 0
        if (caps.get(sym) or 0) > 0 and (caps.get(s) or 0) > 0:
            gap = abs(math.log(caps[s]) - math.log(caps[sym]))
            size = 1 / (1 + gap)
        elif (caps.get(sym) or 0) > 0 and affinity is None and not filing:
            continue                                      # only a label, and no cap to show it is not a micro cap
        signals = dict(business=similarity / .35 if similarity is not None else None, affinity=affinity,
                       classification=classification, residual=residual, size=size, filing=filing)
        signals = {k: min(1, max(0, v)) for k, v in signals.items() if v is not None}
        strength = {k: v for k, v in signals.items() if k in WEIGHTS}
        if "residual" in signals:
            strength["residual"] = min(1, signals["residual"] / .6)      # .6 after SPY is about as close as two peers trade
        # Missing signals leave the weighted mean, and thin coverage is discounted.
        mass, full = sum(WEIGHTS[k] for k in strength), sum(WEIGHTS.values())
        mean = sum(WEIGHTS[k] * v for k, v in strength.items()) / mass if mass else 0
        extra = sum(BONUS[k] * v for k, v in signals.items() if k in BONUS) / 100
        # Beyond a tenfold gap in cap the comparison itself weakens: a micro cap is not a peer of a mega cap.
        score = min(1.0, mean * math.sqrt(mass / full) + extra) * math.exp(-max(0, gap - math.log(10)) / 4)
        if score < FLOOR:
            continue
        reason = "Similar business" if business else "Same industry" if classification == 1.0 else "Related industry"
        if affinity:
            reason += " + " + ("mutual watch" if "reverse_score" in edge else "Yahoo watch")
        elif (residual or 0) >= .4:
            reason += " + returns"
        elif filing:
            reason += " + filings"
        ranked[s] = dict(edge, reason=reason, score=round(score, 5), signals=signals)

    order = sorted(ranked, key=lambda s: (-ranked[s]["score"], s))
    return {s: ranked[s] for s in order[:limit]}
